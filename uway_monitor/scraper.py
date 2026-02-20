from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Sequence
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import sync_playwright

KST = ZoneInfo("Asia/Seoul")
SOURCE_NAME_UWAY = "유웨이"
SOURCE_NAME_JINHAK = "진학사"
_UNIVERSITY_TRAILING_GROUP_RE = re.compile(r"\s+(?:[가나다라마바사아자차카타파하]+U?|U)$")
_DATE_TIME_RE = re.compile(
    r"(\d{4})\.(\d{1,2})\.(\d{1,2})(?:\s*(\d{1,2}):(\d{2}))?"
)
_DATE_TIME_HYPHEN_RE = re.compile(
    r"(\d{4})-(\d{1,2})-(\d{1,2})(?:\s*(\d{1,2}):(\d{2}))?"
)


def _load_page(page: Page, url: str, timeout_ms: int, *, wait_networkidle: bool) -> None:
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        page.goto(url, wait_until="load", timeout=timeout_ms)

    if wait_networkidle:
        try:
            page.wait_for_load_state("networkidle", timeout=8_000)
        except PlaywrightTimeoutError:
            pass
        time.sleep(1.0)
    else:
        page.wait_for_timeout(700)


def _normalize_url(base_url: str, href: str) -> str:
    candidate = (href or "").strip()
    if not candidate:
        return ""
    if candidate.startswith("javascript:"):
        return ""
    return urljoin(base_url, candidate)


def _normalize_university_name(university: str) -> str:
    text = " ".join((university or "").split())
    text = _UNIVERSITY_TRAILING_GROUP_RE.sub("", text)
    return " ".join(text.split())


def _parse_deadline_kst(period_text: str) -> str:
    text = " ".join((period_text or "").split())
    matches = list(_DATE_TIME_RE.finditer(text))
    if not matches:
        matches = list(_DATE_TIME_HYPHEN_RE.finditer(text))
    if not matches:
        return ""

    last = matches[-1]
    year = int(last.group(1))
    month = int(last.group(2))
    day = int(last.group(3))
    hour = int(last.group(4)) if last.group(4) else 23
    minute = int(last.group(5)) if last.group(5) else 59

    try:
        close_dt = datetime(year, month, day, hour, minute, tzinfo=KST)
    except ValueError:
        return ""

    return close_dt.isoformat(timespec="minutes")


def _parse_iso_kst(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""

    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return ""

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    else:
        dt = dt.astimezone(KST)
    return dt.isoformat(timespec="minutes")


def _extract_uway_listing_rows(page: Page, base_url: str) -> List[Dict[str, str]]:
    rows = page.evaluate(
        """
        () => {
          const clean = (value) => (value || "").replace(/\\s+/g, " ").trim();
          const result = [];

          const table = [...document.querySelectorAll("table")].find((candidate) => {
            const headText = clean(candidate.innerText);
            return headText.includes("접수대학/기관명") && headText.includes("경쟁률");
          });
          if (!table) return result;

          const trs = [...table.querySelectorAll("tbody tr")];
          for (const tr of trs) {
            const tds = [...tr.querySelectorAll("td")];
            if (tds.length < 7) continue;
            const university = clean(tds[4].innerText);
            const periodText = clean(tds[5].innerText);
            const statusCell = tds[6];
            const statusText = clean(statusCell.innerText);
            const ratioLink = statusCell.querySelector("a.link");
            const ratioHref = ratioLink ? ratioLink.getAttribute("href") : "";
            result.push({
              university,
              periodText,
              statusText,
              ratioHref,
            });
          }
          return result;
        }
        """
    )

    normalized: List[Dict[str, str]] = []
    for row in rows:
        ratio_url = _normalize_url(base_url, row.get("ratioHref", ""))
        university = (row.get("university") or "").strip()
        period_text = (row.get("periodText") or "").strip()
        normalized.append(
            {
                "university": university,
                "university_norm": _normalize_university_name(university),
                "period_text": period_text,
                "close_at_kst": _parse_deadline_kst(period_text),
                "status_text": (row.get("statusText") or "").strip(),
                "ratio_url": ratio_url,
            }
    )
    return normalized


def _parse_jinhak_listing_payload(raw_payload: str, base_url: str) -> List[Dict[str, str]]:
    if not raw_payload:
        return []

    try:
        parsed = json.loads(raw_payload)
    except json.JSONDecodeError:
        return []

    if not isinstance(parsed, dict):
        return []

    columns = parsed.get("Columns")
    rows = parsed.get("Rows")
    if not isinstance(columns, list) or not isinstance(rows, list):
        return []

    col_index = {str(name): idx for idx, name in enumerate(columns)}

    def get_cell(cells: Sequence[Any], column: str) -> str:
        idx = col_index.get(column)
        if idx is None or idx >= len(cells):
            return ""
        value = cells[idx]
        return str(value).strip() if value is not None else ""

    normalized: List[Dict[str, str]] = []
    for raw_row in rows:
        if not isinstance(raw_row, list):
            continue

        university = get_cell(raw_row, "UnivName")
        apply_from = get_cell(raw_row, "ApplyFromTime")
        apply_to = get_cell(raw_row, "ApplyToTime")
        ratio_url = _normalize_url(base_url, get_cell(raw_row, "RatioLink"))

        if apply_from and apply_to:
            period_text = f"{apply_from} ~ {apply_to}"
        else:
            period_text = apply_to or apply_from

        normalized.append(
            {
                "university": university,
                "university_norm": _normalize_university_name(university),
                "period_text": period_text,
                "close_at_kst": _parse_iso_kst(apply_to),
                "status_text": "경쟁률 보기" if ratio_url else "",
                "category_name": get_cell(raw_row, "CategoryName"),
                "category_display_name": get_cell(raw_row, "CategoryDisplayName"),
                "ratio_url": ratio_url,
            }
        )

    return normalized


def _extract_jinhak_listing_rows(page: Page, base_url: str) -> List[Dict[str, str]]:
    raw_payload = page.evaluate(
        """
        () => {
          const hidden = document.getElementById("hdnResultNow");
          if (!hidden) return "";
          return hidden.value || hidden.getAttribute("value") || "";
        }
        """
    )
    parsed = _parse_jinhak_listing_payload(str(raw_payload or ""), base_url)
    if parsed:
        return parsed

    # hdnResultNow is cleared by site JS right after initial parsing.
    # Fallback to already-rendered list items in #nowResults.
    rows = page.evaluate(
        """
        () => {
          const clean = (value) => (value || "").replace(/\\s+/g, " ").trim();
          const items = [...document.querySelectorAll("#nowResults > li")];

          return items.map((li) => {
            const titleSpans = [...li.querySelectorAll(".info .title span")].map((el) => clean(el.innerText));
            const detailSpans = [...li.querySelectorAll("p.detail > span")].map((el) => clean(el.innerText));
            const dateText = clean(li.querySelector("p.detail .date")?.innerText || "");
            const rateButton = li.querySelector(".btns .rate");
            const ratioHref = rateButton
              ? (rateButton.getAttribute("data-link") || rateButton.getAttribute("href") || "")
              : "";

            return {
              university: titleSpans[0] || "",
              categoryDisplayName: titleSpans[1] || "",
              categoryName: detailSpans[0] || "",
              periodText: dateText,
              statusText: clean(rateButton?.innerText || ""),
              ratioHref,
            };
          });
        }
        """
    )

    normalized: List[Dict[str, str]] = []
    for row in rows:
        university = (row.get("university") or "").strip()
        period_text = (row.get("periodText") or "").strip()
        ratio_url = _normalize_url(base_url, row.get("ratioHref", ""))
        normalized.append(
            {
                "university": university,
                "university_norm": _normalize_university_name(university),
                "period_text": period_text,
                "close_at_kst": _parse_deadline_kst(period_text),
                "status_text": (row.get("statusText") or "").strip(),
                "category_name": (row.get("categoryName") or "").strip(),
                "category_display_name": (row.get("categoryDisplayName") or "").strip(),
                "ratio_url": ratio_url,
            }
        )

    return normalized


def _extract_tables_from_frame(frame: Any) -> List[Dict[str, Any]]:
    try:
        tables = frame.evaluate(
            """
            () => {
              const clean = (value) => (value || "").replace(/\\s+/g, " ").trim();
              const tableToData = (table, index) => {
                const findTableTitle = () => {
                  const clean = (value) => (value || "").replace(/\s+/g, " ").trim();

                  const candidates = [
                    table.closest(".DivType"),
                    table.parentElement,
                    table.closest("div"),
                  ].filter(Boolean);

                  for (const root of candidates) {
                    const titleNode = root.querySelector("h1, h2, h3, h4, h5, .bul");
                    if (titleNode) {
                      const title = clean(titleNode.innerText);
                      if (title) return title;
                    }
                  }

                  const caption = clean(table.querySelector("caption")?.innerText || "");
                  if (caption) return caption;

                  let prev = table.previousElementSibling;
                  while (prev) {
                    const title = clean(prev.innerText);
                    if (title) return title;
                    prev = prev.previousElementSibling;
                  }

                  return "";
                };

                const rows = [...table.querySelectorAll("tr")]
                  .map((tr) => [...tr.querySelectorAll("th, td")].map((cell) => clean(cell.innerText)))
                  .filter((cells) => cells.length > 0 && cells.some(Boolean));

                const headerRows = [...table.querySelectorAll("thead tr")]
                  .map((tr) => [...tr.querySelectorAll("th, td")].map((cell) => clean(cell.innerText)))
                  .filter((cells) => cells.length > 0 && cells.some(Boolean));

                const headers = headerRows.length > 0
                  ? headerRows[headerRows.length - 1]
                  : (rows.length > 0 ? rows[0] : []);

                return {
                  index,
                  table_title: findTableTitle(),
                  headers,
                  rows,
                };
              };

              return [...document.querySelectorAll("table")].map((table, index) => tableToData(table, index));
            }
            """
        )
    except PlaywrightError:
        return []

    frame_url = getattr(frame, "url", "") or ""
    for table in tables:
        table["frameUrl"] = frame_url
    return tables


def _extract_detail_tables(page: Page) -> List[Dict[str, Any]]:
    tables: List[Dict[str, Any]] = []
    frames = page.frames
    for frame in frames:
        tables.extend(_extract_tables_from_frame(frame))
    return tables


def _is_allowed_university(university: str, allow_keywords: Sequence[str]) -> bool:
    if not allow_keywords:
        return True
    return any(keyword in university for keyword in allow_keywords)


def _collect_detail_targets(
    listing_rows: Sequence[Dict[str, str]],
    *,
    university_allow_keywords: Sequence[str],
    extra_filter: Callable[[Dict[str, str]], bool],
) -> List[Dict[str, str]]:
    targets: List[Dict[str, str]] = []
    seen_links = set()
    for row in listing_rows:
        ratio_url = row.get("ratio_url", "")
        if not ratio_url:
            continue
        if ratio_url in seen_links:
            continue
        if not _is_allowed_university(
            row.get("university_norm", "") or row.get("university", ""),
            university_allow_keywords,
        ):
            continue
        if not extra_filter(row):
            continue

        seen_links.add(ratio_url)
        targets.append(row)
    return targets


def _collect_detail_tables(
    *,
    browser: Any,
    timeout_ms: int,
    targets: Sequence[Dict[str, str]],
) -> Dict[str, Any]:
    detail_page = browser.new_page(locale="ko-KR")
    aggregated_tables: List[Dict[str, Any]] = []
    detail_success_count = 0
    detail_failure_count = 0
    failures: List[Dict[str, str]] = []

    for row in targets:
        ratio_url = row["ratio_url"]
        last_error = None
        for _ in range(2):
            try:
                _load_page(detail_page, ratio_url, timeout_ms, wait_networkidle=False)
                detail_tables = _extract_detail_tables(detail_page)
                for table in detail_tables:
                    table["university_hint"] = row["university_norm"] or row["university"]
                    table["detail_url"] = ratio_url
                aggregated_tables.extend(detail_tables)
                detail_success_count += 1
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                time.sleep(0.7)

        if last_error is not None:
            detail_failure_count += 1
            failures.append(
                {
                    "university": row["university_norm"] or row["university"],
                    "url": ratio_url,
                    "error": f"{type(last_error).__name__}: {last_error}",
                }
            )

    detail_page.close()

    return {
        "tables": aggregated_tables,
        "detail_success_count": detail_success_count,
        "detail_failure_count": detail_failure_count,
        "failures": failures,
    }


def _build_payload(
    *,
    source_name: str,
    title: str,
    listing_rows: Sequence[Dict[str, str]],
    targets: Sequence[Dict[str, str]],
    detail_result: Dict[str, Any],
) -> Dict[str, Any]:
    tables = detail_result["tables"]
    row_count = sum(len(table.get("rows", []) or []) for table in tables)

    return {
        "sourceName": source_name,
        "title": title,
        "listingCount": len(listing_rows),
        "detailTargetCount": len(targets),
        "detailSuccessCount": detail_result["detail_success_count"],
        "detailFailureCount": detail_result["detail_failure_count"],
        "tableCount": len(tables),
        "rowCount": row_count,
        "tables": tables,
        "detailTargets": targets,
        "failures": detail_result["failures"][:20],
    }


def scrape_uway_tables(
    url: str,
    *,
    timeout_seconds: int,
    headless: bool,
    university_allow_keywords: Sequence[str],
) -> Dict[str, Any]:
    timeout_ms = timeout_seconds * 1000

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page(locale="ko-KR")
        _load_page(page, url, timeout_ms, wait_networkidle=True)

        listing_rows = _extract_uway_listing_rows(page, url)
        targets = _collect_detail_targets(
            listing_rows,
            university_allow_keywords=university_allow_keywords,
            extra_filter=lambda row: "경쟁률 보기" in row.get("status_text", ""),
        )
        detail_result = _collect_detail_tables(
            browser=browser,
            timeout_ms=timeout_ms,
            targets=targets,
        )

        browser.close()

    return _build_payload(
        source_name=SOURCE_NAME_UWAY,
        title="유웨이 경쟁률 상세 집계",
        listing_rows=listing_rows,
        targets=targets,
        detail_result=detail_result,
    )


def scrape_jinhak_tables(
    url: str,
    *,
    timeout_seconds: int,
    headless: bool,
    university_allow_keywords: Sequence[str],
) -> Dict[str, Any]:
    timeout_ms = timeout_seconds * 1000

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page(locale="ko-KR")
        _load_page(page, url, timeout_ms, wait_networkidle=True)

        listing_rows = _extract_jinhak_listing_rows(page, url)
        targets = _collect_detail_targets(
            listing_rows,
            university_allow_keywords=university_allow_keywords,
            extra_filter=lambda row: (
                "추가" in (row.get("category_name", "") or row.get("category_display_name", ""))
            ),
        )
        detail_result = _collect_detail_tables(
            browser=browser,
            timeout_ms=timeout_ms,
            targets=targets,
        )

        browser.close()

    return _build_payload(
        source_name=SOURCE_NAME_JINHAK,
        title="진학사 경쟁률 상세 집계",
        listing_rows=listing_rows,
        targets=targets,
        detail_result=detail_result,
    )


def scrape_source_tables(
    url: str,
    *,
    timeout_seconds: int,
    headless: bool,
    university_allow_keywords: Sequence[str],
) -> Dict[str, Any]:
    host = urlparse(url).netloc.lower()
    path = urlparse(url).path.lower()

    if "jinhakapply.com" in host and "smartratio" in path:
        return scrape_jinhak_tables(
            url,
            timeout_seconds=timeout_seconds,
            headless=headless,
            university_allow_keywords=university_allow_keywords,
        )

    return scrape_uway_tables(
        url,
        timeout_seconds=timeout_seconds,
        headless=headless,
        university_allow_keywords=university_allow_keywords,
    )
