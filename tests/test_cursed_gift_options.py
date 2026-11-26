"""Replay the recording event through the existing avoidance and mirror loops."""

import importlib
import os
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from module.config import TeamSetting, cfg
from tasks.event.cursed_gift import cursed_option_markers
from utils.runtime_paths import SOURCE_ROOT


def recognition(automation, texts):
    automation._ocr_screenshot.return_value = SimpleNamespace(
        txts=[text for text, _ in texts],
        boxes=np.asarray([[[100, y - 10], [600, y - 10], [600, y + 10], [100, y + 10]]
                          for _, y in texts], dtype=float),
    )


@pytest.fixture
def event(monkeypatch):
    module = importlib.import_module("tasks.event.event_handling")
    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={
        "backend": "playcover", "game_profile": "ios_zh_cn", "set_win_size": 1080,
    }))
    auto = Mock(screenshot=Image.new("L", (1920, 1080)))
    auto.find_element.side_effect = lambda path, **kw: (
        [(1040, 300), (1040, 470)] if path.endswith("select_first_option_assets.png") else None)
    monkeypatch.setattr(module, "auto", auto)
    return module.EventHandling(), auto


@pytest.mark.parametrize("label", [
    "播放录音。", "播放録音。", "播放錄音。", "Play the recording.",
    "那一日的記録", "那一日的語音記錄", "Record Logs of That Day",
])
@pytest.mark.parametrize("solo", [True, False])
def test_recording_is_avoided_for_both_teams_without_unknown_image(event, label, solo):
    handler, auto = event
    recognition(auto, [(label, 80), ("选择后，获得1件诅咒E.G.O饰品", 110), ("离开这里。", 250)])
    assert handler.click_option_avoiding_unknown(recording_only=not solo)
    auto.mouse_click.assert_called_once_with(1040, 470)


@pytest.mark.parametrize("label", [
    "选择后，获得1件诅咒E.G.O饰品", "選擇后，獲得1件詛咒E.G.O飾品",
    "選擇後，獲得1件詛呪E.G.O飾品", "Select to gain a Cursed E.G.O Gift",
])
def test_explicit_curse_label_uses_existing_solo_rule(event, label):
    handler, auto = event
    recognition(auto, [(label, 110)])
    assert handler.click_option_avoiding_unknown()
    auto.mouse_click.assert_called_once_with(1040, 470)


@pytest.mark.parametrize("label", [
    "选择后，获得1件烧伤E.G.O饰品", "解除诅咒", "Remove a Cursed E.G.O Gift",
    "那一日的天气", "Play music.",
])
def test_ordinary_or_curse_removal_options_are_unchanged(event, label):
    handler, auto = event
    recognition(auto, [(label, 110)])
    assert handler.click_option_avoiding_unknown() is False
    auto.mouse_click.assert_not_called()


def test_other_curse_events_preserve_multisinner_policy(event):
    handler, auto = event
    recognition(auto, [("选择后，获得1件诅咒E.G.O饰品", 110)])
    assert handler.click_option_avoiding_unknown(recording_only=True) is False
    auto.mouse_click.assert_not_called()


@pytest.mark.parametrize("positions", [None, [(1040, 300)]])
def test_recording_with_no_confirmed_alternative_stops_without_click(event, positions):
    from module.backends.base import BackendCancelled

    handler, auto = event
    recognition(auto, [("播放録音。", 80)])
    auto.find_element.return_value = positions
    auto.find_element.side_effect = lambda path, **kw: positions if path.endswith("select_first_option_assets.png") else None
    with pytest.raises(BackendCancelled, match="安全"):
        handler.click_option_avoiding_unknown(recording_only=True)
    auto.mouse_click.assert_not_called()


def test_text_and_image_markers_block_both_cursed_options(event):
    from module.backends.base import BackendCancelled

    handler, auto = event
    recognition(auto, [("播放録音。", 80)])
    auto.find_element.side_effect = lambda path, **kw: (
        ([(1200, 500)] if kw.get("find_type") else (1200, 500)) if path.endswith("unknown_event.png")
        else [(1040, 300), (1040, 470)])
    with pytest.raises(BackendCancelled, match="安全"):
        handler.click_option_avoiding_unknown()
    auto.mouse_click.assert_not_called()


@pytest.mark.parametrize("height", [810, 1080, 1440])
def test_text_markers_return_scaled_full_frame_coordinates(event, height):
    _, auto = event
    scale = height / 1080
    auto.screenshot = Image.new("L", (round(height * 16 / 9), height))
    recognition(auto, [("Play the recording.", 80 * scale)])
    assert cursed_option_markers(auto, recording_only=True) == [
        (round(1000 * scale) + 350, round(240 * scale) + 80 * scale),
    ]
    auto._ocr_screenshot.assert_called_once_with(tuple(round(x * scale) for x in (1000, 240, 1780, 930)))


@pytest.mark.parametrize("result", [None, SimpleNamespace(txts=None, boxes=None), SimpleNamespace(txts=["播放录音"], boxes=None)])
def test_unavailable_ocr_does_not_invent_markers(event, result):
    handler, auto = event
    auto._ocr_screenshot.return_value = result
    assert handler.click_option_avoiding_unknown() is False
    auto.mouse_click.assert_not_called()


def test_missing_frame_does_not_run_ocr(event):
    _, auto = event
    auto.screenshot = None
    assert cursed_option_markers(auto) == []
    auto._ocr_screenshot.assert_not_called()


@pytest.mark.parametrize("backend", ["windows", "simulator"])
def test_legacy_backend_keeps_unknown_image_rule_without_ocr(event, monkeypatch, backend):
    handler, auto = event
    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={"backend": backend}))
    auto.find_element.side_effect = lambda path, **kw: (
        ([(1200, 330)] if kw.get("find_type") else (1200, 330)) if path.endswith("unknown_event.png")
        else [(1040, 300), (1040, 470)])
    assert handler.click_option_avoiding_unknown()
    auto.mouse_click.assert_called_once_with(1040, 470)
    auto._ocr_screenshot.assert_not_called()


@pytest.mark.parametrize("solo", [True, False])
def test_mirror_retry_fallbacks_cannot_select_recording_for_either_team(event, monkeypatch, solo):
    handler, auto = event
    task = importlib.import_module("tasks.mirror.mirror")
    recognition(auto, [("播放録音。", 80), ("選擇后，獲得1件詛咒E.G.O飾品", 110)])
    base_find = auto.find_element.side_effect
    clicks = []

    def find(path, **kwargs):
        if path.endswith("legend_assets.png"):
            return (10, 10) if len(clicks) >= 20 else None
        return base_find(path, **kwargs)

    auto.find_element.side_effect = find
    auto.mouse_click.side_effect = lambda *p: clicks.append(p)
    auto.click_element.return_value = False
    auto.take_screenshot.return_value = auto.screenshot
    monkeypatch.setattr(task, "auto", auto)
    monkeypatch.setattr(task, "event_handling", handler)
    monkeypatch.setattr(task, "retry", lambda: True)
    task.Mirror(TeamSetting(defense_for_solo=solo), 1).event_handling()
    assert clicks == [(1040, 470)] * 20
    auto.click_element.assert_not_called()


def recording_frame(language, height):
    """Synthetic localized labels on retained real iOS option-button pixels."""
    frame = Image.open(SOURCE_ROOT / "tests/fixtures/ios_zh_cn/full_event_direct_choice.png").convert("RGB")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((1000, 580, 1790, 950), fill="black")
    labels = (("播放録音。", "選擇后，獲得1件詛咒E.G.O飾品", "离開這里。") if language == "zh"
              else ("Play the recording.", "Select to gain a Cursed E.G.O Gift", "Leave."))
    for bounds in ((1080, 290, 1720, 365), (1080, 470, 1720, 540)):
        draw.rectangle(bounds, fill=(36, 17, 18))
    font = str(SOURCE_ROOT / "assets/app/fonts/ChineseFont.ttf")
    for label, y, size in zip(labels, (300, 342, 480), (30, 22, 30)):
        draw.text((1100, y), label, font=ImageFont.truetype(font, size), fill=(240, 200, 160), anchor="lt")
    return frame.resize((round(height * 16 / 9), height))


@pytest.mark.skipif(not os.getenv("AALC_NATIVE_VISION_TEST"), reason="Opt-in native OCR replay")
@pytest.mark.parametrize("height", [810, 1080, 1440])
@pytest.mark.parametrize("language", ["zh", "en"])
@pytest.mark.parametrize("solo", [True, False])
@pytest.mark.parametrize("cold", [False, True])
def test_real_recognizers_and_button_templates_on_synthetic_recording_labels(event, monkeypatch, height, language, solo, cold):
    from module.automation import auto
    from module.ocr import ocr
    from utils.path_manager import path_manager

    module = importlib.import_module("tasks.event.event_handling")
    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={"set_win_size": height}))
    for key, value in vars(path_manager).copy().items():
        monkeypatch.setattr(path_manager, key, value)
    path_manager.initialize_paths()
    path_manager.set_theme("default")
    auto.clear_img_cache()
    monkeypatch.setattr(auto, "screenshot", recording_frame(language, height).convert("L"))
    monkeypatch.setattr(auto, "model", "clam")
    monkeypatch.setattr(module, "auto", auto)
    click = Mock()
    monkeypatch.setattr(auto, "mouse_click", click)
    # Reuse the application's existing native Chinese engine after warmup.
    ocr.run(auto.screenshot.crop((1000 * height / 1080, 240 * height / 1080,
                                  1780 * height / 1080, 930 * height / 1080)))
    if ocr._vision_zh_cn is not None:
        assert ocr._vision_zh_cn.ready.wait(15)
        if cold:
            monkeypatch.setattr(ocr._vision_zh_cn, "run", lambda _: None)
    assert module.EventHandling().click_option_avoiding_unknown(recording_only=not solo)
    point = click.call_args.args
    assert 1020 < point[0] * 1080 / height < 1080
    assert 440 < point[1] * 1080 / height < 490


@pytest.mark.skipif(not os.getenv("AALC_NATIVE_VISION_TEST"), reason="Opt-in native OCR replay")
@pytest.mark.parametrize("height", [810, 1080, 1440])
@pytest.mark.parametrize("fixture", ["full_event_direct_choice.png", "full_event_advantage_choice.png"])
def test_real_ordinary_event_labels_are_not_blocked(event, monkeypatch, height, fixture):
    from module.automation import auto

    monkeypatch.setattr(auto, "screenshot", Image.open(
        SOURCE_ROOT / "tests/fixtures/ios_zh_cn" / fixture).convert("L").resize((round(height * 16 / 9), height)))
    assert cursed_option_markers(auto) == []
