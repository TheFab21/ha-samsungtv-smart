"""Normalise images into something a Frame TV will actually decode.

The Frame is far pickier than a browser. Progressive JPEGs, unusual chroma
subsampling, CMYK, 16-bit or paletted samples, oversized EXIF blobs — and above
all **images larger than the panel** — are happily *stored* by the TV and then
fail to render: the artwork shows up as a grey rectangle with no thumbnail, and
the TV never emits ``image_added``, so the upload also looks like it failed.

The SmartThings app never hits this because it re-encodes before sending, so we
do the same, once, for every upload path (the card, ``art_upload`` and
``art_upload_batch``).

Pillow — and the optional ``pillow-heif`` opener for iPhone HEIC — are imported
lazily so a missing codec degrades this to a clean error instead of breaking the
import of the whole integration. Everything here is blocking: call it from an
executor.
"""

from __future__ import annotations

import io
import re

# Panel size assumed when the TV has not reported its resolution yet.
DEFAULT_PANEL = (3840, 2160)


def panel_size(resolution: str | None) -> tuple[int, int]:
    """Parse a TV-reported resolution ("3840x2160") into a (w, h) tuple.

    Falls back to 4K on anything unparseable, so a TV that has not answered the
    REST device-info call yet still gets a sane cap.
    """
    try:
        width, height = (int(part) for part in str(resolution).lower().split("x", 1))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_PANEL
    return (width, height) if width > 0 and height > 0 else DEFAULT_PANEL


def fit_box(
    image_size: tuple[int, int],
    panel: tuple[int, int],
    rotation: str | None = None,
) -> tuple[int, int]:
    """Bounding box for an image on a panel hung as ``rotation``.

    The box follows how the Frame is mounted, not the image. A landscape-hung
    3840x2160 Frame stores a portrait photo taller than 2160 without an error
    but never displays it: select_image, and a slideshow of its category, get
    no answer at all. Measured on a 2025 Frame (QE43LS03FAUXXH, landscape):
    1952x2164 and 2160x3837 uploads stayed off screen, 3837x2160 and the same
    photo as SmartThings sent it (1623x1800) showed at once. So:

    - ``"portrait"`` (the art app's get_current_rotation): the panel's short
      edge across, long edge down - 2160x3840 - so a portrait-mounted Frame
      keeps a portrait photo's full detail;
    - ``"landscape"``, or unknown: 3840x2160. A portrait photo is shrunk to
      2160 tall, which every Frame displays; unknown errs on the side that
      shows the image rather than the one that can lose it.

    ``image_size`` is kept for callers; the box no longer depends on it.
    """
    del image_size  # the panel's mounting decides the box, not the image
    long_edge, short_edge = max(panel), min(panel)
    if rotation == "portrait":
        return (short_edge, long_edge)
    return (long_edge, short_edge)


def _to_srgb(img, icc: bytes | None):
    """Return ``img`` as RGB, colour-converted from its embedded ICC profile to sRGB.

    The Frame ignores ICC profiles, and the profile is dropped on re-encode
    anyway, so pixels must already be sRGB. Phone photos are usually Display
    P3 (every recent iPhone, many Androids): sending those values unconverted
    makes the art look washed out next to the same photo sent by SmartThings,
    which converts. Without a profile, or if the conversion fails (damaged
    profile, Pillow built without LittleCMS), fall back to a plain convert -
    the previous behaviour.
    """
    if icc:
        try:
            from PIL import ImageCms  # noqa: PLC0415 - lazy, like the rest

            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            if img.mode not in ("RGB", "CMYK", "L"):
                img = img.convert("RGB")
            return ImageCms.profileToProfile(
                img,
                src,
                ImageCms.createProfile("sRGB"),
                renderingIntent=ImageCms.Intent.PERCEPTUAL,
                outputMode="RGB",
            )
        except Exception:  # noqa: BLE001 - keep the upload working regardless
            pass
    return img.convert("RGB")


PORTRAIT_FILL_NONE = "none"
PORTRAIT_FILL_BLUR = "blur"
PORTRAIT_FILL_BLACK = "black"
PORTRAIT_FILL_MODES = (PORTRAIT_FILL_NONE, PORTRAIT_FILL_BLUR, PORTRAIT_FILL_BLACK)


def needs_fill(image_size: tuple[int, int], box: tuple[int, int]) -> bool:
    """True when the image's orientation differs from the box's, or it is square.

    Without a matte the Frame fills the screen, so such an image is zoomed until
    it covers the panel and loses two of its edges: a portrait photo its top and
    bottom on a landscape-hung Frame, a landscape photo its sides on a
    portrait-hung one. Photos of the box's orientation are left alone, even when
    their shape differs a little (3:2, 4:3): the TV only trims a strip of them.
    """
    width, height = image_size
    if width == height:
        return True
    return (width > height) != (box[0] > box[1])


def fill_for(
    image_size: tuple[int, int], box: tuple[int, int], mode: str | None
) -> str:
    """The fill ``normalise_for_frame`` applies to an image of ``image_size``.

    ``mode`` when the image needs one (``needs_fill``), otherwise "none", so
    a caller can tell which images a change of the setting actually alters.
    """
    if mode in (PORTRAIT_FILL_BLUR, PORTRAIT_FILL_BLACK) and needs_fill(
        image_size, box
    ):
        return mode
    return PORTRAIT_FILL_NONE


def _register_heif() -> None:
    try:
        import pillow_heif  # noqa: PLC0415 - optional HEIC codec

        pillow_heif.register_heif_opener()
    except Exception:  # noqa: BLE001 - HEIC just stays unsupported without it
        pass


_EXIF_IFD = 0x8769
_DATE_TAGS = (36867, 36868)  # DateTimeOriginal, DateTimeDigitized (Exif IFD)
_DATE_TIME = 306  # DateTime (IFD0): when the file was last edited
_DATE_RE = re.compile(r"^\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}$")


def photo_date(path: str) -> str | None:
    """When the photo at ``path`` was taken, as the Frame wants it.

    "YYYY:MM:DD HH:MM:SS" from EXIF DateTimeOriginal, falling back to
    DateTimeDigitized and then DateTime. ``None`` without a usable date.
    Reads only the header. Blocking: call from the executor.
    """
    from PIL import Image  # noqa: PLC0415 - lazy

    _register_heif()
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            sub = exif.get_ifd(_EXIF_IFD)
            values = [sub.get(tag) for tag in _DATE_TAGS] + [exif.get(_DATE_TIME)]
    except Exception:  # noqa: BLE001 - not an image, or no usable EXIF
        return None
    for value in values:
        if isinstance(value, bytes):
            value = value.decode("ascii", "ignore")
        if isinstance(value, str):
            value = value.strip("\x00 ")
            if _DATE_RE.match(value) and not value.startswith("0000"):
                return value
    return None


def oriented_size(path: str) -> tuple[int, int] | None:
    """(width, height) of the image at ``path`` as displayed, EXIF rotation applied.

    Reads only the header. ``None`` when the file cannot be read as an image.
    Blocking: call from the executor.
    """
    from PIL import Image  # noqa: PLC0415 - lazy

    _register_heif()
    try:
        with Image.open(path) as img:
            width, height = img.size
            try:
                orientation = img.getexif().get(0x0112)
            except Exception:  # noqa: BLE001 - no usable EXIF: as stored
                orientation = None
    except Exception:  # noqa: BLE001 - not an image Pillow can open
        return None
    # EXIF orientations 5-8 turn the image a quarter.
    return (height, width) if orientation in (5, 6, 7, 8) else (width, height)


def fill_to_box(img, box: tuple[int, int], mode: str):
    """Centre ``img`` (already fitted inside ``box``) on a ``box``-sized canvas.

    ``"blur"``: the background is the image itself, scaled to cover the box,
    blurred and darkened - the way phone galleries show a portrait photo on a
    landscape screen. ``"black"``: plain black bars. Anything else returns
    ``img`` unchanged.
    """
    from PIL import Image, ImageEnhance, ImageFilter  # noqa: PLC0415 - lazy

    if mode == PORTRAIT_FILL_BLACK:
        canvas = Image.new("RGB", box, (0, 0, 0))
    elif mode == PORTRAIT_FILL_BLUR:
        # Blur at 1/8 size: same look, a fraction of the work on a 4K canvas.
        small = (max(1, box[0] // 8), max(1, box[1] // 8))
        scale = max(small[0] / img.width, small[1] / img.height)
        cover = img.resize(
            (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
            Image.BILINEAR,
        )
        left = (cover.width - small[0]) // 2
        top = (cover.height - small[1]) // 2
        cover = cover.crop((left, top, left + small[0], top + small[1]))
        cover = cover.filter(ImageFilter.GaussianBlur(radius=max(small) / 40))
        cover = ImageEnhance.Brightness(cover).enhance(0.55)
        canvas = cover.resize(box, Image.BILINEAR)
    else:
        return img
    canvas.paste(img, ((box[0] - img.width) // 2, (box[1] - img.height) // 2))
    return canvas


def normalise_for_frame(
    data: bytes,
    panel: tuple[int, int] = DEFAULT_PANEL,
    rotation: str | None = None,
    portrait_fill: str | None = None,
) -> tuple[bytes, str]:
    """Return (jpeg_bytes, ".jpg") the TV can decode. Blocking — use executor.

    Encoding stays deliberately ordinary — quality 92 with standard 4:2:0
    chroma — because that is what cameras, phones and the SmartThings app emit,
    and what the TV reliably accepts; maximal settings (quality 100, 4:4:4)
    were refused by the Frame. EXIF orientation is applied before the metadata
    is dropped, so portrait photos are not sent sideways, and colours are
    converted to sRGB from the embedded ICC profile (see ``_to_srgb``).

    ``portrait_fill`` ("blur" / "black"): an image whose orientation differs
    from the panel's (or a square one) is sent as a full-panel image with
    itself centred, so the TV shows all of it instead of zooming it to cover
    the panel (see ``needs_fill`` and ``fill_to_box``).
    """
    from PIL import Image, ImageOps  # noqa: PLC0415 - lazy: keep PIL out of import

    _register_heif()

    with Image.open(io.BytesIO(data)) as img:
        icc = img.info.get("icc_profile")  # read before transpose copies the image
        img = ImageOps.exif_transpose(img)  # honour rotation, then drop EXIF
        rgb = _to_srgb(img, icc)
        box = fit_box(rgb.size, panel, rotation)
        if rgb.width > box[0] or rgb.height > box[1]:
            rgb.thumbnail(box, Image.LANCZOS)
        fill = fill_for(rgb.size, box, portrait_fill)
        if fill != PORTRAIT_FILL_NONE:
            scale = min(box[0] / rgb.width, box[1] / rgb.height)
            if scale > 1:
                # Small source: grow it to fit the panel so it is not a
                # postage stamp in the middle of the canvas.
                rgb = rgb.resize(
                    (
                        min(box[0], max(1, round(rgb.width * scale))),
                        min(box[1], max(1, round(rgb.height * scale))),
                    ),
                    Image.LANCZOS,
                )
            rgb = fill_to_box(rgb, box, fill)
        out = io.BytesIO()
        rgb.save(
            out,
            format="JPEG",
            quality=92,
            subsampling="4:2:0",
            progressive=False,  # baseline only: TVs choke on progressive
            optimize=False,
        )
    return out.getvalue(), ".jpg"
