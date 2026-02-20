from __future__ import annotations

import argparse
import html
import os
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

KST = ZoneInfo("Asia/Seoul")


def _now_kst() -> datetime:
    return datetime.now(timezone.utc).astimezone(KST)


def _parse_iso(value: str, *, default_tz: ZoneInfo | timezone) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=default_tz)
    return parsed


def _fmt_kst(value: str, *, default_tz: ZoneInfo | timezone = timezone.utc) -> str:
    dt = _parse_iso(value, default_tz=default_tz)
    if dt is None:
        return "-"
    return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def _fmt_remaining(close_at_iso: str, *, now_kst: datetime) -> str:
    dt = _parse_iso(close_at_iso, default_tz=KST)
    if dt is None:
        return "-"
    remaining = int((dt.astimezone(KST) - now_kst).total_seconds())
    if remaining <= 0:
        return "마감"
    if remaining < 60:
        return f"{remaining}초"
    minutes = remaining // 60
    if minutes < 60:
        return f"{minutes}분"
    hours = minutes // 60
    mins = minutes % 60
    return f"{hours}시간 {mins}분"


def _remaining_seconds(close_at_iso: str, *, now_kst: datetime) -> Optional[int]:
    dt = _parse_iso(close_at_iso, default_tz=KST)
    if dt is None:
        return None
    return int((dt.astimezone(KST) - now_kst).total_seconds())


def _deadline_status(close_at_iso: str, *, now_kst: datetime) -> tuple[str, str]:
    remaining = _remaining_seconds(close_at_iso, now_kst=now_kst)
    if remaining is None:
        return ("미등록", "status-none")
    if remaining <= 0:
        return ("마감", "status-closed")
    if remaining <= 3600:
        return ("임박(1시간)", "status-urgent")
    if remaining <= 86400:
        return ("오늘 마감", "status-soon")
    return ("진행중", "status-open")


def _h(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _db_exists(db_path: str) -> bool:
    return os.path.exists(db_path)


def _load_snapshot(db_path: str) -> Dict[str, Any]:
    if not _db_exists(db_path):
        return {
            "programs": [],
            "deadlines": [],
            "outbox_recent": [],
            "meta": {},
            "pending_count": 0,
            "db_exists": False,
        }

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        state_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(state)").fetchall()
        }
        has_admission_type = "admission_type" in state_columns

        programs = [
            dict(row)
            for row in conn.execute(
                (
                    """
                    SELECT
                        program_key,
                        source,
                        university,
                        department,
                        admission_type,
                        quota,
                        first_seen_at,
                        last_seen_at
                    FROM state
                    ORDER BY university, department
                    """
                    if has_admission_type
                    else
                    """
                    SELECT
                        program_key,
                        source,
                        university,
                        department,
                        '' AS admission_type,
                        quota,
                        first_seen_at,
                        last_seen_at
                    FROM state
                    ORDER BY university, department
                    """
                )
            ).fetchall()
        ]

        meta = {
            row["key"]: row["value"]
            for row in conn.execute("SELECT key, value FROM meta").fetchall()
        }

        outbox_recent = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, kind, message, created_at, sent_at
                FROM outbox
                ORDER BY created_at DESC
                LIMIT 80
                """
            ).fetchall()
        ]

        pending_count = int(
            conn.execute(
                "SELECT COUNT(*) AS cnt FROM outbox WHERE sent_at IS NULL"
            ).fetchone()["cnt"]
        )

        deadlines: List[Dict[str, Any]] = []
        try:
            deadlines = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT university, close_at_kst, updated_at
                    FROM deadlines
                    ORDER BY close_at_kst ASC, university ASC
                    """
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            deadlines = []

        return {
            "programs": programs,
            "deadlines": deadlines,
            "outbox_recent": outbox_recent,
            "meta": meta,
            "pending_count": pending_count,
            "db_exists": True,
        }
    finally:
        conn.close()


def _build_university_rows(
    programs: List[Dict[str, Any]],
    deadlines: List[Dict[str, Any]],
    *,
    now_kst: datetime,
) -> List[Dict[str, Any]]:
    deadline_by_university = {row["university"]: row["close_at_kst"] for row in deadlines}

    grouped: Dict[str, Dict[str, Any]] = {}
    for row in programs:
        university = row["university"]
        group = grouped.setdefault(
            university,
            {
                "university": university,
                "program_count": 0,
                "positive_count": 0,
                "quota_total": 0,
                "last_seen_at": "",
            },
        )
        group["program_count"] += 1
        quota = row["quota"]
        if isinstance(quota, int) and quota > 0:
            group["positive_count"] += 1
            group["quota_total"] += quota
        if row["last_seen_at"] > group["last_seen_at"]:
            group["last_seen_at"] = row["last_seen_at"]

    rows: List[Dict[str, Any]] = []
    for university, group in grouped.items():
        close_at_kst = deadline_by_university.get(university, "")
        rows.append(
            {
                **group,
                "close_at_kst": close_at_kst,
                "remaining": _fmt_remaining(close_at_kst, now_kst=now_kst)
                if close_at_kst
                else "-",
            }
        )

    rows.sort(
        key=lambda item: (
            -int(item["positive_count"]),
            -int(item["quota_total"]),
            item["university"],
        )
    )
    return rows


def _render_dashboard_html(db_path: str, refresh_seconds: int) -> str:
    snapshot = _load_snapshot(db_path)
    now_kst = _now_kst()

    programs = snapshot["programs"]
    deadlines = snapshot["deadlines"]
    outbox_recent = snapshot["outbox_recent"]
    meta = snapshot["meta"]

    tracked_count = len(programs)
    positive_count = sum(
        1 for row in programs if isinstance(row["quota"], int) and row["quota"] > 0
    )
    total_quota = sum(
        int(row["quota"]) for row in programs if isinstance(row["quota"], int) and row["quota"] > 0
    )
    university_count = len({row["university"] for row in programs})
    pending_count = snapshot["pending_count"]
    last_success_at = _fmt_kst(meta.get("last_success_at", ""))
    baseline_ready = "예" if meta.get("baseline_ready") == "1" else "아니오"

    deadline_row_by_university = {row["university"]: row for row in deadlines}
    deadline_by_university = {row["university"]: row["close_at_kst"] for row in deadlines}
    university_rows = _build_university_rows(programs, deadlines, now_kst=now_kst)

    deadline_monitor_rows: List[Dict[str, Any]] = []
    for row in university_rows:
        deadline_row = deadline_row_by_university.get(row["university"], {})
        close_at_kst = str(deadline_row.get("close_at_kst") or "")
        status_label, status_class = _deadline_status(close_at_kst, now_kst=now_kst)
        remaining_seconds = _remaining_seconds(close_at_kst, now_kst=now_kst)
        deadline_monitor_rows.append(
            {
                "university": row["university"],
                "close_at_kst": close_at_kst,
                "remaining": _fmt_remaining(close_at_kst, now_kst=now_kst)
                if close_at_kst
                else "-",
                "status_label": status_label,
                "status_class": status_class,
                "updated_at": str(deadline_row.get("updated_at") or ""),
                "sort_key": (
                    remaining_seconds
                    if remaining_seconds is not None
                    else 10**9
                ),
            }
        )
    deadline_monitor_rows.sort(key=lambda item: (item["sort_key"], item["university"]))

    deadline_registered_count = sum(
        1 for item in deadline_monitor_rows if item["close_at_kst"]
    )
    deadline_urgent_count = sum(
        1 for item in deadline_monitor_rows if item["status_class"] == "status-urgent"
    )
    deadline_closed_count = sum(
        1 for item in deadline_monitor_rows if item["status_class"] == "status-closed"
    )

    if not snapshot["db_exists"]:
        return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="refresh" content="{refresh_seconds}" />
  <title>의대/치대 추가모집 대시보드</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 24px; color: #111; }}
    .card {{ border: 1px solid #ddd; border-radius: 12px; padding: 16px; max-width: 720px; }}
    code {{ background: #f7f7f7; padding: 2px 6px; border-radius: 6px; }}
  </style>
</head>
<body>
  <h1>의대/치대 추가모집 대시보드</h1>
  <div class="card">
    <p>DB 파일을 찾을 수 없습니다.</p>
    <p>경로: <code>{_h(db_path)}</code></p>
    <p>먼저 모니터를 1회 이상 실행해 상태 DB를 생성하세요.</p>
  </div>
</body>
</html>"""

    university_rows_html = "\n".join(
        f"""
        <tr>
          <td>{_h(row['university'])}</td>
          <td class="num">{row['program_count']}</td>
          <td class="num">{row['positive_count']}</td>
          <td class="num">{row['quota_total']}</td>
          <td>{_h(_fmt_kst(row['close_at_kst'], default_tz=KST) if row['close_at_kst'] else '-')}</td>
          <td>{_h(row['remaining'])}</td>
          <td>{_h(_fmt_kst(row['last_seen_at']))}</td>
        </tr>
        """
        for row in university_rows
    )

    deadline_rows_html = "\n".join(
        f"""
        <tr>
          <td>{_h(row['university'])}</td>
          <td>{_h(_fmt_kst(row['close_at_kst'], default_tz=KST) if row['close_at_kst'] else '-')}</td>
          <td>{_h(row['remaining'])}</td>
          <td><span class="badge {row['status_class']}">{_h(row['status_label'])}</span></td>
          <td>{_h(_fmt_kst(row['updated_at']))}</td>
        </tr>
        """
        for row in deadline_monitor_rows
    )

    programs_rows_html = "\n".join(
        f"""
        <tr data-row="program">
          <td>{_h(row['university'])}</td>
          <td>{_h(row['admission_type'] or '-')}</td>
          <td>{_h(row['department'])}</td>
          <td class="num">{_h(row['quota'] if row['quota'] is not None else '-')}</td>
          <td>{_h(row['source'])}</td>
          <td>{_h(_fmt_kst(deadline_by_university.get(row['university'], ''), default_tz=KST))}</td>
          <td>{_h(_fmt_remaining(deadline_by_university.get(row['university'], ''), now_kst=now_kst) if deadline_by_university.get(row['university']) else '-')}</td>
          <td>{_h(_fmt_kst(row['first_seen_at']))}</td>
          <td>{_h(_fmt_kst(row['last_seen_at']))}</td>
        </tr>
        """
        for row in programs
    )

    outbox_rows_html = "\n".join(
        f"""
        <tr>
          <td>{_h(row['kind'])}</td>
          <td>{'전송완료' if row['sent_at'] else '대기중'}</td>
          <td>{_h(_fmt_kst(row['created_at']))}</td>
          <td>{_h(_fmt_kst(row['sent_at']) if row['sent_at'] else '-')}</td>
          <td class="message">{_h(row['message'])}</td>
        </tr>
        """
        for row in outbox_recent
    )

    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="refresh" content="{refresh_seconds}" />
  <title>의대/치대 추가모집 대시보드</title>
  <style>
    :root {{
      --bg: #f5f7fb;
      --card: #ffffff;
      --text: #111827;
      --muted: #6b7280;
      --line: #e5e7eb;
      --accent: #0f766e;
    }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    }}
    .wrap {{ max-width: 1400px; margin: 0 auto; padding: 20px; }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    .sub {{ color: var(--muted); margin-bottom: 14px; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 10px;
      margin-bottom: 12px;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .card .k {{ color: var(--muted); font-size: 12px; margin-bottom: 6px; }}
    .card .v {{ font-size: 24px; font-weight: 700; }}
    .panel {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 12px;
      margin-top: 12px;
    }}
    .panel h2 {{ margin: 0 0 10px; font-size: 16px; }}
    .controls {{
      display: flex;
      gap: 10px;
      align-items: center;
      margin-bottom: 8px;
      flex-wrap: wrap;
    }}
    input[type="search"] {{
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 8px 10px;
      min-width: 260px;
      font-size: 14px;
      background: #fff;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}
    th, td {{
      border-bottom: 1px solid var(--line);
      padding: 8px 6px;
      text-align: left;
      vertical-align: top;
    }}
    th {{ background: #f8fafc; position: sticky; top: 0; z-index: 1; }}
    .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .scroll {{ max-height: 360px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }}
    .badge {{
      display: inline-block;
      border-radius: 999px;
      padding: 2px 8px;
      font-size: 12px;
      font-weight: 600;
      line-height: 1.5;
      border: 1px solid transparent;
    }}
    .status-open {{ background: #ecfdf5; border-color: #10b981; color: #065f46; }}
    .status-soon {{ background: #eff6ff; border-color: #60a5fa; color: #1e3a8a; }}
    .status-urgent {{ background: #fff7ed; border-color: #fb923c; color: #9a3412; }}
    .status-closed {{ background: #fef2f2; border-color: #f87171; color: #991b1b; }}
    .status-none {{ background: #f3f4f6; border-color: #d1d5db; color: #374151; }}
    .message {{
      white-space: pre-wrap;
      word-break: break-word;
      line-height: 1.4;
      max-width: 680px;
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>의대/치대 추가모집 대시보드</h1>
    <div class="sub">
      갱신시각: {_h(now_kst.strftime("%Y-%m-%d %H:%M:%S KST"))} · 자동 새로고침 {refresh_seconds}초 · DB: {_h(db_path)}
    </div>

    <div class="grid">
      <div class="card"><div class="k">추적 프로그램</div><div class="v">{tracked_count}</div></div>
      <div class="card"><div class="k">모집중(인원>0)</div><div class="v">{positive_count}</div></div>
      <div class="card"><div class="k">총 모집인원</div><div class="v">{total_quota}</div></div>
      <div class="card"><div class="k">대학 수</div><div class="v">{university_count}</div></div>
      <div class="card"><div class="k">전송 대기 알림</div><div class="v">{pending_count}</div></div>
      <div class="card"><div class="k">마감시각 등록 대학</div><div class="v">{deadline_registered_count}</div></div>
      <div class="card"><div class="k">마감 임박(1시간)</div><div class="v">{deadline_urgent_count}</div></div>
      <div class="card"><div class="k">마감 완료</div><div class="v">{deadline_closed_count}</div></div>
      <div class="card"><div class="k">마지막 성공 수집</div><div class="v" style="font-size:16px">{_h(last_success_at)}</div></div>
      <div class="card"><div class="k">베이스라인 완료</div><div class="v" style="font-size:16px">{baseline_ready}</div></div>
    </div>

    <div class="panel">
      <h2>접수 마감 현황</h2>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>대학</th>
              <th>마감시각(KST)</th>
              <th>남은시간</th>
              <th>상태</th>
              <th>기준 업데이트(KST)</th>
            </tr>
          </thead>
          <tbody>
            {deadline_rows_html}
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <h2>대학별 요약</h2>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>대학</th>
              <th class="num">학과수</th>
              <th class="num">모집중</th>
              <th class="num">총인원</th>
              <th>마감시각(KST)</th>
              <th>남은시간</th>
              <th>최근수집(KST)</th>
            </tr>
          </thead>
          <tbody>
            {university_rows_html}
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <h2>학과별 상세</h2>
      <div class="controls">
        <input id="q" type="search" placeholder="대학/학과/소스 검색" />
      </div>
      <div class="scroll">
        <table id="programs">
          <thead>
            <tr>
              <th>대학</th>
              <th>전형</th>
              <th>학과</th>
              <th class="num">모집인원</th>
              <th>소스</th>
              <th>마감시각(KST)</th>
              <th>남은시간</th>
              <th>최초수집(KST)</th>
              <th>최근수집(KST)</th>
            </tr>
          </thead>
          <tbody>
            {programs_rows_html}
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <h2>최근 알림 로그</h2>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>종류</th>
              <th>상태</th>
              <th>생성시각(KST)</th>
              <th>전송시각(KST)</th>
              <th>메시지</th>
            </tr>
          </thead>
          <tbody>
            {outbox_rows_html}
          </tbody>
        </table>
      </div>
    </div>
  </div>
  <script>
    const input = document.getElementById("q");
    const rows = Array.from(document.querySelectorAll("#programs tbody tr"));
    input.addEventListener("input", () => {{
      const q = input.value.trim().toLowerCase();
      for (const row of rows) {{
        const txt = row.innerText.toLowerCase();
        row.style.display = !q || txt.includes(q) ? "" : "none";
      }}
    }});
  </script>
</body>
</html>"""


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, server_address: tuple[str, int], db_path: str, refresh_seconds: int):
        super().__init__(server_address, DashboardHandler)
        self.db_path = db_path
        self.refresh_seconds = refresh_seconds


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardServer

    def do_GET(self) -> None:  # noqa: N802
        if self.path not in {"/", "/index.html"}:
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Not Found".encode("utf-8"))
            return

        body = _render_dashboard_html(
            self.server.db_path,
            self.server.refresh_seconds,
        ).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


def _default_db_path() -> str:
    load_dotenv(override=False)
    return os.getenv("DB_PATH", "data/monitor.db")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serve monitor dashboard from SQLite DB.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--db-path", default=_default_db_path())
    parser.add_argument("--refresh-seconds", type=int, default=20)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    server = DashboardServer(
        (args.host, args.port),
        db_path=args.db_path,
        refresh_seconds=args.refresh_seconds,
    )
    print(f"Dashboard listening on http://{args.host}:{args.port} (db={args.db_path})")
    server.serve_forever()


if __name__ == "__main__":
    main()
