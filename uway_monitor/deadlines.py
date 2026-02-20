from __future__ import annotations

import csv
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional
from zoneinfo import ZoneInfo

LOGGER = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")

_UNIVERSITY_TRAILING_GROUP_RE = re.compile(r"\s+[가나다라마바사아자차카타파하]+U?$")
_FALSE_VALUES = {"0", "false", "n", "no", "off"}
_DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
)


def normalize_university_key(university: str) -> str:
    text = " ".join((university or "").split())
    text = _UNIVERSITY_TRAILING_GROUP_RE.sub("", text)
    return " ".join(text.split())


def _parse_enabled(raw: str) -> bool:
    value = (raw or "").strip().lower()
    if not value:
        return True
    return value not in _FALSE_VALUES


def _parse_close_at_kst(value: str) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None

    for fmt in _DATETIME_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.replace(tzinfo=KST)
        except ValueError:
            continue
    return None


def load_deadline_overrides(csv_path: str) -> Dict[str, datetime]:
    path = Path(csv_path)
    if not path.exists():
        return {}

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            LOGGER.warning("Deadlines CSV has no header: %s", csv_path)
            return {}

        fieldnames = {name.strip() for name in reader.fieldnames if name}
        required = {"university", "close_at_kst"}
        if not required.issubset(fieldnames):
            LOGGER.warning(
                "Deadlines CSV missing required columns. required=%s got=%s path=%s",
                sorted(required),
                sorted(fieldnames),
                csv_path,
            )
            return {}

        result: Dict[str, datetime] = {}
        for line_no, row in enumerate(reader, start=2):
            university = normalize_university_key(row.get("university", ""))
            if not university:
                continue

            if not _parse_enabled(row.get("enabled", "")):
                continue

            close_at = _parse_close_at_kst(row.get("close_at_kst", ""))
            if close_at is None:
                LOGGER.warning(
                    "Deadlines CSV invalid close_at_kst. line=%s university=%s value=%r",
                    line_no,
                    university,
                    row.get("close_at_kst", ""),
                )
                continue

            prev = result.get(university)
            if prev is None or close_at < prev:
                result[university] = close_at

    return result
