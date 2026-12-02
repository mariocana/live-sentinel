"""Gli avvisi su Telegram, direttamente dal VPS. Senza token (TELEGRAM_TOKEN, TELEGRAM_CHAT) stampa e basta."""
from __future__ import annotations

import json
import os
import urllib.request

ICONA = {"info": "ℹ️", "attenzione": "⚠️", "pericolo": "🟠", "sfondato": "🔴"}


class Telegram:
    def __init__(self, token: str | None = None, chat: str | None = None, timeout: float = 10.0):
        self.token = token if token is not None else os.environ.get("TELEGRAM_TOKEN")
        self.chat = chat if chat is not None else os.environ.get("TELEGRAM_CHAT")
        self.timeout = timeout

    @property
    def attivo(self) -> bool:
        return bool(self.token and self.chat)

    def testo(self, e: dict) -> str:
        return f"{ICONA.get(e['livello'], '')} {e['testo']}"

    def manda(self, e: dict) -> str | None:
        """None se mandato (o se Telegram non è configurato: stampa); altrimenti l'errore."""
        t = self.testo(e)
        if not self.attivo:
            print("AVVISO", t, flush=True)
            return None
        corpo = json.dumps({"chat_id": self.chat, "text": t}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{self.token}/sendMessage", data=corpo,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return None if r.status == 200 else f"HTTP {r.status}"
        except Exception as ex:                       # la rete del VPS non deve fermare la sentinella
            return f"{type(ex).__name__}: {ex}"
