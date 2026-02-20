from datetime import datetime
from zoneinfo import ZoneInfo

from uway_monitor.storage import MonitorStore

KST = ZoneInfo("Asia/Seoul")


def test_replace_deadlines_replaces_old_rows(tmp_path) -> None:
    db_path = tmp_path / "monitor.db"
    store = MonitorStore(str(db_path))
    try:
        store.replace_deadlines(
            {
                "경북대학교": datetime(2026, 2, 21, 18, 0, tzinfo=KST),
                "계명대학교": datetime(2026, 2, 20, 14, 0, tzinfo=KST),
            },
            "2026-02-20T04:00:00+00:00",
        )

        rows = store.list_deadlines()
        assert [row["university"] for row in rows] == ["계명대학교", "경북대학교"]

        store.replace_deadlines(
            {"조선대학교": datetime(2026, 2, 22, 10, 0, tzinfo=KST)},
            "2026-02-20T05:00:00+00:00",
        )
        rows = store.list_deadlines()
        assert len(rows) == 1
        assert rows[0]["university"] == "조선대학교"
        assert rows[0]["close_at_kst"] == "2026-02-22T10:00+09:00"
    finally:
        store.close()
