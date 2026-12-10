"""Datakällor för V75-odds och streck.

V75 är ett poolspel: oddsen och strecken bestäms av hur alla spelare satsar i
den gemensamma poolen. Unibets V75 spelas i samma pool som ATG:s, så siffrorna
som Unibet visar är desamma som ATG:s öppna racinginfo-API levererar. Därför är
`atg` standardkällan. Vill du läsa från en annan sida (t.ex. en egen
Unibet-skrapa) kan du använda `json`-källan, som läser ett enkelt JSON-format
från fil eller URL.
"""
from __future__ import annotations

import json
import logging
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from .models import GameSnapshot, Race, Starter

USER_AGENT = "v75-oddsbot/1.0"
log = logging.getLogger(__name__)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        # ATG anger svensk lokal tid utan zon
        from zoneinfo import ZoneInfo
        dt = dt.replace(tzinfo=ZoneInfo("Europe/Stockholm"))
    return dt


def _kr(ore) -> float | None:
    """ATG anger omsättning i ören."""
    return ore / 100 if ore is not None else None


class OddsSource:
    def next_game_id(self, product: str = "V75") -> str | None:
        raise NotImplementedError

    def fetch(self, game_id: str) -> GameSnapshot:
        raise NotImplementedError


class ATGSource(OddsSource):
    """ATG:s öppna racinginfo-API (samma pool som Unibets V75)."""

    BASE = "https://www.atg.se/services/racinginfo/v1/api"

    def __init__(self, timeout: float = 15.0):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.timeout = timeout

    def _get(self, path: str) -> dict:
        r = self.session.get(f"{self.BASE}{path}", timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def next_game_id(self, product: str = "V75") -> str | None:
        data = self._get(f"/products/{product}")
        upcoming = data.get("upcoming") or []
        if not upcoming:
            return None
        upcoming.sort(key=lambda g: g.get("startTime", ""))
        return upcoming[0]["id"]

    def fetch(self, game_id: str) -> GameSnapshot:
        data = self._get(f"/games/{game_id}")
        return self.parse_game(data, product=game_id.split("_")[0])

    @staticmethod
    def parse_game(data: dict, product: str = "V75") -> GameSnapshot:
        races = []
        for leg, r in enumerate(data.get("races", []), start=1):
            starters = []
            for s in r.get("starts", []):
                pools = s.get("pools", {})
                odds_raw = (pools.get("vinnare") or {}).get("odds")
                dist_raw = (pools.get(product) or {}).get("betDistribution")
                drv = s.get("driver") or {}
                starters.append(Starter(
                    number=s["number"],
                    horse=(s.get("horse") or {}).get("name", f"Häst {s['number']}"),
                    driver=f"{drv.get('firstName', '')} {drv.get('lastName', '')}".strip(),
                    scratched=bool(s.get("scratched")),
                    # ATG anger odds och streck i hundradelar (435 = 4.35, 2340 = 23.40 %)
                    # 99.99 betyder att ingen satsat på hästen än
                    win_odds=odds_raw / 100 if odds_raw and odds_raw < 9999 else None,
                    streck=dist_raw / 100 if dist_raw is not None else None,
                ))
            races.append(Race(leg=leg, name=r.get("name", ""),
                              start_time=_parse_time(r.get("startTime")),
                              track=(r.get("track") or {}).get("name", ""),
                              number=r.get("number", 0),
                              scheduled=_parse_time(r.get("scheduledStartTime") or r.get("startTime")),
                              win_pool=_kr(((r.get("pools") or {}).get("vinnare") or {}).get("turnover")),
                              starters=starters))
        start = races[0].start_time if races else None
        return GameSnapshot(game_id=data["id"], taken_at=datetime.now(timezone.utc),
                            start_time=start, races=races,
                            pool_turnover=_kr(((data.get("pools") or {}).get(product) or {}).get("turnover")))


class ATGUnibetSource(ATGSource):
    """ATG:s V75-data (streck, poolodds) kompletterad med Unibets fasta odds."""

    def __init__(self, browser_path: str | None = None):
        super().__init__()
        from .unibet import UnibetFetcher
        self.unibet = UnibetFetcher(browser_path)

    def fetch(self, game_id: str) -> GameSnapshot:
        snap = super().fetch(game_id)
        add_unibet_prices(snap, self.unibet)
        return snap


def add_unibet_prices(snap: GameSnapshot, fetcher) -> None:
    from .unibet import event_key, parse_event
    keys = {r.leg: event_key(r.track, r.number, r.scheduled)
            for r in snap.races if r.track and r.number and r.scheduled}
    if not keys:
        return
    try:
        events = fetcher.fetch_events(list(keys.values()))
    except Exception as e:      # Unibet nere – fortsätt med bara ATG-data
        log.warning("Kunde inte hämta Unibet-odds: %s", e)
        return
    for race in snap.races:
        ev = events.get(keys.get(race.leg, ""))
        if not ev:
            continue
        prices = parse_event(ev)
        for s in race.starters:
            fp = prices.get(s.number)
            if fp:
                s.fixed_odds, s.fixed_open = fp.current, fp.open
    log.info("Unibet-odds hämtade för %d av %d avdelningar.", len(events), len(keys))


class JSONSource(OddsSource):
    """Läser ett enkelt JSON-format från fil eller URL.

    {"game_id": "...", "start_time": "2026-12-12T16:20:00+01:00",
     "races": [{"leg": 1, "name": "...", "starters": [
        {"number": 1, "horse": "...", "driver": "...", "scratched": false,
         "win_odds": 4.35, "streck": 23.4}]}]}
    """

    def __init__(self, location: str):
        self.location = location

    def _load(self) -> dict:
        if self.location.startswith(("http://", "https://")):
            r = requests.get(self.location, timeout=15, headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            return r.json()
        return json.loads(Path(self.location).read_text(encoding="utf-8"))

    def next_game_id(self, product: str = "V75") -> str | None:
        return self._load().get("game_id")

    def fetch(self, game_id: str) -> GameSnapshot:
        d = self._load()
        races = [Race(leg=r["leg"], name=r.get("name", ""),
                      start_time=_parse_time(r.get("start_time")),
                      starters=[Starter(**s) for s in r["starters"]])
                 for r in d["races"]]
        return GameSnapshot(game_id=d["game_id"], taken_at=datetime.now(timezone.utc),
                            start_time=_parse_time(d.get("start_time")), races=races)


class MockSource(OddsSource):
    """Simulerad omgång för demo och test. Varje fetch flyttar marknaden lite,
    och några hästar får kraftiga svängningar."""

    NAMES = ["Stoneface", "Silver Storm", "Midnight Mojo", "Brisk Boy", "Kalle Kanin",
             "Golden Gale", "Fjällfrost", "Turbo Tilda", "Dante Diablo", "Myrstack",
             "Viking Vind", "Nova Noir"]

    def __init__(self, seed: int = 7):
        self.rng = random.Random(seed)
        self.tick = 0
        self.start = datetime.now(timezone.utc) + timedelta(hours=3)
        # "styrka" per häst; marknaden följer styrkan med brus
        self.strength = {(leg, n): self.rng.lognormvariate(0, 0.8)
                         for leg in range(1, 8) for n in range(1, 13)}
        # förbestämda "smällar": (tick, avd, nr, faktor)
        self.shocks = [(2, 3, 5, 4.0), (3, 6, 9, 0.25), (4, 1, 2, 3.0)]
        self.scratch = (3, 4, 7)
        # V75-spelarna värderar inte exakt som vinnarspelarna
        self.bias = {k: self.rng.lognormvariate(0, 0.35) for k in self.strength}
        # Unibets tradare: egen syn på hästarna, och en häst de kapar hårt innan poolen följer
        self.book = {k: self.rng.lognormvariate(0, 0.1) for k in self.strength}
        self.book_shock = (2, 2, 4, 3.0)
        self.fixed_open: dict = {}

    def next_game_id(self, product: str = "V75") -> str | None:
        return f"V75_{self.start:%Y-%m-%d}_MOCK"

    def fetch(self, game_id: str) -> GameSnapshot:
        self.tick += 1
        for t, leg, n, f in self.shocks:
            if t == self.tick:
                self.strength[(leg, n)] *= f
        races = []
        for leg in range(1, 8):
            starters = []
            weights = {}
            for n in range(1, 13):
                scratched = self.tick >= self.scratch[0] and (leg, n) == self.scratch[1:]
                if not scratched:
                    self.strength[(leg, n)] *= self.rng.lognormvariate(0, 0.04)
                    weights[n] = self.strength[(leg, n)]
                starters.append(Starter(number=n, horse=self.NAMES[n - 1] + (f" {leg}" if leg > 1 else ""),
                                        driver="Kusk " + "ABCDEFGHIJKL"[n - 1], scratched=scratched))
            total = sum(weights.values())
            btotal = sum(w * self.bias[(leg, n)] for n, w in weights.items())
            for s in starters:
                if s.scratched:
                    continue
                p = weights[s.number] / total
                s.streck = round(100 * weights[s.number] * self.bias[(leg, s.number)] / btotal, 2)
                s.win_odds = round(max(1.05, 0.85 / p), 2)   # ~15 % poolavdrag
                t, bl, bn, bf = self.book_shock
                b = self.book[(leg, s.number)] * (bf if self.tick >= t and (leg, s.number) == (bl, bn) else 1)
                fixed = round(max(1.05, 0.88 / (p * b)), 2)    # ~12 % marginal
                s.fixed_open = self.fixed_open.setdefault((leg, s.number), fixed)
                s.fixed_odds = fixed
            races.append(Race(leg=leg, name=f"Avdelning {leg}",
                              start_time=self.start + timedelta(minutes=30 * (leg - 1)),
                              starters=starters))
        return GameSnapshot(game_id=game_id,
                            taken_at=datetime.now(timezone.utc) + timedelta(minutes=15 * self.tick),
                            start_time=self.start, races=races)


def make_source(cfg: dict) -> OddsSource:
    kind = cfg.get("source", "atg")
    if kind == "atg":
        return ATGSource()
    if kind == "atg+unibet":
        return ATGUnibetSource(cfg.get("browser_path"))
    if kind == "json":
        return JSONSource(cfg["json_location"])
    if kind == "mock":
        return MockSource()
    raise ValueError(f"Okänd källa: {kind}")
