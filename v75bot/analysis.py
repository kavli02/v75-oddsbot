"""Hittar stora svängningar i ATG-odds, Unibets fasta odds och V75-streck."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .models import GameSnapshot, Starter


@dataclass
class Thresholds:
    odds_pct: float = 25.0        # ATG-oddsändring i % sedan första snapshot
    fast_odds_pct: float = 15.0   # oddsändring i % sedan förra snapshot (ATG och Unibet)
    fixed_pct: float = 25.0       # Unibet-oddsändring i % sedan Unibet öppnade loppet
    div_ratio: float = 1.5        # larma när Unibet och ATG-poolen värderar en häst så olika
    streck_pp: float = 4.0        # streckändring i procentenheter sedan start
    streck_rel_pct: float = 50.0  # relativ streckändring i %, för hästar med minst min_streck
    min_streck: float = 3.0
    max_odds: float = 40.0        # ignorera oddsrörelser bland rena skrällar
    # Tidigt i veckan är poolerna så små att en enda insats flyttar oddsen kraftigt.
    min_win_pool: float = 20_000       # kr i loppets vinnarpool innan ATG-oddsen räknas
    min_v75_pool: float = 10_000_000   # kr i V75-poolen innan strecken räknas

    @classmethod
    def from_cfg(cls, cfg: dict) -> "Thresholds":
        return cls(**{k: v for k, v in cfg.items() if k in cls.__dataclass_fields__})

    def step(self, kind: str) -> float:
        """Tröskeln i samma enhet som Swing.change, används för upprepade larm."""
        return {"odds_total": self.odds_pct, "fixed_open": self.fixed_pct,
                "streck": self.streck_pp, "divergence": (self.div_ratio - 1) * 100,
                }.get(kind, self.fast_odds_pct)


LABELS = {
    "odds_total": ("ATG-odds", "sedan start"),
    "odds_fast": ("ATG-odds", "senaste uppdateringen"),
    "fixed_open": ("Unibet fast odds", "sedan Unibet öppnade"),
    "fixed_fast": ("Unibet fast odds", "senaste uppdateringen"),
}


@dataclass
class Swing:
    leg: int
    number: int
    horse: str
    kind: str          # odds_total, odds_fast, fixed_open, fixed_fast, divergence, streck, scratched
    old: float | None
    new: float | None
    change: float      # % för odds och divergens, procentenheter för streck
    severity: float    # >= 1 betyder över tröskeln; högre = större
    note: str = ""

    @property
    def direction(self) -> str:
        if self.kind == "scratched":
            return "STRUKEN"
        if self.kind in LABELS:
            return "SPELAD ↓" if self.change < 0 else "UTSPELAD ↑"
        if self.kind == "divergence":
            return "UNIBET TROR MER" if self.change > 0 else "POOLEN TROR MER"
        return "STRECK ↑" if self.change > 0 else "STRECK ↓"

    @property
    def head(self) -> str:
        return f"V75-{self.leg} #{self.number} {self.horse}"

    def describe(self) -> str:
        return f"{self.head}: {self.detail()}"

    def detail(self) -> str:
        if self.kind == "scratched":
            return "STRUKEN"
        if self.kind in LABELS:
            label, span = LABELS[self.kind]
            return (f"{label} {self.old:.2f} → {self.new:.2f} "
                    f"({self.change:+.0f} % {span}; {self.note}) {self.direction}")
        if self.kind == "divergence":
            return (f"Unibet {self.new:.2f} mot ATG-poolen {self.old:.2f} "
                    f"({self.note}) {self.direction}")
        return (f"streck {self.old:.1f} % → {self.new:.1f} % "
                f"({self.new - self.old:+.1f} p.e.) {self.direction}")


def pct(old: float, new: float) -> float:
    return (new - old) / old * 100.0


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _race_drift(pairs: dict[tuple[int, int], tuple[float, float]]) -> dict[int, float]:
    """Medianförändring (kvot nytt/gammalt) per avdelning.

    När en häst blir hårt spelad stiger oddsen på alla andra, och en strykning
    sänker alla odds i loppet. Den rörelsen räknas bort så att bara hästar som
    avviker från sitt lopp larmar."""
    by_leg: dict[int, list[float]] = {}
    for (leg, _), (old, new) in pairs.items():
        by_leg.setdefault(leg, []).append(new / old)
    return {leg: _median(r) for leg, r in by_leg.items()}


def pool_ok(value: float | None, minimum: float) -> bool:
    """Okänd omsättning (äldre data, andra källor) räknas som tillräcklig."""
    return value is None or value >= minimum


def baseline(snaps: list[GameSnapshot], th: Thresholds) -> GameSnapshot:
    """Första snapshot med tillräckligt stor V75-pool; jämförelser 'sedan start' utgår därifrån."""
    for s in snaps:
        if pool_ok(s.pool_turnover, th.min_v75_pool):
            return s
    return snaps[-1]


def _odds_pairs(a: dict, b: dict, old_field: str, new_field: str | None = None,
                min_pool: float = 0):
    new_field = new_field or old_field
    out = {}
    for key, (b_race, bs) in b.items():
        a_race, as_ = a.get(key, (None, None))
        if as_ is None or as_.scratched or bs.scratched:
            continue
        if not (pool_ok(a_race.win_pool, min_pool) and pool_ok(b_race.win_pool, min_pool)):
            continue
        old, new = getattr(as_, old_field), getattr(bs, new_field)
        if old and new:
            out[key] = (old, new)
    return out


def _odds_swings(pairs, names, kind, threshold, max_odds) -> list[Swing]:
    drift = _race_drift(pairs)
    out = []
    for (leg, num), (old, new) in pairs.items():
        if min(old, new) > max_odds:
            continue
        ch = pct(old, new)
        adj = pct(old * drift.get(leg, 1.0), new)
        if abs(adj) >= threshold and abs(ch) >= threshold:
            out.append(Swing(leg, num, names[(leg, num)], kind, old, new, ch,
                             abs(adj) / threshold, f"{adj:+.0f} % mot loppet"))
    return out


def find_swings(first: GameSnapshot, prev: GameSnapshot | None, curr: GameSnapshot,
                th: Thresholds) -> list[Swing]:
    f_map, c_map = first.starter_map(), curr.starter_map()
    p_map = prev.starter_map() if prev else {}
    names = {k: s.horse for k, (_, s) in c_map.items()}
    swings: list[Swing] = []

    # ATG-poolens vinnarodds
    swings += _odds_swings(_odds_pairs(f_map, c_map, "win_odds", min_pool=th.min_win_pool),
                           names, "odds_total", th.odds_pct, th.max_odds)
    if prev:
        swings += _odds_swings(_odds_pairs(p_map, c_map, "win_odds", min_pool=th.min_win_pool),
                               names, "odds_fast", th.fast_odds_pct, th.max_odds)

    # Unibets fasta odds: sedan Unibet öppnade (syns redan i första snapshot) och senaste rörelsen
    swings += _odds_swings(_odds_pairs(c_map, c_map, "fixed_open", "fixed_odds"), names,
                           "fixed_open", th.fixed_pct, th.max_odds)
    if prev:
        swings += _odds_swings(_odds_pairs(p_map, c_map, "fixed_odds"), names,
                               "fixed_fast", th.fast_odds_pct, th.max_odds)

    swings += divergences(curr, th)

    for key, (_, cs) in c_map.items():
        fs = f_map.get(key, (None, None))[1]
        if fs is None:
            continue
        leg, num = key
        if cs.scratched:
            if not fs.scratched:
                swings.append(Swing(leg, num, cs.horse, "scratched", None, None, 0, 99))
            continue
        # V75-streck sedan start
        if (fs.streck is not None and cs.streck is not None
                and pool_ok(first.pool_turnover, th.min_v75_pool)
                and pool_ok(curr.pool_turnover, th.min_v75_pool)):
            pp = cs.streck - fs.streck
            sev = abs(pp) / th.streck_pp
            if max(fs.streck, cs.streck) >= th.min_streck and fs.streck > 0:
                sev = max(sev, abs(pct(fs.streck, cs.streck)) / th.streck_rel_pct)
            if sev >= 1:
                swings.append(Swing(leg, num, cs.horse, "streck", fs.streck, cs.streck, pp, sev))

    swings.sort(key=lambda s: (-s.severity, s.leg, s.number))
    return swings


def _shares(starters: list[Starter], field: str) -> dict[int, float]:
    live = [s for s in starters if not s.scratched and getattr(s, field)]
    total = sum(1 / getattr(s, field) for s in live)
    return {s.number: (1 / getattr(s, field)) / total for s in live} if total else {}


def divergences(snap: GameSnapshot, th: Thresholds) -> list[Swing]:
    """Hästar där Unibets fasta odds och ATG-poolen ger väldigt olika vinnarchans.

    Båda räknas om till andel av loppet, så att spelbolagets marginal och poolens
    avdrag inte påverkar jämförelsen."""
    out = []
    for race in snap.races:
        if not pool_ok(race.win_pool, th.min_win_pool):
            continue
        pool, fixed = _shares(race.starters, "win_odds"), _shares(race.starters, "fixed_odds")
        if len(fixed) < 3:
            continue
        for s in race.starters:
            if s.number not in pool or s.number not in fixed:
                continue
            if min(s.win_odds, s.fixed_odds) > th.max_odds:
                continue
            ratio = fixed[s.number] / pool[s.number]
            sev = abs(math.log(ratio)) / math.log(th.div_ratio)
            if sev >= 1:
                out.append(Swing(race.leg, s.number, s.horse, "divergence", s.win_odds,
                                 s.fixed_odds, (ratio - 1) * 100, sev,
                                 f"chans {100 * fixed[s.number]:.0f} % hos Unibet mot "
                                 f"{100 * pool[s.number]:.0f} % i poolen"))
    return out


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


def group_lines(swings: list[Swing]) -> list[str]:
    """En rad per häst, största händelsen först."""
    by_horse: dict[tuple[int, int], list[Swing]] = {}
    seen = set()
    for s in sorted(swings, key=lambda s: -s.severity):
        # samma rörelse "sedan start" och "senaste uppdateringen" visas bara en gång
        same = (s.leg, s.number, LABELS.get(s.kind, (s.kind,))[0], s.old, s.new)
        if same in seen:
            continue
        seen.add(same)
        by_horse.setdefault((s.leg, s.number), []).append(s)
    return [f"{g[0].head}: " + " | ".join(s.detail() for s in g) for g in by_horse.values()]
