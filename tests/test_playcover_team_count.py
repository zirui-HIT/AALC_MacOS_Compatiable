"""A missed iOS footer must not discard a Mirror run; no game inputs."""

import os
import sys
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from utils.runtime_paths import SOURCE_ROOT


def output(text, score=1.0):
    return SimpleNamespace(txts=(text,) if text else (), scores=(score,) if text else ())


@pytest.fixture
def participants(monkeypatch):
    from module.config import cfg

    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={"game_profile": "ios_en"}))
    reader = import_module("module.automation.team_count")
    engines = SimpleNamespace(run_vision=Mock(return_value=None), run=Mock(return_value=output("")))
    monkeypatch.setattr(reader, "ocr", engines)
    frame = Image.new("L", (1920, 1080))
    automation = SimpleNamespace(
        screenshot=frame, take_screenshot=Mock(return_value=frame),
        find_element=Mock(return_value=(1800, 266)),
    )
    return reader, engines, automation


@pytest.mark.parametrize("count", [5, 6, 9, 10, 11, 12])
def test_sufficient_participants_keep_run_without_extra_capture(participants, count):
    reader, engines, auto = participants
    engines.run_vision.return_value = output(f"{count} / 12")
    assert reader.check_team_survivors(auto) is True
    auto.take_screenshot.assert_not_called()
    engines.run.assert_not_called()


@pytest.mark.parametrize("current,total", [(0, 12), (1, 12), (4, 6), (4, 12)])
def test_low_count_requires_two_engines_on_two_formation_frames(participants, current, total):
    reader, engines, auto = participants
    engines.run_vision.return_value = output(f"{current}/{total}")
    engines.run.side_effect = [output(str(value)) for value in [current, total, current, total]]
    assert reader.check_team_survivors(auto) is False
    auto.take_screenshot.assert_called_once_with()
    auto.find_element.assert_called_once_with("teams/identify_assets.png")
    assert engines.run.call_count == 4


@pytest.mark.parametrize("text", [
    "", "12 12", "4", "4/13", "13/12", "4/0", "-1/12", "4/12 5/12", "Lv. 4/12",
    # Exact whole-frame OCR symptoms from the two reported forfeits.
    "正在探索第2層 地獄鶏 南部5科期值 Lv. G5 253 265",
    "Q9x13 17 0 5824120 5 正在探索第2層 地獄鶏 265",
])
def test_missing_malformed_and_unrelated_text_never_becomes_a_low_count(participants, text):
    reader, engines, auto = participants
    engines.run_vision.return_value = output(text)
    assert reader.check_team_survivors(auto) is None
    auto.take_screenshot.assert_not_called()


@pytest.mark.parametrize("native,rapid,expected", [
    (None, (12, 12), True), ("12 12", (12, 12), True),
    (None, (5, 6), True), (None, (4, 12), None),
    ("4/12", (12, 12), None), ("4/12", (3, 12), None),
    ("4/12", (4, 3), None), ("4/12", (4, 13), None),
])
def test_cold_native_ocr_and_disagreeing_readers_are_safe(participants, native, rapid, expected):
    reader, engines, auto = participants
    engines.run_vision.return_value = output(native)
    engines.run.side_effect = [output(str(value)) for value in rapid]
    assert reader.check_team_survivors(auto) is expected
    auto.take_screenshot.assert_not_called()


@pytest.mark.parametrize("score", [0.89, float("nan")])
def test_unreliable_digits_cannot_trigger_forfeit(participants, score):
    reader, engines, auto = participants
    engines.run_vision.return_value = output("4/12", score)
    engines.run.side_effect = [output("4", score), output("12", score)]
    assert reader.check_team_survivors(auto) is None
    auto.take_screenshot.assert_not_called()


@pytest.mark.parametrize("failure", ["capture", "page", "changed_count"])
def test_low_count_is_discarded_if_confirmation_is_unavailable(participants, failure):
    reader, engines, auto = participants
    engines.run_vision.side_effect = [output("4/12"), output("5/12")]
    engines.run.side_effect = [output("4"), output("12")]
    if failure == "capture":
        auto.take_screenshot.return_value = None
    elif failure == "page":
        auto.find_element.return_value = None
    assert reader.check_team_survivors(auto) is None


@pytest.mark.parametrize("frame", [None, Image.new("L", (800, 1080))])
def test_missing_or_out_of_bounds_frame_is_unknown(participants, frame):
    reader, engines, auto = participants
    auto.screenshot = frame
    assert reader.check_team_survivors(auto) is None
    engines.run_vision.assert_not_called()
    engines.run.assert_not_called()


@pytest.mark.parametrize("found,expected", [(None, False), ((1, 2), True)])
def test_other_backends_keep_original_text_check(monkeypatch, found, expected):
    from module.config import cfg
    task = import_module("tasks.teams.team_formation")
    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={"backend": "windows"}))
    auto = SimpleNamespace(find_element=Mock(return_value=found))
    monkeypatch.setattr(task, "auto", auto)
    assert task.check_team() is expected
    auto.find_element.assert_called_once_with(
        [f"{a}/{b}" for b in range(5, 10) for a in range(5, b + 1)], find_type="text",
    )


@pytest.mark.parametrize("reading,expected_action", [(None, "enter"), (True, "enter"), (False, "restart")])
def test_existing_mirror_guard_only_restarts_on_confirmed_low_count(monkeypatch, reading, expected_action):
    from module.config import cfg
    from tasks.mirror import mirror
    task = import_module("tasks.teams.team_formation")
    reader = import_module("module.automation.team_count")
    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={
        "backend": "playcover", "fight_to_last_man": False, "floor_3_exit": False,
    }))
    monkeypatch.setattr(reader, "check_team_survivors", Mock(return_value=reading))
    monkeypatch.setattr(mirror, "check_team", task.check_team)

    class Decided(Exception):
        pass

    def click(path, **kwargs):
        if path == "battle/chaim_to_battle_assets.png":
            raise Decided("enter")
        return False

    auto = SimpleNamespace(
        take_screenshot=Mock(return_value=object()),
        find_element=lambda path, **kwargs: (1800, 266) if path == "teams/identify_assets.png" else None,
        click_element=click,
    )
    monkeypatch.setattr(mirror, "auto", auto)
    monkeypatch.setattr(task, "auto", auto)
    monkeypatch.setattr(mirror, "retry", lambda **kwargs: True)
    monkeypatch.setattr(mirror.battle, "fail_times", 0)
    monkeypatch.setattr(mirror.ImageUtils, "load_image", lambda path: object())
    monkeypatch.setattr(mirror.ImageUtils, "get_bbox", lambda image: (0, 0, 10, 10))
    team = cfg.config.teams["1"].model_copy(update={"defense_for_solo": False})
    dungeon = mirror.Mirror(team, 1)
    dungeon.first_battle = False
    dungeon.re_start = Mock(side_effect=Decided("restart"))
    with pytest.raises(Decided, match=expected_action):
        dungeon.run()
    assert dungeon.re_start.called == (expected_action == "restart")


@pytest.mark.skipif(sys.platform != "darwin" or os.environ.get("AALC_NATIVE_VISION_TEST") != "1",
                    reason="Opt-in native OCR replay")
@pytest.mark.parametrize("height", [810, 1080, 1440])
@pytest.mark.parametrize("page", ["playcover/mirror_formation_selected", "ios_zh_cn/exp_formation"])
@pytest.mark.parametrize("cold_native", [False, True])
def test_real_ios_counter_survives_whole_frame_ocr_loss(monkeypatch, height, page, cold_native):
    from module.automation.team_count import check_team_survivors
    from module.config import cfg
    from module.ocr import ocr

    monkeypatch.setattr(cfg, "config", cfg.config.model_copy(update={"game_profile": "ios_zh_cn"}))
    image = Image.open(SOURCE_ROOT / f"tests/fixtures/{page}.png").convert("L")
    image = image.resize((height * 16 // 9, height))
    auto = SimpleNamespace(screenshot=image, take_screenshot=Mock())
    ocr.run(Image.new("L", (240, 80), 255))
    assert ocr._vision_zh_cn.ready.wait(10)
    if cold_native:
        monkeypatch.setattr(ocr._vision_zh_cn, "run", lambda frame: None)
    assert check_team_survivors(auto) is True
    auto.take_screenshot.assert_not_called()
