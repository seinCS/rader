from uway_monitor.models import ProgramRecord
from uway_monitor.monitor import (
    _apply_manual_overrides,
    _format_remaining,
    _is_med_dent_department,
    _merge_programs_by_key,
)


def test_is_med_dent_department() -> None:
    assert _is_med_dent_department("의예과")
    assert _is_med_dent_department("치의예과")
    assert _is_med_dent_department("치의학과(학·석사통합과정)")
    assert _is_med_dent_department("의학과(의예과)")

    assert not _is_med_dent_department("스포츠의학과")
    assert not _is_med_dent_department("수산생명의학과")


def test_format_remaining() -> None:
    assert _format_remaining(59) == "59초"
    assert _format_remaining(120) == "2분"
    assert _format_remaining(3700) == "1시간 1분"


def test_merge_programs_by_key_union_and_overlap() -> None:
    merged = _merge_programs_by_key(
        [
            [
                ProgramRecord("유웨이", "경북대학교", "의예과", 12),
                ProgramRecord("유웨이", "연세대학교", "의예과", 5),
            ],
            [
                ProgramRecord("진학사", "경북대학교", "의예과", 13),
                ProgramRecord("진학사", "서울대학교", "의예과", 3),
            ],
        ]
    )

    got = {(row.university, row.department): (row.source, row.quota) for row in merged}

    assert got[("경북대학교", "의예과")] == ("유웨이+진학사", 13)
    assert got[("연세대학교", "의예과")] == ("유웨이", 5)
    assert got[("서울대학교", "의예과")] == ("진학사", 3)


def test_apply_manual_overrides_adds_missing_and_updates_source() -> None:
    base = [
        ProgramRecord("유웨이+진학사", "계명대학교", "의예과", 1),
    ]
    overrides = [
        ProgramRecord("수동", "계명대학교", "의예과", 2),
        ProgramRecord("수동", "경북대학교", "의예과", 2),
    ]

    merged = _apply_manual_overrides(base, overrides)
    got = {(row.university, row.department): (row.source, row.quota) for row in merged}

    assert got[("계명대학교", "의예과")] == ("수동+유웨이+진학사", 2)
    assert got[("경북대학교", "의예과")] == ("수동", 2)
