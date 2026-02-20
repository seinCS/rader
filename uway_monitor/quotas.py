from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Dict, List

from .deadlines import normalize_university_key
from .models import ProgramRecord
from .text_utils import normalize_text

LOGGER = logging.getLogger(__name__)
_FALSE_VALUES = {"0", "false", "n", "no", "off"}


def _parse_enabled(raw: str) -> bool:
    value = (raw or "").strip().lower()
    if not value:
        return True
    return value not in _FALSE_VALUES


def _parse_quota(raw: str) -> int | None:
    text = (raw or "").strip().replace(",", "")
    if not text:
        return None
    if not text.isdigit():
        return None
    quota = int(text)
    if quota < 0:
        return None
    return quota


def load_quota_overrides(csv_path: str) -> List[ProgramRecord]:
    path = Path(csv_path)
    if not path.exists():
        return []

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            LOGGER.warning("Quota overrides CSV has no header: %s", csv_path)
            return []

        fieldnames = {name.strip() for name in reader.fieldnames if name}
        required = {"university", "department", "quota"}
        if not required.issubset(fieldnames):
            LOGGER.warning(
                "Quota overrides CSV missing required columns. required=%s got=%s path=%s",
                sorted(required),
                sorted(fieldnames),
                csv_path,
            )
            return []

        by_key: Dict[str, ProgramRecord] = {}
        for line_no, row in enumerate(reader, start=2):
            university = normalize_university_key(row.get("university", ""))
            department = normalize_text(row.get("department", ""))

            if not university or not department:
                continue
            if not _parse_enabled(row.get("enabled", "")):
                continue

            quota = _parse_quota(row.get("quota", ""))
            if quota is None:
                LOGGER.warning(
                    "Quota overrides CSV invalid quota. line=%s university=%s department=%s value=%r",
                    line_no,
                    university,
                    department,
                    row.get("quota", ""),
                )
                continue

            program = ProgramRecord(
                source="수동",
                university=university,
                department=department,
                quota=quota,
            )
            existing = by_key.get(program.program_key)
            if existing is None or (program.quota or 0) > (existing.quota or 0):
                by_key[program.program_key] = program

    return list(by_key.values())
