"""Uploads are converted to sRGB from the photo's embedded ICC profile.

The Frame ignores ICC profiles and normalise_for_frame drops the profile on
re-encode, so a Display P3 phone photo sent unconverted looked washed out next
to the same photo sent by SmartThings (which converts to sRGB).
"""

import io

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


def test_no_profile_is_left_as_is():
    data, _ = prep.normalise_for_frame(_jpeg(), PANEL)
    assert _close(_centre(data), COLOUR)


def test_broken_profile_falls_back_to_plain_convert():
    data, _ = prep.normalise_for_frame(_jpeg(b"not an icc profile" * 8), PANEL)
    assert _close(_centre(data), COLOUR)
