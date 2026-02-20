from uway_monitor.quotas import load_quota_overrides


def test_load_quota_overrides_parses_and_dedupes(tmp_path) -> None:
    csv_path = tmp_path / "quota_overrides.csv"
    csv_path.write_text(
        (
            "university,department,quota,enabled\n"
            "경북대학교,의예과,2,true\n"
            "경북대학교,의예과,1,true\n"
            "조선대학교,치의예과,1,false\n"
        ),
        encoding="utf-8",
    )

    rows = load_quota_overrides(str(csv_path))
    got = {(row.university, row.department): row.quota for row in rows}

    assert got[("경북대학교", "의예과")] == 2
    assert ("조선대학교", "치의예과") not in got
