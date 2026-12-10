from datetime import datetime, timezone

from v75bot.analysis import Thresholds, baseline, divergences, find_swings, value_table
from v75bot.bot import Notifier, process
from v75bot.models import GameSnapshot, Race, Starter
from v75bot.sources import ATGSource, MockSource
from v75bot.storage import Storage


def snap(odds: dict[int, float], streck: dict[int, float] | None = None, scratched=()):
    streck = streck or {n: 100 / len(odds) for n in odds}
    starters = [Starter(n, f"Häst {n}", scratched=n in scratched,
                        win_odds=None if n in scratched else o,
                        streck=None if n in scratched else streck[n]) for n, o in odds.items()]
    return GameSnapshot("V75_TEST", datetime.now(timezone.utc), None, [Race(1, "Test", starters=starters)])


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


# --- Unibet ---------------------------------------------------------------
import json
from pathlib import Path

from v75bot.sources import add_unibet_prices
from v75bot.unibet import event_key, parse_event, track_slug

FIX = Path(__file__).parent / "fixtures"


def unibet_event():
    return json.loads((FIX / "unibet_event_aby7.json").read_text())["data"]["viewer"]["event"]


def atg_game():
    return ATGSource.parse_game(json.loads((FIX / "atg_V75_2026-12-05_6_5.json").read_text()))


def test_track_slug_and_event_key():
    assert track_slug("Åby") == "aby" and track_slug("Bergsåker") == "bergsaker"
    assert track_slug("Romme") == "romme"
    race = atg_game().races[2]                       # V75-3 = Åby lopp 7, 15:46 svensk tid
    assert event_key(race.track, race.number, race.scheduled) == "202612051400.H.SWE.aby.7"


def test_parse_real_unibet_event():
    p = parse_event(unibet_event())
    assert (p[2].open, p[2].current) == (4, 3.125)
    assert (p[8].open, p[8].current) == (9.5, 26)
    assert p[12].scratched and p[12].current is None


class FakeFetcher:
    def __init__(self, events):
        self.events = events
        self.asked = []

    def fetch_events(self, keys):
        self.asked = keys
        return {k: v for k, v in self.events.items() if k in keys}


def test_merge_unibet_into_atg_and_flag_real_drift():
    snap = atg_game()
    fetcher = FakeFetcher({"202612051400.H.SWE.aby.7": unibet_event()})
    add_unibet_prices(snap, fetcher)
    assert len(fetcher.asked) == 7
    leg3 = {s.number: s for s in snap.races[2].starters}
    assert leg3[8].fixed_odds == 26 and leg3[8].win_odds == 35.92
    assert snap.races[0].starters[0].fixed_odds is None      # inget Unibet-svar för V75-1
    flagged = {(s.leg, s.number, s.kind) for s in find_swings(snap, None, snap, Thresholds())}
    assert (3, 8, "fixed_open") in flagged and (3, 11, "fixed_open") in flagged
    assert (3, 2, "fixed_open") not in flagged               # 4 → 3.125 är under tröskeln


def test_unibet_failure_keeps_atg_data():
    class Broken:
        def fetch_events(self, keys):
            raise RuntimeError("Site outage requested")
    snap = atg_game()
    add_unibet_prices(snap, Broken())
    assert snap.races[0].starters[1].win_odds == 3.18


def test_divergence_between_unibet_and_pool():
    s = snap({1: 2.5, 2: 4.0, 3: 6.0, 4: 10.0})
    for st, fx in zip(s.races[0].starters, (2.6, 4.2, 2.5, 11.0)):
        st.fixed_odds = fx
    d = divergences(s, Thresholds())
    assert [(x.number, x.direction) for x in d] == [(3, "UNIBET TROR MER")]


def test_storage_roundtrip_with_fixed_odds():
    store = Storage(":memory:")
    s = atg_game()
    add_unibet_prices(s, FakeFetcher({"202612051400.H.SWE.aby.7": unibet_event()}))
    store.save(s)
    back = {x.number: x for x in store.snapshots(s.game_id)[0].races[2].starters}
    assert (back[8].fixed_open, back[8].fixed_odds) == (9.5, 26)


# --- Små pooler tidigt i veckan ---------------------------------------------

def test_small_pools_give_no_atg_alerts():
    th = Thresholds()
    first = snap({1: 1.00, 2: 6.0, 3: 8.0, 4: 12.0}, {1: 60, 2: 20, 3: 10, 4: 10})
    curr = snap({1: 21.96, 2: 3.0, 3: 8.0, 4: 12.0}, {1: 20, 2: 50, 3: 15, 4: 15})
    for s in (first, curr):
        s.pool_turnover = 1_400_000          # 1,4 Mkr i V75-poolen
        s.races[0].win_pool = 3_052          # 3 052 kr i vinnarpoolen
    assert find_swings(first, first, curr, th) == []
    # samma rörelser med riktiga pooler larmar
    for s in (first, curr):
        s.pool_turnover, s.races[0].win_pool = 60_000_000, 400_000
    kinds = {s.kind for s in find_swings(first, first, curr, th)}
    assert {"odds_total", "streck"} <= kinds


def test_baseline_skips_small_pool_snapshots():
    a, b, c = (snap({1: 2.0, 2: 3.0}) for _ in range(3))
    a.pool_turnover, b.pool_turnover, c.pool_turnover = 500_000, 12_000_000, 30_000_000
    assert baseline([a, b, c], Thresholds()) is b
    assert baseline([a], Thresholds()) is a


def test_placeholder_odds_99_99_ignored():
    data = {"id": "V75_X", "pools": {"V75": {"turnover": 140682600}}, "races": [{
        "pools": {"vinnare": {"turnover": 305200}},
        "starts": [{"number": 1, "pools": {"vinnare": {"odds": 9999}}}]}]}
    s = ATGSource.parse_game(data)
    assert s.races[0].starters[0].win_odds is None
    assert s.pool_turnover == 1_406_826 and s.races[0].win_pool == 3_052
