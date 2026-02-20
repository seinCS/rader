from uway_monitor.parser import parse_programs


def test_parse_programs_filters_and_extracts_quota() -> None:
    payload = {
        "tables": [
            {
                "index": 0,
                "headers": ["대학명", "모집단위", "모집인원", "경쟁률"],
                "rows": [
                    ["대학명", "모집단위", "모집인원", "경쟁률"],
                    ["서울대학교", "의예과", "0", "0.0:1"],
                    ["", "치의예과", "-", ""],
                    ["한양대학교", "의학과", "3명", ""],
                    ["전남대학교", "치의학과(학·석사통합과정)", "8", ""],
                    ["경희대학교", "스포츠의학과", "2", ""],
                    ["원광대학교", "한의예과", "9", ""],
                    ["경북대학교", "수의예과", "8", ""],
                ],
            }
        ]
    }

    programs = parse_programs(
        payload,
        source_name="유웨이",
        include_keywords=("의예과", "의학과"),
        exclude_keywords=("수의예과", "한의예과"),
    )

    got = {
        (program.university, program.department): program.quota
        for program in programs
    }

    assert got[("서울대학교", "의예과")] == 0
    assert got[("서울대학교", "치의예과")] is None
    assert got[("한양대학교", "의학과")] == 3
    assert got[("전남대학교", "치의학과(학·석사통합과정)")] == 8
    assert ("경북대학교", "수의예과") not in got
    assert ("원광대학교", "한의예과") not in got
    assert ("경희대학교", "스포츠의학과") not in got


def test_parse_programs_prefers_larger_duplicate_quota() -> None:
    payload = {
        "tables": [
            {
                "index": 0,
                "headers": ["대학명", "모집단위", "모집인원"],
                "rows": [
                    ["A대학교", "의예과", "2"],
                    ["A대학교", "의예과", "4"],
                ],
            }
        ]
    }

    programs = parse_programs(
        payload,
        source_name="유웨이",
        include_keywords=("의예과", "의학과"),
        exclude_keywords=("수의예과", "한의예과"),
    )

    assert len(programs) == 1
    assert programs[0].quota == 4


def test_parse_programs_uses_university_hint_when_table_has_no_university_column() -> None:
    payload = {
        "tables": [
            {
                "index": 0,
                "university_hint": "경북대학교 가나U",
                "headers": ["계열", "대학", "모집단위", "모집인원", "지원인원", "경쟁률"],
                "rows": [
                    ["자연", "의과대학", "의예과", "13", "60", "4.62 : 1"],
                ],
            }
        ]
    }

    programs = parse_programs(
        payload,
        source_name="유웨이",
        include_keywords=("의예과", "의학과"),
        exclude_keywords=("수의예과", "한의예과"),
    )

    assert len(programs) == 1
    assert programs[0].university == "경북대학교"
    assert programs[0].department == "의예과"
    assert programs[0].quota == 13


def test_parse_programs_extracts_admission_type_from_table_title() -> None:
    payload = {
        "tables": [
            {
                "index": 0,
                "table_title": "가군 일반전형 경쟁률 현황",
                "university_hint": "경북대학교",
                "headers": ["계열", "대학", "모집단위", "모집인원"],
                "rows": [
                    ["자연", "의과대학", "의예과", "2"],
                ],
            }
        ]
    }

    programs = parse_programs(
        payload,
        source_name="유웨이",
        include_keywords=("의예과", "의학과"),
        exclude_keywords=("수의예과", "한의예과"),
    )

    assert len(programs) == 1
    assert programs[0].admission_type == "가군 일반전형"
