from __future__ import annotations

import hashlib
from typing import Dict, Iterable, List, Optional

from .models import ProgramRecord, QuotaEvent


def _build_event_id(
    *,
    source: str,
    program_key: str,
    event_type: str,
    prev_quota: Optional[int],
    curr_quota: int,
) -> str:
    raw = f"{source}|{program_key}|{event_type}|{prev_quota}|{curr_quota}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def detect_quota_events(
    *,
    prev_quotas: Dict[str, Optional[int]],
    programs: Iterable[ProgramRecord],
) -> List[QuotaEvent]:
    events: List[QuotaEvent] = []

    for program in sorted(programs, key=lambda item: item.program_key):
        prev_quota = prev_quotas.get(program.program_key)
        curr_quota = program.quota

        if curr_quota is None:
            continue

        if prev_quota is None and curr_quota > 0:
            event_type = "created"
            message = (
                f"[{program.source}] {program.university} {program.department} 모집인원 생성: "
                f"없음 -> {curr_quota}명"
            )
        elif prev_quota is not None and curr_quota > prev_quota:
            event_type = "increased"
            message = (
                f"[{program.source}] {program.university} {program.department} 모집인원 증가: "
                f"{prev_quota}명 -> {curr_quota}명"
            )
        else:
            continue

        events.append(
            QuotaEvent(
                event_id=_build_event_id(
                    source=program.source,
                    program_key=program.program_key,
                    event_type=event_type,
                    prev_quota=prev_quota,
                    curr_quota=curr_quota,
                ),
                event_type=event_type,
                source=program.source,
                program_key=program.program_key,
                university=program.university,
                department=program.department,
                prev_quota=prev_quota,
                curr_quota=curr_quota,
                message=message,
            )
        )

    return events
