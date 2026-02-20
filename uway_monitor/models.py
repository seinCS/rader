from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ProgramRecord:
    source: str
    university: str
    department: str
    quota: Optional[int]
    admission_type: Optional[str] = None

    @property
    def program_key(self) -> str:
        return f"{self.university}::{self.department}"


@dataclass(frozen=True)
class QuotaEvent:
    event_id: str
    event_type: str
    source: str
    program_key: str
    university: str
    department: str
    prev_quota: Optional[int]
    curr_quota: int
    message: str
