from datetime import datetime
from zoneinfo import ZoneInfo

from uway_monitor.deadlines import load_deadline_overrides

KST = ZoneInfo("Asia/Seoul")


def test_load_deadline_overrides_earliest_and_split_campus(tmp_path) -> None:
    csv_path = tmp_path / "deadlines.csv"
    csv_path.write_text(
        (
            "university,close_at_kst,enabled\n"
            "경북대학교,2026-02-20 17:00,true\n"
            "경북대학교,2026-02-20 16:30,true\n"
            "연세대학교(서울),2026-02-20 18:00,true\n"
            "연세대학교(미래),2026-02-20 17:00,true\n"
            "조선대학교,2026-02-20 18:00,false\n"
        ),
        encoding="utf-8",
    )

    got = load_deadline_overrides(str(csv_path))

    assert got["경북대학교"] == datetime(2026, 2, 20, 16, 30, tzinfo=KST)
    assert got["연세대학교(서울)"] == datetime(2026, 2, 20, 18, 0, tzinfo=KST)
    assert got["연세대학교(미래)"] == datetime(2026, 2, 20, 17, 0, tzinfo=KST)
    assert "조선대학교" not in got
