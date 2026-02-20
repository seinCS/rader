from uway_monitor.scraper import (
    _normalize_university_name,
    _parse_deadline_kst,
    _parse_iso_kst,
    _parse_jinhak_listing_payload,
)


def test_normalize_university_name() -> None:
    assert _normalize_university_name("경북대학교 가나U") == "경북대학교"
    assert _normalize_university_name("연세대학교(서울) 가나") == "연세대학교(서울)"
    assert _normalize_university_name("계명대학교 U") == "계명대학교"


def test_parse_deadline_kst_without_time() -> None:
    assert _parse_deadline_kst("2026.02.20 ~ 2026.02.21") == "2026-02-21T23:59+09:00"


def test_parse_deadline_kst_with_time() -> None:
    assert (
        _parse_deadline_kst("2026.02.20 09:00 ~ 2026.02.21 18:00")
        == "2026-02-21T18:00+09:00"
    )


def test_parse_deadline_kst_hyphen_format() -> None:
    assert _parse_deadline_kst("2026-02-20 ~ 2026-02-21") == "2026-02-21T23:59+09:00"


def test_parse_iso_kst() -> None:
    assert _parse_iso_kst("2026-02-21T18:00:00") == "2026-02-21T18:00+09:00"


def test_parse_jinhak_listing_payload_extracts_rows() -> None:
    raw_payload = (
        '{"Columns":["UnivName","CategoryName","CategoryDisplayName","ApplyFromTime","ApplyToTime","RatioLink"],'
        '"Rows":[["가천대학교","추가","추가모집","2026-02-20T09:00:00","2026-02-25T14:00:00",'
        '"http://addon.jinhakapply.com/RatioV1/RatioH/Ratio10190631.html"]]}'
    )

    rows = _parse_jinhak_listing_payload(raw_payload, "https://apply.jinhakapply.com/SmartRatio")

    assert len(rows) == 1
    assert rows[0]["university"] == "가천대학교"
    assert rows[0]["category_name"] == "추가"
    assert rows[0]["close_at_kst"] == "2026-02-25T14:00+09:00"
    assert rows[0]["ratio_url"] == "http://addon.jinhakapply.com/RatioV1/RatioH/Ratio10190631.html"
