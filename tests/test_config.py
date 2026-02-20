from uway_monitor.config import load_config


def _set_required_env(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat")


def test_load_config_uses_source_urls_with_legacy_first(monkeypatch) -> None:
    _set_required_env(monkeypatch)
    monkeypatch.setenv("SOURCE_URL", "https://info.uway.com/power/?isApply=1")
    monkeypatch.setenv(
        "SOURCE_URLS",
        "https://apply.jinhakapply.com/SmartRatio,https://info.uway.com/power/?isApply=1",
    )

    config = load_config()

    assert config.source_urls == (
        "https://info.uway.com/power/?isApply=1",
        "https://apply.jinhakapply.com/SmartRatio",
    )


def test_load_config_allows_source_urls_without_legacy_source(monkeypatch) -> None:
    _set_required_env(monkeypatch)
    monkeypatch.setenv("SOURCE_URL", "")
    monkeypatch.setenv(
        "SOURCE_URLS",
        "https://apply.jinhakapply.com/SmartRatio,https://info.uway.com/power/?isApply=1",
    )

    config = load_config()

    assert config.source_urls == (
        "https://apply.jinhakapply.com/SmartRatio",
        "https://info.uway.com/power/?isApply=1",
    )
