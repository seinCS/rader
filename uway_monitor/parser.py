from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .models import ProgramRecord
from .text_utils import normalize_text

_UNIVERSITY_HEADERS = ("대학명", "학교명", "접수대학/기관명", "접수대학")
_DEPARTMENT_HEADERS = ("모집단위", "학과", "전공", "모집학과", "모집")
_QUOTA_HEADERS = ("모집인원", "선발인원", "인원", "정원")
_ADMISSION_TYPE_HEADERS = ("전형명", "전형")
_UNIVERSITY_RE = re.compile(r"([가-힣A-Za-z0-9()·\-\s]{2,}?대학교)")
_UNIVERSITY_TRAILING_GROUP_RE = re.compile(r"\s+(?:[가나다라마바사아자차카타파하]+U?|U)$")


def _normalize_university(value: str) -> str:
    text = normalize_text(value)
    text = _UNIVERSITY_TRAILING_GROUP_RE.sub("", text)
    return normalize_text(text)


def _find_header_index(headers: Sequence[str], candidates: Sequence[str]) -> Optional[int]:
    for index, header in enumerate(headers):
        if any(candidate in header for candidate in candidates):
            return index
    return None


def _is_target_department(
    department: str,
    include_keywords: Sequence[str],
    exclude_keywords: Sequence[str],
) -> bool:
    compact = department.replace(" ", "")

    def match_keyword(keyword: str) -> bool:
        key = keyword.replace(" ", "")
        if key == "의학과":
            return compact.startswith("의학과") or compact.startswith("치의학과")
        return key in compact

    if not department:
        return False
    if not any(match_keyword(keyword) for keyword in include_keywords):
        return False
    if any(keyword and keyword.replace(" ", "") in compact for keyword in exclude_keywords):
        return False
    return True


def _extract_university_from_row(cells: Sequence[str]) -> Optional[str]:
    row_text = " ".join(cells)
    match = _UNIVERSITY_RE.search(row_text)
    if match:
        return _normalize_university(match.group(1))
    return None


def _parse_quota(text: str) -> Optional[int]:
    value = normalize_text(text)
    if not value:
        return None

    if value in {"-", "--", "미정", "없음", "N/A", "n/a"}:
        return None

    # 경쟁률(예: 3.21:1) 같은 값을 모집인원으로 오인하지 않도록 제외
    if ":" in value and "명" not in value and "인원" not in value:
        return None

    match = re.search(r"\d[\d,]*", value)
    if not match:
        return None

    number = int(match.group(0).replace(",", ""))
    if number > 500:
        return None
    return number


def _extract_quota(
    row: Sequence[str],
    quota_index: Optional[int],
    dept_index: Optional[int],
) -> Optional[int]:
    if quota_index is not None and quota_index < len(row):
        return _parse_quota(row[quota_index])

    candidate_indices: List[int] = []
    if dept_index is not None:
        candidate_indices.extend(range(dept_index + 1, len(row)))
        candidate_indices.extend(range(max(0, dept_index - 2), dept_index))
    else:
        candidate_indices.extend(range(len(row)))

    seen = set()
    for index in candidate_indices:
        if index in seen or index >= len(row):
            continue
        seen.add(index)
        parsed = _parse_quota(row[index])
        if parsed is not None:
            return parsed

    return None


def _find_department_cell(
    row: Sequence[str],
    dept_index: Optional[int],
    include_keywords: Sequence[str],
) -> Tuple[Optional[str], Optional[int]]:
    if dept_index is not None and dept_index < len(row):
        return row[dept_index], dept_index

    for index, cell in enumerate(row):
        if any(keyword in cell for keyword in include_keywords):
            return cell, index

    return None, None


def _is_header_row(row: Sequence[str], headers: Sequence[str]) -> bool:
    if not row or not headers:
        return False
    if len(row) != len(headers):
        return False

    normalized_row = [normalize_text(cell) for cell in row]
    normalized_headers = [normalize_text(cell) for cell in headers]
    return normalized_row == normalized_headers


def _normalize_admission_type(value: str) -> str:
    text = normalize_text(value)
    if not text:
        return ""
    text = re.sub(r"\s*경쟁률\s*현황$", "", text)
    text = re.sub(r"\s*경쟁률$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_admission_type(
    row: Sequence[str],
    admission_type_index: Optional[int],
    table_title: str,
) -> Optional[str]:
    if admission_type_index is not None and admission_type_index < len(row):
        from_row = _normalize_admission_type(row[admission_type_index])
        if from_row:
            return from_row

    from_title = _normalize_admission_type(table_title)
    return from_title or None


def parse_programs(
    payload: Dict[str, Any],
    *,
    source_name: str,
    include_keywords: Sequence[str],
    exclude_keywords: Sequence[str],
) -> List[ProgramRecord]:
    tables = payload.get("tables", []) or []
    parsed_by_key: Dict[str, ProgramRecord] = {}

    for table in tables:
        headers = [normalize_text(header) for header in table.get("headers", []) or []]
        rows = table.get("rows", []) or []
        table_index = table.get("index", -1)

        university_index = _find_header_index(headers, _UNIVERSITY_HEADERS)
        department_index = _find_header_index(headers, _DEPARTMENT_HEADERS)
        quota_index = _find_header_index(headers, _QUOTA_HEADERS)
        admission_type_index = _find_header_index(headers, _ADMISSION_TYPE_HEADERS)
        table_university_hint = _normalize_university(table.get("university_hint", ""))
        table_title = normalize_text(table.get("table_title", ""))

        last_university: Optional[str] = None

        for row_idx, raw_row in enumerate(rows):
            row = [normalize_text(cell) for cell in raw_row]
            if not row or _is_header_row(row, headers):
                continue

            department_raw, dynamic_dept_index = _find_department_cell(
                row,
                department_index,
                include_keywords,
            )
            department = normalize_text(department_raw or "")
            if not _is_target_department(department, include_keywords, exclude_keywords):
                continue

            if university_index is not None and university_index < len(row):
                candidate_university = _normalize_university(row[university_index])
                if candidate_university:
                    last_university = candidate_university
                university = (
                    candidate_university
                    or last_university
                    or table_university_hint
                    or _extract_university_from_row(row)
                )
            else:
                candidate_university = _extract_university_from_row(row)
                if candidate_university:
                    last_university = candidate_university
                university = candidate_university or last_university or table_university_hint

            if not university:
                # 대학명을 찾지 못한 경우 충돌 최소화를 위해 테이블 인덱스를 붙입니다.
                university = f"미상-T{table_index}"

            quota = _extract_quota(row, quota_index, dynamic_dept_index)
            admission_type = _extract_admission_type(
                row,
                admission_type_index,
                table_title,
            )

            record = ProgramRecord(
                source=source_name,
                university=_normalize_university(university),
                department=department,
                quota=quota,
                admission_type=admission_type,
            )

            existing = parsed_by_key.get(record.program_key)
            if existing is None:
                parsed_by_key[record.program_key] = record
                continue

            # 같은 학교/학과가 중복 노출될 때는 quota가 더 큰 값을 우선합니다.
            if existing.quota is None and record.quota is not None:
                parsed_by_key[record.program_key] = ProgramRecord(
                    source=record.source,
                    university=record.university,
                    department=record.department,
                    quota=record.quota,
                    admission_type=existing.admission_type or record.admission_type,
                )
            elif existing.quota is not None and record.quota is not None and record.quota > existing.quota:
                parsed_by_key[record.program_key] = ProgramRecord(
                    source=record.source,
                    university=record.university,
                    department=record.department,
                    quota=record.quota,
                    admission_type=existing.admission_type or record.admission_type,
                )
            elif existing.admission_type is None and record.admission_type is not None:
                parsed_by_key[record.program_key] = ProgramRecord(
                    source=existing.source,
                    university=existing.university,
                    department=existing.department,
                    quota=existing.quota,
                    admission_type=record.admission_type,
                )

    return list(parsed_by_key.values())


def summarize_targets(programs: Iterable[ProgramRecord]) -> Dict[str, int]:
    total = 0
    with_quota = 0
    positive = 0

    for program in programs:
        total += 1
        if program.quota is not None:
            with_quota += 1
            if program.quota > 0:
                positive += 1

    return {
        "total": total,
        "with_quota": with_quota,
        "positive": positive,
    }
