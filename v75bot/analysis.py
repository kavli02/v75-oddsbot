"""Hittar stora svängningar i vinnarodds och V75-streck."""
from __future__ import annotations

from dataclasses import dataclass

from .models import GameSnapshot


@dataclass
class Thresholds:
    odds_pct: float = 25.0        # oddsändring i % sedan första snapshot
    fast_odds_pct: float = 15.0   # oddsändring i % sedan förra snapshot
    streck_pp: float = 4.0        # streckändring i procentenheter sedan start
    streck_rel_pct: float = 50.0  # relativ streckändring i %, för hästar med minst min_streck
    min_streck: float = 3.0
    max_odds: float = 40.0        # ignorera oddsrörelser bland rena skrällar

    @classmethod
    def from_cfg(cls, cfg: dict) -> "Thresholds":
        return cls(**{k: v for k, v in cfg.items() if k in cls.__dataclass_fields__})


@dataclass
class Swing:
    leg: int
    number: int
    horse: str
    kind: str          # odds_total, odds_fast, streck, scratched
    old: float | None
    new: float | None
    change: float      # % för odds, procentenheter eller % för streck
    severity: float    # >= 1 betyder över tröskeln; högre = större
    note: str = ""

    @property
    def direction(self) -> str:
        if self.kind == "scratched":
            return "STRUKEN"
        if self.kind.startswith("odds"):
            return "SPELAD ↓" if self.change < 0 else "UTSPELAD ↑"
        return "STRECK ↑" if self.change > 0 else "STRECK ↓"

    def describe(self) -> str:
        head = f"V75-{self.leg} #{self.number} {self.horse}"
        if self.kind == "scratched":
            return f"{head}: STRUKEN"
        if self.kind.startswith("odds"):
            span = "sedan start" if self.kind == "odds_total" else "senaste uppdateringen"
            return (f"{head}: vinnarodds {self.old:.2f} → {self.new:.2f} "
                    f"({self.change:+.0f} % {span}; {self.note}) {self.direction}")
        return (f"{head}: streck {self.old:.1f} % → {self.new:.1f} % "
                f"({self.new - self.old:+.1f} p.e.) {self.direction}")


def pct(old: float, new: float) -> float:
    return (new - old) / old * 100.0


def _race_drift(a: GameSnapshot, b: GameSnapshot) -> dict[int, float]:
    """Medianförändring (kvot) i vinnarodds per avdelning mellan två snapshots.

    När en häst blir hårt spelad stiger oddsen på alla andra, och en strykning
    sänker alla odds i loppet. Den rörelsen räknas bort så att bara hästar som
    avviker från sitt lopp larmar."""
    am, out = a.starter_map(), {}
    for race in b.races:
        ratios = sorted(
            s.win_odds / am[(race.leg, s.number)][1].win_odds
            for s in race.starters
            if not s.scratched and s.win_odds and (race.leg, s.number) in am
            and am[(race.leg, s.number)][1].win_odds and not am[(race.leg, s.number)][1].scratched)
        if ratios:
            n = len(ratios)
            out[race.leg] = ratios[n // 2] if n % 2 else (ratios[n // 2 - 1] + ratios[n // 2]) / 2
    return out


def find_swings(first: GameSnapshot, prev: GameSnapshot | None, curr: GameSnapshot,
                th: Thresholds) -> list[Swing]:
    swings: list[Swing] = []
    f_map, c_map = first.starter_map(), curr.starter_map()
    p_map = prev.starter_map() if prev else {}
    drift_total = _race_drift(first, curr)
    drift_fast = _race_drift(prev, curr) if prev else {}

    for key, (_, cs) in c_map.items():
        leg, num = key
        fs = f_map.get(key, (None, None))[1]
        ps = p_map.get(key, (None, None))[1]
        if fs is None:
            continue

        if cs.scratched:
            if not fs.scratched:
                swings.append(Swing(leg, num, cs.horse, "scratched", None, None, 0, 99))
            continue

        # Vinnarodds sedan start
        if fs.win_odds and cs.win_odds and min(fs.win_odds, cs.win_odds) <= th.max_odds:
            ch = pct(fs.win_odds, cs.win_odds)
            adj = pct(fs.win_odds * drift_total.get(leg, 1.0), cs.win_odds)
            if abs(adj) >= th.odds_pct and abs(ch) >= th.odds_pct:
                swings.append(Swing(leg, num, cs.horse, "odds_total", fs.win_odds, cs.win_odds,
                                    ch, abs(adj) / th.odds_pct, f"{adj:+.0f} % mot loppet"))

        # Snabb rörelse sedan förra snapshot
        if (ps and not ps.scratched and ps.win_odds and cs.win_odds
                and min(ps.win_odds, cs.win_odds) <= th.max_odds):
            ch = pct(ps.win_odds, cs.win_odds)
            adj = pct(ps.win_odds * drift_fast.get(leg, 1.0), cs.win_odds)
            if abs(adj) >= th.fast_odds_pct and abs(ch) >= th.fast_odds_pct:
                swings.append(Swing(leg, num, cs.horse, "odds_fast", ps.win_odds, cs.win_odds,
                                    ch, abs(adj) / th.fast_odds_pct, f"{adj:+.0f} % mot loppet"))

        # V75-streck sedan start
        if fs.streck is not None and cs.streck is not None:
            pp = cs.streck - fs.streck
            sev = abs(pp) / th.streck_pp
            if max(fs.streck, cs.streck) >= th.min_streck and fs.streck > 0:
                sev = max(sev, abs(pct(fs.streck, cs.streck)) / th.streck_rel_pct)
            if sev >= 1:
                swings.append(Swing(leg, num, cs.horse, "streck", fs.streck, cs.streck, pp, sev))

    swings.sort(key=lambda s: (-s.severity, s.leg, s.number))
    return swings


def value_table(snap: GameSnapshot) -> dict[tuple[int, int], float]:
    """Kvot mellan V75-streck och vinnarchans enligt vinnaroddsen.

    > 1 = överstreckad (fler streckar än vinnaroddsen motiverar)
    < 1 = understreckad (möjligt spelvärde på V75)
    """
    out = {}
    for race in snap.races:
        live = [s for s in race.starters if not s.scratched and s.win_odds and s.streck is not None]
        total = sum(1 / s.win_odds for s in live)
        for s in live:
            p = (1 / s.win_odds) / total * 100
            if p > 0:
                out[(race.leg, s.number)] = s.streck / p
    return out
