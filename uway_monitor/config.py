from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional, Tuple

from dotenv import load_dotenv

DEFAULT_MED_DENT_UNIVERSITY_KEYWORDS: Tuple[str, ...] = (
    "가천대학교",
    "가톨릭관동대학교",
    "가톨릭대학교",
    "강릉원주대학교",
    "강원대학교",
    "건국대학교",
    "건양대학교",
    "경북대학교",
    "경상국립대학교",
    "경희대학교",
    "계명대학교",
    "고려대학교",
    "고신대학교",
    "단국대학교",
    "대구가톨릭대학교",
    "동국대학교",
    "동아대학교",
    "부산대학교",
    "서울대학교",
    "성균관대학교",
    "순천향대학교",
    "아주대학교",
    "연세대학교",
    "영남대학교",
    "울산대학교",
    "원광대학교",
    "을지대학교",
    "이화여자대학교",
    "인제대학교",
    "인하대학교",
    "전남대학교",
    "전북대학교",
    "제주대학교",
    "조선대학교",
    "중앙대학교",
    "차의과학대학교",
    "충남대학교",
    "충북대학교",
    "한림대학교",
    "한양대학교",
)


@dataclass(frozen=True)
class Config:
    source_urls: Tuple[str, ...]
    telegram_bot_token: str
    telegram_chat_id: str
    poll_interval_seconds: int = 120
    page_timeout_seconds: int = 45
    headless: bool = True
    university_allow_keywords: Tuple[str, ...] = DEFAULT_MED_DENT_UNIVERSITY_KEYWORDS
    include_keywords: Tuple[str, ...] = ("의예과", "의학과")
    exclude_keywords: Tuple[str, ...] = ("수의예과", "한의예과")
    failure_alert_threshold_seconds: int = 600
    force_deadline_minutes: Optional[int] = None
    deadlines_csv_path: str = "data/deadlines.csv"
    quota_overrides_csv_path: str = "data/quota_overrides.csv"
    db_path: str = "data/monitor.db"
    log_level: str = "INFO"


def _parse_bool(value: str, *, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_csv(value: str, *, default: Tuple[str, ...]) -> Tuple[str, ...]:
    if not value:
        return default
    items = tuple(part.strip() for part in value.split(",") if part.strip())
    return items or default


def _parse_csv_or_all(value: str, *, default: Tuple[str, ...]) -> Tuple[str, ...]:
    if value is None:
        return default
    normalized = value.strip()
    if not normalized:
        return default
    if normalized.upper() == "ALL":
        return tuple()
    return _parse_csv(normalized, default=default)


def _parse_urls(value: str) -> Tuple[str, ...]:
    if not value:
        return tuple()
    items = tuple(part.strip() for part in value.split(",") if part.strip())
    deduped = tuple(dict.fromkeys(items))
    return deduped


def _require_env(key: str) -> str:
    value = os.getenv(key, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {key}")
    return value


def load_config() -> Config:
    load_dotenv(override=False)

    source_urls = _parse_urls(os.getenv("SOURCE_URLS"))
    legacy_source_url = os.getenv("SOURCE_URL", "").strip()

    if legacy_source_url:
        source_urls = tuple(
            dict.fromkeys((legacy_source_url, *source_urls))
        )

    if not source_urls:
        source_urls = (_require_env("SOURCE_URL"),)

    return Config(
        source_urls=source_urls,
        telegram_bot_token=_require_env("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_require_env("TELEGRAM_CHAT_ID"),
        poll_interval_seconds=int(os.getenv("POLL_INTERVAL_SECONDS", "120")),
        page_timeout_seconds=int(os.getenv("PAGE_TIMEOUT_SECONDS", "45")),
        headless=_parse_bool(os.getenv("HEADLESS"), default=True),
        university_allow_keywords=_parse_csv_or_all(
            os.getenv("UNIVERSITY_ALLOW_KEYWORDS"),
            default=DEFAULT_MED_DENT_UNIVERSITY_KEYWORDS,
        ),
        include_keywords=_parse_csv(
            os.getenv("DEPARTMENT_INCLUDE_KEYWORDS"),
            default=("의예과", "의학과"),
        ),
        exclude_keywords=_parse_csv(
            os.getenv("DEPARTMENT_EXCLUDE_KEYWORDS"),
            default=("수의예과", "한의예과"),
        ),
        failure_alert_threshold_seconds=int(
            os.getenv("FAILURE_ALERT_THRESHOLD_SECONDS", "600")
        ),
        force_deadline_minutes=(
            int(os.getenv("FORCE_DEADLINE_MINUTES"))
            if os.getenv("FORCE_DEADLINE_MINUTES")
            else None
        ),
        deadlines_csv_path=os.getenv("DEADLINES_CSV_PATH", "data/deadlines.csv"),
        quota_overrides_csv_path=os.getenv(
            "QUOTA_OVERRIDES_CSV_PATH",
            "data/quota_overrides.csv",
        ),
        db_path=os.getenv("DB_PATH", "data/monitor.db"),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
