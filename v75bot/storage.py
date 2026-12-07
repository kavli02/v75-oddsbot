"""SQLite-lagring av snapshots och redan skickade larm."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from .models import GameSnapshot, Race, Starter

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY,
    game_id TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    start_time TEXT
);
CREATE TABLE IF NOT EXISTS entries (
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id),
    leg INTEGER, race_name TEXT, number INTEGER, horse TEXT, driver TEXT,
    scratched INTEGER, win_odds REAL, streck REAL, fixed_odds REAL, fixed_open REAL
);
CREATE INDEX IF NOT EXISTS ix_snap_game ON snapshots(game_id, taken_at);
CREATE TABLE IF NOT EXISTS alerts (
    game_id TEXT, leg INTEGER, number INTEGER, kind TEXT, value REAL,
    sent_at TEXT,
    PRIMARY KEY (game_id, leg, number, kind)
);
"""


class Storage:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(entries)")}
        for col in ("fixed_odds", "fixed_open"):       # databaser från före Unibet-stödet
            if col not in cols:
                self.db.execute(f"ALTER TABLE entries ADD COLUMN {col} REAL")

    def save(self, snap: GameSnapshot) -> None:
        cur = self.db.execute(
            "INSERT INTO snapshots (game_id, taken_at, start_time) VALUES (?,?,?)",
            (snap.game_id, snap.taken_at.isoformat(),
             snap.start_time.isoformat() if snap.start_time else None))
        sid = cur.lastrowid
        self.db.executemany(
            "INSERT INTO entries (snapshot_id, leg, race_name, number, horse, driver, scratched,"
            " win_odds, streck, fixed_odds, fixed_open) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(sid, r.leg, r.name, s.number, s.horse, s.driver, int(s.scratched), s.win_odds,
              s.streck, s.fixed_odds, s.fixed_open)
             for r in snap.races for s in r.starters])
        self.db.commit()

    def snapshots(self, game_id: str) -> list[GameSnapshot]:
        rows = self.db.execute(
            "SELECT id, taken_at, start_time FROM snapshots WHERE game_id=? ORDER BY taken_at",
            (game_id,)).fetchall()
        out = []
        for sid, taken, start in rows:
            races: dict[int, Race] = {}
            for leg, rname, num, horse, drv, scr, odds, streck, fx, fo in self.db.execute(
                    "SELECT leg, race_name, number, horse, driver, scratched, win_odds, streck, "
                    "fixed_odds, fixed_open "
                    "FROM entries WHERE snapshot_id=? ORDER BY leg, number", (sid,)):
                race = races.setdefault(leg, Race(leg=leg, name=rname))
                race.starters.append(Starter(num, horse, drv, bool(scr), odds, streck, fx, fo))
            out.append(GameSnapshot(game_id, datetime.fromisoformat(taken),
                                    datetime.fromisoformat(start) if start else None,
                                    list(races.values())))
        return out

    def games(self) -> list[tuple[str, int, str]]:
        return self.db.execute(
            "SELECT game_id, COUNT(*), MAX(taken_at) FROM snapshots GROUP BY game_id "
            "ORDER BY MAX(taken_at) DESC").fetchall()

    def last_alert(self, game_id: str, leg: int, number: int, kind: str) -> float | None:
        row = self.db.execute(
            "SELECT value FROM alerts WHERE game_id=? AND leg=? AND number=? AND kind=?",
            (game_id, leg, number, kind)).fetchone()
        return row[0] if row else None

    def mark_alert(self, game_id: str, leg: int, number: int, kind: str, value: float) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,datetime('now'))",
            (game_id, leg, number, kind, value))
        self.db.commit()
