from __future__ import annotations

from dataclasses import dataclass

import requests


@dataclass
class TelegramNotifier:
    bot_token: str
    chat_id: str
    timeout_seconds: int = 10

    @property
    def endpoint(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}/sendMessage"

    def send_message(self, text: str) -> None:
        response = requests.post(
            self.endpoint,
            data={
                "chat_id": self.chat_id,
                "text": text,
                "disable_web_page_preview": "true",
            },
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()

        payload = response.json()
        if not payload.get("ok"):
            description = payload.get("description", "unknown error")
            raise RuntimeError(f"Telegram API error: {description}")
