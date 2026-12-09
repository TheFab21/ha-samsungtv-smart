"""Portrait fill: a portrait photo is sent whole, centred on a panel-sized image.

Without a matte the Frame fills the screen, so a portrait upload on a
landscape-hung Frame is zoomed to the panel's width and loses its top and
bottom. With ``portrait_fill`` "blur" or "black" the upload is already the
panel's shape (the photo in the middle, a blurred copy of itself or black at
the sides), so the TV has nothing to crop. Landscape photos, a portrait-hung
Frame and the default ("none") are untouched.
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


def test_portrait_frame_never_needs_fill():
    assert prep.needs_fill((3000, 4000), (2160, 3840)) is False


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
