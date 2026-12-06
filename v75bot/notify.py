"""Skickar larm till konsol, Discord och/eller Telegram."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, cfg: dict):
        self.discord = cfg.get("discord_webhook") or ""
        self.tg_token = cfg.get("telegram_token") or ""
        self.tg_chat = cfg.get("telegram_chat_id") or ""

    def send(self, title: str, lines: list[str]) -> None:
        text = title + "\n" + "\n".join(f"• {l}" for l in lines)
        print("\n" + text, flush=True)
        if self.discord:
            self._post(self.discord, json={"content": text[:1990]})
        if self.tg_token and self.tg_chat:
            self._post(f"https://api.telegram.org/bot{self.tg_token}/sendMessage",
                       json={"chat_id": self.tg_chat, "text": text[:4000]})

    @staticmethod
    def _post(url: str, **kw) -> None:
        try:
            requests.post(url, timeout=10, **kw).raise_for_status()
        except requests.RequestException as e:
            log.warning("Kunde inte skicka larm: %s", e)
