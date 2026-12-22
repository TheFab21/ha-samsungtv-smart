"""The orientation sensor takes the value of a rotation broadcast (#528)."""

from types import SimpleNamespace

from custom_components.samsungtv_smart.sensor import (
    FrameArtCoordinator,
    FrameArtOrientationSensor,
)


def _coordinator(broadcasts):
    coordinator = object.__new__(FrameArtCoordinator)
    coordinator._art_api = SimpleNamespace(
        take_rotation_broadcast=lambda: broadcasts.pop(0) if broadcasts else None
    )
    coordinator._art_rotation = "landscape"
    coordinator._art_device_info = coordinator._art_picture_mode = None
    return coordinator


def _shown(coordinator):
    # What every update publishes, Art Mode or not, TV on or off.
    data = {}
    coordinator._publish_art_extras(data)
    sensor = object.__new__(FrameArtOrientationSensor)
    sensor.coordinator = SimpleNamespace(data=data)
    return sensor.native_value


def test_a_rotation_broadcast_changes_the_sensor_without_a_request():
    # The fake API has no get_current_rotation: a request would fail here.
    coordinator = _coordinator(["portrait"])
    coordinator.apply_rotation_broadcast()
    assert _shown(coordinator) == "portrait"


def test_other_art_broadcasts_keep_the_orientation():
    coordinator = _coordinator([])
    coordinator.apply_rotation_broadcast()
    assert _shown(coordinator) == "landscape"
