"""HTML-rapport över en omgång: oddsutveckling, streck och svängningar."""
from __future__ import annotations

import html

from .analysis import Thresholds, baseline, find_swings, pct, value_table
from .models import GameSnapshot

CSS = """
body{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#1d2433;background:#f7f8fa}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:28px 0 8px}
.meta{color:#5b6475;margin-bottom:16px}
table{border-collapse:collapse;width:100%;background:#fff;border-radius:8px;overflow:hidden;
      box-shadow:0 1px 2px #0001}
th,td{padding:6px 10px;text-align:right;border-bottom:1px solid #eef0f3;white-space:nowrap}
th{background:#eef1f6;font-weight:600;color:#3b4456}
td.l,th.l{text-align:left}
tr.scr td{color:#9aa1ad;text-decoration:line-through}
.dn{color:#0a7d39;font-weight:600} .up{color:#b42318;font-weight:600}
.hot{background:#fff6db} .tag{display:inline-block;padding:1px 6px;border-radius:4px;
     font-size:12px;background:#1d2433;color:#fff;margin-left:6px}
.top{background:#fff;padding:12px 16px;border-radius:8px;box-shadow:0 1px 2px #0001}
.top li{margin:3px 0}
"""


def _spark(values: list[float | None]) -> str:
    vals = [v for v in values if v]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    w, h = 80, 20
    pts = " ".join(f"{i * w / (len(vals) - 1):.1f},{h - (v - lo) / rng * h:.1f}"
                   for i, v in enumerate(vals))
    color = "#0a7d39" if vals[-1] < vals[0] else "#b42318"
    return (f'<svg width="{w}" height="{h}" viewBox="0 -1 {w} {h + 2}">'
            f'<polyline fill="none" stroke="{color}" stroke-width="1.5" points="{pts}"/></svg>')


def render(snaps: list[GameSnapshot], th: Thresholds) -> str:
    first, last = baseline(snaps, th), snaps[-1]
    prev = snaps[-2] if len(snaps) > 1 else None
    swings = find_swings(first, prev, last, th)
    hot = {(s.leg, s.number) for s in swings}
    ratio = value_table(last)
    has_fixed = any(s.fixed_odds or s.fixed_open for r in last.races for s in r.starters)
    e = html.escape

    out = [f"<!DOCTYPE html><html lang='sv'><head><meta charset='utf-8'>"
           f"<title>Oddssvängningar {e(last.game_id)}</title><style>{CSS}</style></head><body>",
           f"<h1>Oddssvängningar – {e(last.game_id)}</h1>",
           f"<div class='meta'>{len(snaps)} uppdateringar, "
           f"{first.taken_at:%Y-%m-%d %H:%M} – {last.taken_at:%Y-%m-%d %H:%M} (UTC)</div>"]

    out.append("<h2>Största svängningarna</h2><div class='top'><ol>")
    for s in swings[:15]:
        out.append(f"<li>{e(s.describe())}</li>")
    if not swings:
        out.append("<li>Inga svängningar över tröskelvärdena.</li>")
    out.append("</ol></div>")

    for race in last.races:
        out.append(f"<h2>V75-{race.leg} {e(race.name)}</h2><table><tr>"
                   "<th>#</th><th class='l'>Häst</th><th class='l'>Kusk</th>"
                   "<th>Odds start</th><th>Odds nu</th><th>Δ odds</th><th>Trend</th>"
                   + ("<th>Unibet öppn.</th><th>Unibet nu</th><th>Δ Unibet</th>" if has_fixed else "") +
                   "<th>Streck start</th><th>Streck nu</th><th>Δ p.e.</th>"
                   "<th title='V75-streck delat med vinnarchans enligt vinnaroddsen'>Streck/chans</th></tr>")
        for s in race.starters:
            key = (race.leg, s.number)
            f = first.starter_map().get(key, (None, s))[1]
            hist = [sn.starter_map().get(key, (None, None))[1] for sn in snaps]
            odds_hist = [h.win_odds if h and not h.scratched else None for h in hist]
            cls = "scr" if s.scratched else ("hot" if key in hot else "")
            d_odds = d_str = ""
            if not s.scratched and f.win_odds and s.win_odds:
                ch = pct(f.win_odds, s.win_odds)
                d_odds = f"<span class='{'dn' if ch < 0 else 'up'}'>{ch:+.0f} %</span>" if abs(ch) >= 1 else "0 %"
            if not s.scratched and f.streck is not None and s.streck is not None:
                pp = s.streck - f.streck
                d_str = f"<span class='{'up' if pp < 0 else 'dn'}'>{pp:+.1f}</span>"
            r = ratio.get(key)
            tag = ""
            if r is not None and r < 0.6 and (s.win_odds or 99) <= 25:
                tag = "<span class='tag'>understreckad</span>"
            elif r is not None and r > 1.6:
                tag = "<span class='tag'>överstreckad</span>"
            fmt = lambda v, p=2: f"{v:.{p}f}" if v is not None else "–"
            fixed_cells = ""
            if has_fixed:
                d_fix = ""
                if not s.scratched and s.fixed_open and s.fixed_odds:
                    ch = pct(s.fixed_open, s.fixed_odds)
                    d_fix = (f"<span class='{'dn' if ch < 0 else 'up'}'>{ch:+.0f} %</span>"
                             if abs(ch) >= 1 else "0 %")
                fixed_cells = (f"<td>{fmt(s.fixed_open)}</td>"
                               f"<td>{fmt(None if s.scratched else s.fixed_odds)}</td><td>{d_fix}</td>")
            out.append(
                f"<tr class='{cls}'><td>{s.number}</td><td class='l'>{e(s.horse)}{tag}</td>"
                f"<td class='l'>{e(s.driver)}</td><td>{fmt(f.win_odds)}</td>"
                f"<td>{fmt(None if s.scratched else s.win_odds)}</td><td>{d_odds}</td>"
                f"<td>{_spark(odds_hist)}</td>{fixed_cells}<td>{fmt(f.streck, 1)}</td>"
                f"<td>{fmt(None if s.scratched else s.streck, 1)}</td><td>{d_str}</td>"
                f"<td>{fmt(r)}</td></tr>")
        out.append("</table>")
    out.append("</body></html>")
    return "\n".join(out)
