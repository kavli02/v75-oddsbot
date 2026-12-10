"""Gemensamma datatyper för alla datakällor."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Starter:
    number: int
    horse: str
    driver: str = ""
    scratched: bool = False
    win_odds: float | None = None   # vinnarodds, t.ex. 4.35
    streck: float | None = None     # V75-streck i procent, t.ex. 23.4
    fixed_odds: float | None = None # Unibets fasta vinnarodds just nu
    fixed_open: float | None = None # Unibets öppningsodds


@dataclass
class Race:
    leg: int                 # avdelning 1-7
    name: str = ""
    start_time: datetime | None = None
    track: str = ""                  # bana, t.ex. "Åby"
    number: int = 0                  # loppnummer på banan
    scheduled: datetime | None = None
    win_pool: float | None = None    # omsättning i vinnarpoolen, kr
    starters: list[Starter] = field(default_factory=list)


@dataclass
class GameSnapshot:
    game_id: str
    taken_at: datetime
    start_time: datetime | None = None   # första avdelningens start (spelstopp)
    races: list[Race] = field(default_factory=list)
    pool_turnover: float | None = None   # omsättning i V75-poolen, kr

    def starter_map(self) -> dict[tuple[int, int], tuple[Race, Starter]]:
        return {(r.leg, s.number): (r, s) for r in self.races for s in r.starters}
