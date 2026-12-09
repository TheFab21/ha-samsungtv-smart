"""Portrait fill: a portrait photo is sent whole, centred on a panel-sized image.

Without a matte the Frame fills the screen, so a portrait upload on a
landscape-hung Frame is zoomed to the panel's width and loses its top and
bottom. With ``portrait_fill`` "blur" or "black" the upload is already the
panel's shape (the photo in the middle, a blurred copy of itself or black at
the sides), so the TV has nothing to crop. The same goes for a landscape photo
on a portrait-hung Frame. Photos of the panel's orientation and the default
("none") are untouched.
"""

import io

import pytest
from PIL import Image

from samsungtv_smart_test_api import _image_prep as prep

PANEL = (3840, 2160)


def _jpeg(size, colour=(200, 40, 40)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="JPEG")
    return out.getvalue()


def _open(data):
    return Image.open(io.BytesIO(data)).convert("RGB")


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((3000, 4000), True),
        ((2000, 2000), True),  # square: the TV would crop it too
        ((4000, 3000), False),  # 4:3 loses only a strip: left alone
        ((6000, 4000), False),
    ],
)
def test_needs_fill_only_for_portrait_or_square(size, expected):
    assert prep.needs_fill(size, PANEL) is expected


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((3000, 4000), False),  # portrait photo on a portrait-hung Frame
        ((2000, 2000), True),
        ((4000, 3000), True),  # landscape photo: the TV would crop its sides
    ],
)
def test_needs_fill_on_a_portrait_frame(size, expected):
    assert prep.needs_fill(size, (2160, 3840)) is expected


@pytest.mark.parametrize(
    ("size", "mode", "expected"),
    [
        ((3000, 4000), "blur", "blur"),
        ((3000, 4000), "black", "black"),
        ((4000, 3000), "blur", "none"),  # a landscape photo gets no fill
        ((3000, 4000), "none", "none"),
        ((3000, 4000), None, "none"),
    ],
)
def test_fill_for_names_the_fill_applied(size, mode, expected):
    assert prep.fill_for(size, PANEL, mode) == expected


def test_oriented_size_applies_exif_rotation(tmp_path):
    path = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # stored landscape, shown portrait
    Image.new("RGB", (400, 300)).save(path, format="JPEG", exif=exif)
    assert prep.oriented_size(str(path)) == (300, 400)


def test_oriented_size_of_a_non_image_is_none(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"not an image")
    assert prep.oriented_size(str(path)) is None


@pytest.mark.parametrize("mode", ["blur", "black"])
def test_portrait_photo_becomes_a_full_panel_image(mode):
    data, _ = prep.normalise_for_frame(_jpeg((3000, 4000)), PANEL, "landscape", mode)
    img = _open(data)
    assert img.size == PANEL
    # The photo itself, full height in the middle (1620 wide at 2160 tall).
    r, g, b = img.getpixel((1920, 1080))
    assert r > 150 and g < 90 and b < 90
    r, g, b = img.getpixel((1920, 5))
    assert r > 150  # not cropped at the top


def test_black_bars_are_black():
    data, _ = prep.normalise_for_frame(_jpeg((3000, 4000)), PANEL, None, "black")
    assert max(_open(data).getpixel((50, 1080))) < 20


def test_blur_background_is_the_photo_darkened():
    data, _ = prep.normalise_for_frame(_jpeg((3000, 4000)), PANEL, None, "blur")
    r, g, b = _open(data).getpixel((50, 1080))
    assert 60 < r < 160 and g < 60 and b < 60


def test_small_portrait_is_grown_to_panel_height():
    data, _ = prep.normalise_for_frame(_jpeg((600, 800)), PANEL, None, "blur")
    img = _open(data)
    assert img.size == PANEL
    r, _g, _b = img.getpixel((1920, 30))
    assert r > 150  # the photo reaches (almost) the top


@pytest.mark.parametrize("mode", [None, "none"])
def test_default_leaves_portrait_as_before(mode):
    data, _ = prep.normalise_for_frame(_jpeg((3000, 4000)), PANEL, "landscape", mode)
    assert _open(data).size == (1620, 2160)


def test_landscape_photo_is_not_filled():
    data, _ = prep.normalise_for_frame(_jpeg((4000, 3000)), PANEL, "landscape", "blur")
    assert _open(data).size == (2880, 2160)


def test_portrait_hung_frame_is_not_filled():
    data, _ = prep.normalise_for_frame(
        _jpeg((3000, 4000)), (3840, 2160), "portrait", "blur"
    )
    assert _open(data).size == (2160, 2880)


def test_landscape_photo_on_portrait_frame_is_filled():
    data, _ = prep.normalise_for_frame(
        _jpeg((4000, 3000)), (3840, 2160), "portrait", "blur"
    )
    img = _open(data)
    assert img.size == (2160, 3840)
    r, _g, _b = img.getpixel((5, 1920))
    assert r > 150  # the photo reaches the sides: not cropped
