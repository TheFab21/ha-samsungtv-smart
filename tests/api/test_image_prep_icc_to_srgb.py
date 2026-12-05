"""Uploads are converted to sRGB from the photo's embedded ICC profile.

The Frame ignores ICC profiles and normalise_for_frame drops the profile on
re-encode, so a Display P3 phone photo sent unconverted looked washed out next
to the same photo sent by SmartThings (which converts to sRGB).
"""

import io
import struct

from PIL import Image, ImageCms

from samsungtv_smart_test_api import _image_prep as prep

PANEL = (3840, 2160)
COLOUR = (200, 40, 60)


def _jpeg(icc=None):
    out = io.BytesIO()
    kwargs = {"icc_profile": icc} if icc else {}
    Image.new("RGB", (64, 64), COLOUR).save(out, format="JPEG", quality=95, **kwargs)
    return out.getvalue()


def _srgb_icc():
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _s15(value):
    return struct.pack(">i", round(value * 65536))


def _xyz_tag(x, y, z):
    return b"XYZ " + bytes(4) + _s15(x) + _s15(y) + _s15(z)


def _display_p3_icc():
    """A minimal ICC v2 matrix/TRC Display P3 profile (D50-adapted, gamma 2.2).

    Pillow can only create sRGB/LAB/XYZ profiles, so build one by hand.
    """
    ascii_desc = b"Display P3 (test)\0"
    tags = [
        (
            b"desc",
            b"desc"
            + bytes(4)
            + struct.pack(">I", len(ascii_desc))
            + ascii_desc
            + struct.pack(">II", 0, 0)  # unicode language code, count
            + struct.pack(">HB", 0, 0)  # scriptcode code, count
            + bytes(67),
        ),
        (b"wtpt", _xyz_tag(0.9642, 1.0, 0.8249)),
        (b"rXYZ", _xyz_tag(0.5151, 0.2412, -0.0011)),
        (b"gXYZ", _xyz_tag(0.2919, 0.6922, 0.0419)),
        (b"bXYZ", _xyz_tag(0.1572, 0.0666, 0.7841)),
    ]
    trc = b"curv" + bytes(4) + struct.pack(">IH", 1, round(2.2 * 256))
    offset = 128 + 4 + 12 * (len(tags) + 3)
    table, body = [], b""
    for sig, data in tags:
        table.append((sig, offset + len(body), len(data)))
        body += data + bytes(-len(data) % 4)
    trc_offset = offset + len(body)
    body += trc + bytes(-len(trc) % 4)
    table += [(sig, trc_offset, len(trc)) for sig in (b"rTRC", b"gTRC", b"bTRC")]
    tag_table = struct.pack(">I", len(table)) + b"".join(
        sig + struct.pack(">II", off, size) for sig, off, size in table
    )
    size = 128 + len(tag_table) + len(body)
    header = (
        struct.pack(">I", size)
        + bytes(4)  # preferred CMM
        + struct.pack(">I", 0x02100000)  # version 2.1
        + b"mntrRGB XYZ "
        + bytes(12)  # creation date
        + b"acsp"
        + bytes(24)  # platform, flags, manufacturer, model, attributes
        + struct.pack(">I", 0)  # rendering intent: perceptual
        + _s15(0.9642)
        + _s15(1.0)
        + _s15(0.8249)  # PCS illuminant D50
        + bytes(4 + 16 + 28)  # creator, profile id, reserved
    )
    assert len(header) == 128
    return header + tag_table + body


def _centre(data):
    with Image.open(io.BytesIO(data)) as img:
        assert "icc_profile" not in img.info  # profile still dropped
        return img.convert("RGB").getpixel((32, 32))


def _close(a, b, tol=6):
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def test_embedded_profile_is_converted(monkeypatch):
    calls = []
    real = ImageCms.profileToProfile

    def spy(im, src, dst, **kwargs):
        calls.append(kwargs.get("outputMode"))
        return real(im, src, dst, **kwargs)

    monkeypatch.setattr(ImageCms, "profileToProfile", spy)
    data, _ = prep.normalise_for_frame(_jpeg(_srgb_icc()), PANEL)
    assert calls == ["RGB"]
    # sRGB -> sRGB is (near) identity: colours survive the round trip.
    assert _close(_centre(data), COLOUR)


def test_display_p3_red_is_mapped_into_srgb():
    # The actual bug: a P3-tagged red used to pass through unchanged and so
    # looked washed out. Converted to sRGB it needs more red and less green.
    data, _ = prep.normalise_for_frame(_jpeg(_display_p3_icc()), PANEL)
    red, green, _blue = _centre(data)
    assert red > COLOUR[0] + 5
    assert green < COLOUR[1] - 5


def test_no_profile_is_left_as_is():
    data, _ = prep.normalise_for_frame(_jpeg(), PANEL)
    assert _close(_centre(data), COLOUR)


def test_broken_profile_falls_back_to_plain_convert():
    data, _ = prep.normalise_for_frame(_jpeg(b"not an icc profile" * 8), PANEL)
    assert _close(_centre(data), COLOUR)
