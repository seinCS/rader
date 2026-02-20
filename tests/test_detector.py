from uway_monitor.detector import detect_quota_events
from uway_monitor.models import ProgramRecord


def test_detect_quota_events_created_and_increased_only() -> None:
    prev = {
        "서울대학교::의예과": None,
        "한양대학교::의학과": 2,
        "고려대학교::의예과": 3,
    }

    programs = [
        ProgramRecord(source="유웨이", university="서울대학교", department="의예과", quota=5),
        ProgramRecord(source="유웨이", university="한양대학교", department="의학과", quota=2),
        ProgramRecord(source="유웨이", university="고려대학교", department="의예과", quota=4),
        ProgramRecord(source="유웨이", university="부산대학교", department="의예과", quota=None),
    ]

    events = detect_quota_events(prev_quotas=prev, programs=programs)
    messages = [event.message for event in events]

    assert len(events) == 2
    assert any("서울대학교 의예과 모집인원 생성" in message for message in messages)
    assert any("고려대학교 의예과 모집인원 증가" in message for message in messages)
