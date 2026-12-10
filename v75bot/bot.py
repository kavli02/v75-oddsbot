"""Kommandorad och huvudloop för V75-oddsboten."""
from __future__ import annotations

import argparse
import logging
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from .analysis import Swing, Thresholds, baseline, find_swings, group_lines
from .notify import Notifier
from .report import render
from .sources import MockSource, OddsSource, make_source
from .storage import Storage

log = logging.getLogger("v75bot")

DEFAULT_CFG = {
    "source": "atg",
    "product": "V75",
    "database": "v75odds.db",
    "report_dir": "rapporter",
    "thresholds": {},
    "notify": {},
}


def load_cfg(path: str | None) -> dict:
    cfg = dict(DEFAULT_CFG)
    if path and Path(path).exists():
        with open(path, "rb") as f:
            cfg.update(tomllib.load(f))
    return cfg


def poll_interval(seconds_to_start: float) -> int:
    """Tätare uppdateringar ju närmare spelstopp."""
    if seconds_to_start > 24 * 3600:
        return 3600
    if seconds_to_start > 3 * 3600:
        return 1200
    if seconds_to_start > 3600:
        return 600
    if seconds_to_start > 900:
        return 180
    return 60


def should_alert(store: Storage, game_id: str, s: Swing, th: Thresholds) -> bool:
    if s.kind in ("odds_fast", "fixed_fast"):
        return True                      # varje snabb rörelse är en ny händelse
    last = store.last_alert(game_id, s.leg, s.number, s.kind)
    if last is None:
        return True
    if s.kind == "scratched":
        return False
    step = th.step(s.kind)
    # larma igen bara om rörelsen fortsatt vidare i samma riktning
    return s.change * last > 0 and abs(s.change) >= abs(last) + step / 2


def process(source: OddsSource, store: Storage, notifier: Notifier, th: Thresholds,
            game_id: str, report_dir: str | None = None):
    snap = source.fetch(game_id)
    store.save(snap)
    snaps = store.snapshots(game_id)
    # Första gången finns inget att jämföra ATG-datan med, men Unibets rörelse
    # sedan öppning och skillnaden mot poolen syns direkt.
    swings = find_swings(baseline(snaps, th), snaps[-2] if len(snaps) > 1 else None, snaps[-1], th)
    new = [s for s in swings if should_alert(store, game_id, s, th)]
    if new:
        lines = group_lines(new)
        notifier.send(f"🐎 {game_id}: stora svängningar på {len(lines)} " + ("häst" if len(lines) == 1 else "hästar"), lines)
        for s in new:
            store.mark_alert(game_id, s.leg, s.number, s.kind, s.change)
    else:
        log.info("%s: inga nya svängningar (%d snapshots).", game_id, len(snaps))
    if report_dir:
        write_report(store, game_id, th, report_dir)
    return snap, new


def write_report(store: Storage, game_id: str, th: Thresholds, report_dir: str) -> Path:
    Path(report_dir).mkdir(parents=True, exist_ok=True)
    out = Path(report_dir) / f"{game_id}.html"
    out.write_text(render(store.snapshots(game_id), th), encoding="utf-8")
    return out


def cmd_run(cfg: dict) -> None:
    source, store = make_source(cfg), Storage(cfg["database"])
    notifier, th = Notifier(cfg["notify"]), Thresholds.from_cfg(cfg["thresholds"])
    while True:
        try:
            game_id = source.next_game_id(cfg["product"])
            if not game_id:
                log.info("Ingen kommande %s hittad, försöker igen om en timme.", cfg["product"])
                time.sleep(3600)
                continue
            snap, _ = process(source, store, notifier, th, game_id, cfg["report_dir"])
            left = ((snap.start_time - datetime.now(timezone.utc)).total_seconds()
                    if snap.start_time else 3600 * 48)
            if left <= 0:
                log.info("Spelstopp för %s passerat. Letar efter nästa omgång.", game_id)
                time.sleep(1800)
                continue
            wait = min(poll_interval(left), max(30, int(left)))
            log.info("%s: %.1f h till spelstopp, nästa koll om %d s.", game_id, left / 3600, wait)
            time.sleep(wait)
        except KeyboardInterrupt:
            raise
        except Exception as e:   # nätverksfel m.m. – logga och fortsätt
            log.warning("Fel: %s – försöker igen om 2 min.", e)
            time.sleep(120)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="v75bot", description="Hittar stora oddssvängningar på V75.")
    p.add_argument("-c", "--config", default="config.toml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="Kör kontinuerligt och bevaka varje V75")
    sub.add_parser("poll", help="Hämta en snapshot nu och analysera")
    r = sub.add_parser("report", help="Skriv HTML-rapport")
    r.add_argument("--game", help="Spel-id (standard: senaste)")
    sub.add_parser("games", help="Lista sparade omgångar")
    d = sub.add_parser("demo", help="Kör på simulerad data")
    d.add_argument("--polls", type=int, default=6)
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    cfg = load_cfg(a.config)
    th = Thresholds.from_cfg(cfg["thresholds"])

    if a.cmd == "run":
        cmd_run(cfg)
    elif a.cmd == "poll":
        source, store = make_source(cfg), Storage(cfg["database"])
        game_id = source.next_game_id(cfg["product"])
        if not game_id:
            sys.exit(f"Ingen kommande {cfg['product']} hittad.")
        process(source, store, Notifier(cfg["notify"]), th, game_id, cfg["report_dir"])
    elif a.cmd == "report":
        store = Storage(cfg["database"])
        games = store.games()
        game_id = a.game or (games[0][0] if games else None)
        if not game_id:
            sys.exit("Inga sparade omgångar ännu.")
        print(write_report(store, game_id, th, cfg["report_dir"]))
    elif a.cmd == "games":
        for gid, n, last in Storage(cfg["database"]).games():
            print(f"{gid:30} {n:4} snapshots, senast {last}")
    elif a.cmd == "demo":
        source, store = MockSource(), Storage(":memory:")
        game_id = source.next_game_id()
        for _ in range(a.polls):
            process(source, store, Notifier({}), th, game_id)
        print("\nRapport:", write_report(store, game_id, th, cfg["report_dir"]))


if __name__ == "__main__":
    main()
