"""Read the iOS participant counter without treating missing OCR as casualties."""

import re
import unicodedata

import numpy as np
from PIL import Image, ImageOps

from module.config import cfg
from module.logger import log
from module.ocr import ocr

# Validated 1920x1080 iOS formation footer; exclude names, HP and backup counts.
PARTICIPANTS_ROI = (1690, 760, 1825, 820)


def _text(result):
    if result is None or not result.txts or result.scores is None:
        return None
    if len(result.txts) != len(result.scores) or any(not score >= 0.9 for score in result.scores):
        return None
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "".join(result.txts)))


def _valid_counter(current, total):
    return (current, total) if 0 <= current <= total <= 12 and total > 0 else None


def _native_counter(image):
    if cfg.game_profile == "ios_zh_cn":
        # Reuse the current language's recognizer; do not start a second Vision
        # warmup while PyObjC is lazily importing Quartz in the first one.
        native = ocr._vision_zh_cn
        if native is None:
            ocr.run(image)
            native = ocr._vision_zh_cn
        return native.run(image) if native is not None else None
    return ocr.run_vision(image)


def _read_counter(automation):
    frame = automation.screenshot
    if frame is None:
        return None
    region = tuple(round(value * frame.height / 1080) for value in PARTICIPANTS_ROI)
    if region[2] > frame.width or region[3] > frame.height:
        return None
    counter = frame.crop(region).convert("L").resize((270, 120), Image.Resampling.LANCZOS)
    text = _text(_native_counter(counter))
    match = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})", text or "")
    native = _valid_counter(*(int(value) for value in match.groups())) if match else None
    if native is not None and native[0] >= 5:
        return native

    # RapidOCR often drops the slash. Read the two fixed number fields instead;
    # grayscale ndarray retains the existing RapidOCR path for Chinese profiles.
    numbers = []
    for bounds in ((0, 0, 115, 120), (160, 0, 270, 120)):
        field = ImageOps.expand(counter.crop(bounds), border=15, fill=0)
        text = _text(ocr.run(np.asarray(field)))
        if not re.fullmatch(r"[0-9]{1,2}", text or ""):
            return None
        numbers.append(int(text))
    rapid = _valid_counter(*numbers)
    log.debug("iOS 编队人数识别：Vision=%s，RapidOCR=%s", native, rapid)
    if rapid is not None and (native == rapid or (native is None and rapid[0] >= 5)):
        return rapid
    return None


def check_team_survivors(automation) -> bool | None:
    """Keep the original five-participant cutoff; None means unconfirmed OCR."""
    counter = _read_counter(automation)
    if counter is not None and counter[0] >= 5:
        log.info("iOS 编队可战人数：%s/%s", *counter)
        return True
    if counter is not None:
        # An early/partial footer must not discard a run. Confirm a low count
        # using both engines again on a fresh frame of the same formation page.
        if (automation.take_screenshot() is not None
                and automation.find_element("teams/identify_assets.png")
                and _read_counter(automation) == counter):
            log.warning("iOS 编队可战人数两帧确认：%s/%s，不足5人", *counter)
            return False
    log.warning("iOS 编队人数未确认，保留当前镜牢，不将识别失败判为人数不足")
    return None
