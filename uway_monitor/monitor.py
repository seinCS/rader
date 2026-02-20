from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List
from zoneinfo import ZoneInfo

from .config import Config
from .deadlines import load_deadline_overrides
from .detector import detect_quota_events
from .models import ProgramRecord
from .notifier import TelegramNotifier
from .parser import parse_programs, summarize_targets
from .quotas import load_quota_overrides
from .scraper import scrape_source_tables
from .storage import MonitorStore

LOGGER = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _format_kst(dt: datetime) -> str:
    return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


def _hash_id(prefix: str, raw: str) -> str:
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


def _normalize_department(value: str) -> str:
    return (value or "").replace(" ", "")


def _is_med_dent_department(department: str) -> bool:
    compact = _normalize_department(department)
    return ("의예과" in compact) or ("치의예과" in compact) or compact.startswith("치의학과")


def _format_remaining(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes = total // 60
    remain_seconds = total % 60
    if minutes >= 60:
        hours = minutes // 60
        mins = minutes % 60
        return f"{hours}시간 {mins}분"
    if minutes > 0:
        return f"{minutes}분"
    return f"{remain_seconds}초"


def _merge_programs_by_key(program_groups: Iterable[Iterable[ProgramRecord]]) -> List[ProgramRecord]:
    merged: Dict[str, ProgramRecord] = {}
    source_names_by_key: Dict[str, set[str]] = {}

    for programs in program_groups:
        for program in programs:
            key = program.program_key
            source_names_by_key.setdefault(key, set()).add(program.source)

            existing = merged.get(key)
            if existing is None:
                merged[key] = program
                continue

            merged_quota = existing.quota
            if merged_quota is None and program.quota is not None:
                merged_quota = program.quota
            elif (
                merged_quota is not None
                and program.quota is not None
                and program.quota > merged_quota
            ):
                merged_quota = program.quota

            merged[key] = ProgramRecord(
                source=existing.source,
                university=existing.university or program.university,
                department=existing.department or program.department,
                quota=merged_quota,
                admission_type=existing.admission_type or program.admission_type,
            )

    result: List[ProgramRecord] = []
    for key, program in merged.items():
        source_names = sorted(source_names_by_key.get(key, {program.source}))
        result.append(
            ProgramRecord(
                source="+".join(source_names),
                university=program.university,
                department=program.department,
                quota=program.quota,
                admission_type=program.admission_type,
            )
        )
    return sorted(result, key=lambda item: item.program_key)


def _append_sources(base_source: str, incoming_source: str) -> str:
    names = set((base_source or "").split("+")) if base_source else set()
    if incoming_source:
        names.update(incoming_source.split("+"))
    normalized = sorted(name for name in names if name)
    return "+".join(normalized)


def _apply_manual_overrides(
    programs: Iterable[ProgramRecord],
    overrides: Iterable[ProgramRecord],
) -> List[ProgramRecord]:
    merged: Dict[str, ProgramRecord] = {p.program_key: p for p in programs}

    for override in overrides:
        existing = merged.get(override.program_key)
        if existing is None:
            merged[override.program_key] = override
            continue

        selected_quota = existing.quota
        if override.quota is not None:
            if selected_quota is None or override.quota > selected_quota:
                selected_quota = override.quota

        merged[override.program_key] = ProgramRecord(
            source=_append_sources(existing.source, override.source),
            university=existing.university,
            department=existing.department,
            quota=selected_quota,
            admission_type=existing.admission_type,
        )

    return sorted(merged.values(), key=lambda item: item.program_key)


class UwayMonitor:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.store = MonitorStore(config.db_path)
        self.notifier = TelegramNotifier(
            bot_token=config.telegram_bot_token,
            chat_id=config.telegram_chat_id,
        )

    def close(self) -> None:
        self.store.close()

    def run_forever(self) -> None:
        LOGGER.info("Monitor started. poll_interval=%ss", self.config.poll_interval_seconds)

        while True:
            self.run_once()
            time.sleep(self.config.poll_interval_seconds)

    def run_once(self) -> None:
        cycle_start = _now_utc()
        try:
            self.run_cycle(cycle_start)
            self._on_cycle_success(cycle_start)
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("Cycle failed: %s", exc)
            self._on_cycle_failure(cycle_start, exc)

        self._dispatch_outbox()

    def run_cycle(self, observed_at: datetime) -> None:
        payloads: List[Dict[str, object]] = []
        source_failures: List[str] = []

        for source_url in self.config.source_urls:
            try:
                payload = scrape_source_tables(
                    source_url,
                    timeout_seconds=self.config.page_timeout_seconds,
                    headless=self.config.headless,
                    university_allow_keywords=self.config.university_allow_keywords,
                )
                payload["sourceUrl"] = source_url
                payloads.append(payload)
            except Exception as exc:  # noqa: BLE001
                source_failures.append(
                    f"{source_url} ({type(exc).__name__}: {exc})"
                )
                LOGGER.warning("Source scrape failed: url=%s error=%s", source_url, exc)

        if not payloads:
            failure_summary = "; ".join(source_failures) or "unknown"
            raise RuntimeError(f"All sources failed: {failure_summary}")

        row_count = sum(int(payload.get("rowCount", 0) or 0) for payload in payloads)
        if row_count <= 0:
            raise RuntimeError("No table rows detected from all source pages")

        program_groups = [
            parse_programs(
                payload,
                source_name=str(payload.get("sourceName") or "원본"),
                include_keywords=self.config.include_keywords,
                exclude_keywords=self.config.exclude_keywords,
            )
            for payload in payloads
        ]
        programs = _merge_programs_by_key(program_groups)
        manual_overrides = load_quota_overrides(self.config.quota_overrides_csv_path)
        if manual_overrides:
            programs = _apply_manual_overrides(programs, manual_overrides)
            LOGGER.info(
                "Applied manual quota overrides: %s rows (path=%s)",
                len(manual_overrides),
                self.config.quota_overrides_csv_path,
            )
        stats = summarize_targets(programs)

        for payload in payloads:
            LOGGER.info(
                (
                    "Scrape OK [%s]. listing=%s detail_targets=%s detail_success=%s "
                    "tables=%s rows=%s"
                ),
                payload.get("sourceName"),
                payload.get("listingCount"),
                payload.get("detailTargetCount"),
                payload.get("detailSuccessCount"),
                payload.get("tableCount"),
                payload.get("rowCount"),
            )
        LOGGER.info(
            "Merged targets=%s with_quota=%s positive=%s (sources=%s)",
            stats["total"],
            stats["with_quota"],
            stats["positive"],
            len(payloads),
        )
        if source_failures:
            LOGGER.warning(
                "Partial source failures (%s): %s",
                len(source_failures),
                "; ".join(source_failures),
            )

        observed_at_iso = _iso(observed_at)
        deadline_by_university = self._build_deadline_map(payloads, programs, observed_at)
        self.store.replace_deadlines(deadline_by_university, observed_at_iso)
        self._queue_preclose_alerts(
            observed_at=observed_at,
            observed_at_iso=observed_at_iso,
            programs=programs,
            deadline_by_university=deadline_by_university,
        )

        prev_quotas = self.store.get_state_quotas()

        if not self.store.is_baseline_ready():
            self.store.upsert_programs(programs, observed_at_iso)
            self.store.set_baseline_ready()
            LOGGER.info("Baseline initialized without notifications. tracked=%s", stats["total"])
            return

        events = detect_quota_events(prev_quotas=prev_quotas, programs=programs)
        for event in events:
            burst_count = self._event_burst_count(
                department=event.department,
                university=event.university,
                observed_at=observed_at,
                deadline_by_university=deadline_by_university,
            )
            for idx in range(1, burst_count + 1):
                prefix = "[긴급] " if burst_count > 1 else ""
                suffix = f"\n긴급 반복 알림 {idx}/{burst_count}" if burst_count > 1 else ""
                message = f"{prefix}{event.message}\n감지시각: {_format_kst(observed_at)}{suffix}"
                message_id = event.event_id if idx == 1 else f"{event.event_id}-r{idx}"
                queued = self.store.queue_message(
                    message_id=message_id,
                    kind="quota_event",
                    message=message,
                    created_at=observed_at_iso,
                )
                if queued:
                    LOGGER.info(
                        "Queued event: %s%s",
                        event.message,
                        f" (repeat {idx}/{burst_count})" if burst_count > 1 else "",
                    )

        self.store.upsert_programs(programs, observed_at_iso)

    def _build_deadline_map(
        self,
        payloads: Iterable[Dict[str, object]],
        programs: Iterable[ProgramRecord],
        observed_at: datetime,
    ) -> Dict[str, datetime]:
        deadline_by_university: Dict[str, datetime] = {}

        for payload in payloads:
            details = payload.get("detailTargets", []) or []
            for row in details:
                university = str(row.get("university_norm") or row.get("university") or "").strip()
                close_at_kst = str(row.get("close_at_kst") or "").strip()
                if not university or not close_at_kst:
                    continue
                try:
                    close_dt = datetime.fromisoformat(close_at_kst)
                except ValueError:
                    continue

                prev = deadline_by_university.get(university)
                if prev is None or close_dt < prev:
                    deadline_by_university[university] = close_dt

        if self.config.force_deadline_minutes is not None:
            forced = observed_at.astimezone(KST) + timedelta(
                minutes=self.config.force_deadline_minutes
            )
            universities = {
                p.university
                for p in programs
                if _is_med_dent_department(p.department)
            }
            for university in universities:
                deadline_by_university[university] = forced
            return deadline_by_university

        manual_overrides = load_deadline_overrides(self.config.deadlines_csv_path)
        if manual_overrides:
            for university, close_dt in manual_overrides.items():
                deadline_by_university[university] = close_dt
            LOGGER.debug(
                "Loaded manual deadlines: %s universities (path=%s)",
                len(manual_overrides),
                self.config.deadlines_csv_path,
            )

        return deadline_by_university

    def _queue_preclose_alerts(
        self,
        *,
        observed_at: datetime,
        observed_at_iso: str,
        programs: Iterable[ProgramRecord],
        deadline_by_university: Dict[str, datetime],
    ) -> None:
        now_kst = observed_at.astimezone(KST)
        target_universities = {
            p.university
            for p in programs
            if _is_med_dent_department(p.department) and (p.quota or 0) > 0
        }

        for university in sorted(target_universities):
            close_dt = deadline_by_university.get(university)
            if close_dt is None:
                continue

            remaining_seconds = (close_dt - now_kst).total_seconds()
            if not (0 < remaining_seconds <= 3600):
                continue

            meta_key = f"deadline_alert_sent::{university}::{close_dt.isoformat(timespec='minutes')}"
            if self.store.get_meta(meta_key) == "1":
                continue

            message = (
                f"[마감 1시간 전] {university}\n"
                "의예/치의예 모집 마감 임박\n"
                f"남은 시간: {_format_remaining(remaining_seconds)}\n"
                f"마감 시각: {_format_kst(close_dt)}"
            )
            message_id = _hash_id("deadline-1h", meta_key)
            queued = self.store.queue_message(
                message_id=message_id,
                kind="deadline_1h",
                message=message,
                created_at=observed_at_iso,
            )
            if queued:
                LOGGER.info("Queued deadline alert: %s", university)
                self.store.set_meta(meta_key, "1")

    def _event_burst_count(
        self,
        *,
        department: str,
        university: str,
        observed_at: datetime,
        deadline_by_university: Dict[str, datetime],
    ) -> int:
        if not _is_med_dent_department(department):
            return 1

        close_dt = deadline_by_university.get(university)
        if close_dt is None:
            return 1

        remaining_seconds = (close_dt - observed_at.astimezone(KST)).total_seconds()
        if 0 < remaining_seconds < 3600:
            return 5
        return 1

    def _on_cycle_success(self, now_dt: datetime) -> None:
        now_iso = _iso(now_dt)

        fail_started = self.store.get_meta("failure_started_at")
        fail_alert_sent = self.store.get_meta("failure_alert_sent") == "1"

        if fail_started and fail_alert_sent:
            started_dt = _parse_iso(fail_started)
            duration_sec = int((now_dt - started_dt).total_seconds())
            minutes = max(1, duration_sec // 60)
            message = (
                "[모니터 상태] 수집이 복구되었습니다.\n"
                f"장애 시작: {_format_kst(started_dt)}\n"
                f"복구 시각: {_format_kst(now_dt)}\n"
                f"장애 지속: 약 {minutes}분"
            )
            recovery_id = _hash_id("health-recovery", f"{fail_started}|{now_iso}")
            self.store.queue_message(recovery_id, "health_recovery", message, now_iso)

        self.store.delete_meta("failure_started_at")
        self.store.delete_meta("failure_alert_sent")
        self.store.set_meta("last_success_at", now_iso)

    def _on_cycle_failure(self, now_dt: datetime, error: Exception) -> None:
        now_iso = _iso(now_dt)
        failure_started = self.store.get_meta("failure_started_at")

        if not failure_started:
            self.store.set_meta("failure_started_at", now_iso)
            failure_started = now_iso

        started_dt = _parse_iso(failure_started)
        elapsed_seconds = int((now_dt - started_dt).total_seconds())
        fail_alert_sent = self.store.get_meta("failure_alert_sent") == "1"

        if (
            not fail_alert_sent
            and elapsed_seconds >= self.config.failure_alert_threshold_seconds
        ):
            minutes = max(1, elapsed_seconds // 60)
            message = (
                "[모니터 상태] 수집 장애가 발생했습니다.\n"
                f"장애 시작: {_format_kst(started_dt)}\n"
                f"현재 지속: 약 {minutes}분\n"
                f"최근 오류: {type(error).__name__}: {error}"
            )
            health_id = _hash_id("health-down", failure_started)
            self.store.queue_message(health_id, "health_down", message, now_iso)
            self.store.set_meta("failure_alert_sent", "1")

    def _dispatch_outbox(self) -> None:
        pending = self.store.fetch_pending_messages(limit=20)
        if not pending:
            return

        for row in pending:
            try:
                self.notifier.send_message(row["message"])
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("Failed to send Telegram message id=%s: %s", row["id"], exc)
                continue

            self.store.mark_message_sent(row["id"], _iso(_now_utc()))
            LOGGER.info("Sent Telegram message id=%s kind=%s", row["id"], row["kind"])
