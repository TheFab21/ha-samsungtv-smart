"""The folder-gallery card: one source of truth, and the folder-selector logic.

#303 asked for a folder selector in the card. The card ships once, bundled and
auto-registered by the integration (__init__.py); a stale 722-line duplicate
under www/community/ was removed so there is a single source of truth.
"""

from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).parents[1]
CARD = ROOT / "custom_components" / "samsungtv_smart" / "www" / "folder-gallery-card.js"
JS_TEST = ROOT / "tests" / "js" / "folder_gallery_helpers.test.mjs"
JS_OVERLAY_TEST = ROOT / "tests" / "js" / "folder_gallery_overlay.test.mjs"
JS_RESPONSE_TEST = ROOT / "tests" / "js" / "folder_gallery_service_response.test.mjs"
JS_ACTION_TEST = ROOT / "tests" / "js" / "folder_gallery_action_result.test.mjs"
JS_GESTURES_TEST = ROOT / "tests" / "js" / "folder_gallery_gestures.test.mjs"


def test_the_card_is_bundled_with_the_integration():
    assert CARD.is_file()


def test_the_stale_duplicate_card_is_gone():
    # The divergent manual-install copy must not come back: it is not the one
    # the integration serves, so it silently went out of date.
    assert not (ROOT / "www" / "community" / "folder-gallery-card").exists()


def test_the_card_declares_the_folder_selector():
    src = CARD.read_text()
    for needle in (
        "_buildFolderSets",
        "_folderSelectorHtml",
        "group_by_subfolder",
        "this._config.folders",
        "fgcGroupBySubfolder",
    ):
        assert needle in src, f"folder-selector code missing: {needle}"


def test_the_editor_exposes_group_by_subfolder():
    src = CARD.read_text()
    # The visual editor must render the checkbox and persist it.
    assert 'id="group_by_subfolder"' in src
    assert "cfg.group_by_subfolder" in src
    assert "ed_group_sub" in src


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_pure_helpers_behaviour():
    result = subprocess.run(
        ["node", str(JS_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_open_overlays_lift_the_card_above_its_siblings():
    # In a Bubble Card pop-up the upload card after the gallery was painted on
    # top of the open lightbox: the card now raises itself while an overlay is
    # open (tests/js/folder_gallery_overlay.test.mjs).
    result = subprocess.run(
        ["node", str(JS_OVERLAY_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_an_entity_services_error_reaches_the_toast():
    # art_delete / art_set_favourite are entity services, so Home Assistant
    # keys their response by entity id. 9.0.8 read response.error and toasted
    # success for every answer (tests/js/folder_gallery_service_response.mjs).
    result = subprocess.run(
        ["node", str(JS_RESPONSE_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_the_card_reads_the_response_by_entity_id():
    src = CARD.read_text()
    assert "_serviceError(result, entityId)" in src
    assert "response[entityId]" in src
    # The flat read that silently swallowed every error must not come back.
    assert "result.response.error" not in src


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_the_lightbox_finds_its_tv_and_any_gesture_can_open_it():
    # #416: with "tap: lightbox, double_tap: perform_action" and no `action:`
    # key, Delete had no target and Select did nothing; double_tap: lightbox
    # did nothing (tests/js/folder_gallery_gestures.test.mjs).
    result = subprocess.run(
        ["node", str(JS_GESTURES_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_private_frame_art_files_use_their_urls_and_real_paths():
    """file_urls give the image URLs, file_list the {{file_path}} (#472)."""
    result = subprocess.run(
        ["node", str(ROOT / "tests" / "js" / "folder_gallery_private_files.test.mjs")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_actions_toast_the_real_outcome():
    # Select toasted success over {"error": "no answer from the TV"} (#572).
    result = subprocess.run(
        ["node", str(JS_ACTION_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout
