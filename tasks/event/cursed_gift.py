"""Read localized cursed-gift options for the existing event avoidance rule."""

import re
import unicodedata

from utils.image_utils import ImageUtils


def _compact(text):
    text = ImageUtils.normalize_ocr_text(unicodedata.normalize("NFKC", str(text)))
    text = text.translate(str.maketrans({
        "記": "记", "録": "录", "錄": "录", "語": "语", "詛": "诅", "呪": "咒",
    }))
    return re.sub(r"[\W_]+", "", text).casefold()


def cursed_option_markers(automation, *, recording_only=False):
    """Return full-frame markers; never click or infer an unrecognized option.

    Event 971087 offers 'Play the recording.' / 'Leave.'. Playing grants gift
    9231, Record Logs of That Day. Its translated acquisition label is explicit
    rather than ???, so the old unknown-event image alone cannot guard it.
    """
    frame = automation.screenshot
    if frame is None:
        return []
    scale = frame.height / 1080
    region = tuple(round(value * scale) for value in (1000, 240, 1780, 930))
    result = automation._ocr_screenshot(region)
    if result is None or not result.txts or result.boxes is None:
        return []
    markers = []
    for text, box in zip(result.txts, result.boxes):
        compact = _compact(text)
        recording = any(label in compact for label in (
            "播放录音", "playtherecording", "那一日的记录", "那一日的语音记录",
            "recordlogsofthatday", "audiologsofthatday",
        ))
        curse = (re.search(r"(?:获得|获取).*诅咒", compact)
                 or re.search(r"gain.*cursedegogift", compact))
        if recording or (not recording_only and curse):
            markers.append((region[0] + float(box[:, 0].mean()),
                            region[1] + float(box[:, 1].mean())))
    return markers
