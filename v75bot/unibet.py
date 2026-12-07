"""Hämtar Unibets fasta travodds.

Unibets travsida (www.unibet.se/racing) laddar sina odds från ett GraphQL-API.
Boten öppnar sidan i en vanlig (huvudlös) webbläsare, precis som en besökare,
och läser svaren som sidan själv hämtar. Den anropar inte API:et direkt.

Unibets lopp-id byggs från ATG:s data:
    <ÅÅÅÅMMDDHH00 i UTC för planerad start>.H.SWE.<bana>.<loppnummer>
t.ex. 202612051400.H.SWE.aby.7 för Åby lopp 7 som startade 15:46 svensk tid.
Unibets startnummer är detsamma som ATG:s.

Kräver Playwright:  pip install playwright && playwright install chromium
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import unquote

log = logging.getLogger(__name__)

RACING_URL = "https://www.unibet.se/racing"


@dataclass
class FixedPrice:
    current: float | None
    open: float | None
    scratched: bool


def track_slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_name.lower()).strip("_")


def event_key(track: str, race_number: int, scheduled: datetime) -> str:
    utc = scheduled.astimezone(timezone.utc)
    return f"{utc:%Y%m%d%H}00.H.SWE.{track_slug(track)}.{race_number}"


def parse_event(event: dict) -> dict[int, FixedPrice]:
    """Plockar ut aktuella och öppningsodds (fast vinnare) per startnummer."""
    out = {}
    for c in event.get("competitors") or []:
        current = opening = None
        for price in c.get("prices") or []:
            if price.get("betType") != "FixedWin":
                continue
            for f in price.get("flucs") or []:
                if f.get("productType") == "Current":
                    current = f.get("price")
                elif f.get("productType") == "Open":
                    opening = f.get("price")
        scratched = c.get("status") == "Scratched"
        out[int(c["sequence"])] = FixedPrice(None if scratched else current, opening, scratched)
    return out


class UnibetFetcher:
    def __init__(self, browser_path: str | None = None, timeout_s: float = 30):
        self.browser_path = browser_path or None
        self.timeout_ms = int(timeout_s * 1000)

    def fetch_events(self, keys: list[str]) -> dict[str, dict]:
        """Öppnar varje lopp på Unibets travsida och returnerar loppdatan per nyckel."""
        from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright

        found: dict[str, dict] = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=self.browser_path)
            page = browser.new_page(locale="sv-SE")
            try:
                # Ladda travappen en gång först; annars hinner första loppet inte svara.
                try:
                    page.goto(RACING_URL, wait_until="networkidle", timeout=self.timeout_ms * 2)
                except PWTimeout:
                    pass
                for attempt in range(2):            # ett nytt försök för lopp som missades
                    for key in keys:
                        if key not in found:
                            ev = self._load(page, key, PWTimeout)
                            if ev:
                                found[key] = ev
                # Fel nyckel (t.ex. annan timme)? Ta rätt nyckel från loppen vi hittade.
                missing = [k for k in keys if k not in found]
                if missing and found:
                    by_seq = {}
                    for ev in found.values():
                        for e in (ev.get("meeting") or {}).get("events") or []:
                            by_seq[e["sequence"]] = e["eventKey"]
                    for k in missing:
                        real = by_seq.get(int(k.rsplit(".", 1)[1]))
                        if real and real != k:
                            ev = self._load(page, real, PWTimeout)
                            if ev:
                                found[k] = ev
            finally:
                browser.close()
        return found

    def _load(self, page, key: str, pw_timeout) -> dict | None:
        def is_event(resp):
            u = unquote(resp.url)
            return "operationName=EventQuery" in u and f'"{key}"' in u

        try:
            with page.expect_response(is_event, timeout=self.timeout_ms) as info:
                page.goto(f"{RACING_URL}#/event/{key}", timeout=self.timeout_ms)
            data = info.value.json()
        except pw_timeout:
            log.warning("Unibet: fick inget svar för %s", key)
            return None
        except Exception as e:
            log.warning("Unibet: kunde inte läsa %s: %s", key, e)
            return None
        return ((data.get("data") or {}).get("viewer") or {}).get("event")
