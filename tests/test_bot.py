from datetime import datetime, timezone

from v75bot.analysis import Thresholds, find_swings, value_table
from v75bot.bot import Notifier, process
from v75bot.models import GameSnapshot, Race, Starter
from v75bot.sources import ATGSource, MockSource
from v75bot.storage import Storage


def snap(odds: dict[int, float], streck: dict[int, float] | None = None, scratched=()):
    streck = streck or {n: 100 / len(odds) for n in odds}
    starters = [Starter(n, f"Häst {n}", scratched=n in scratched,
                        win_odds=None if n in scratched else o,
                        streck=None if n in scratched else streck[n]) for n, o in odds.items()]
    return GameSnapshot("V75_TEST", datetime.now(timezone.utc), None, [Race(1, "Test", None, starters)])


def test_parse_atg_format():
    data = {"id": "V75_2026-12-12_6_5", "races": [{
        "name": "Bronsdivisionen", "startTime": "2026-12-12T16:20:00",
        "starts": [
            {"number": 1, "horse": {"name": "Alfa"}, "driver": {"firstName": "Örjan", "lastName": "K"},
             "pools": {"vinnare": {"odds": 435}, "V75": {"betDistribution": 2340}}},
            {"number": 2, "horse": {"name": "Beta"}, "scratched": True, "pools": {}},
        ]}]}
    s = ATGSource.parse_game(data)
    a, b = s.races[0].starters
    assert (a.win_odds, a.streck, a.driver) == (4.35, 23.4, "Örjan K")
    assert b.scratched and b.win_odds is None
    assert s.start_time.utcoffset().total_seconds() == 3600   # svensk vintertid


def test_backed_horse_flagged_but_passive_drift_ignored():
    first = snap({1: 3.0, 2: 6.0, 3: 8.0, 4: 12.0, 5: 20.0})
    # #5 hårt spelad; övriga driver upp ~15 % som följd
    curr = snap({1: 3.45, 2: 6.9, 3: 9.2, 4: 13.8, 5: 7.0})
    sw = find_swings(first, None, curr, Thresholds())
    assert {(s.number, s.kind) for s in sw} == {(5, "odds_total")}
    assert sw[0].change < 0


def test_streck_and_scratch():
    first = snap({1: 3, 2: 5, 3: 9}, {1: 40, 2: 35, 3: 25})
    curr = snap({1: 3, 2: 5, 3: 9}, {1: 50, 2: 50, 3: 0}, scratched=(3,))
    kinds = {(s.number, s.kind) for s in find_swings(first, None, curr, Thresholds())}
    assert (3, "scratched") in kinds and (1, "streck") in kinds and (2, "streck") in kinds


def test_value_ratio():
    v = value_table(snap({1: 2.0, 2: 4.0, 3: 4.0}, {1: 20, 2: 40, 3: 40}))
    assert v[(1, 1)] < 0.6 and v[(1, 2)] > 1


def test_alerts_not_repeated():
    src, store = MockSource(), Storage(":memory:")
    gid = src.next_game_id()
    sent = []
    for _ in range(6):
        _, new = process(src, store, Notifier({}), Thresholds(), gid)
        sent += [(s.leg, s.number, s.kind) for s in new if s.kind != "odds_fast"]
    assert len(sent) == len(set(sent))
    assert (4, 7, "scratched") in sent and (3, 5, "odds_total") in sent
