"""The price cards: what changed, where the price sits in its range, and a labelled chart."""
import datetime as dt, html, json, os
import scoring, update as u

e = html.escape


def money(v):
    return format(v, ",.0f") if v >= 1000 else format(v, ",.2f").rstrip("0").rstrip(".")


def short(day):
    return dt.date.fromisoformat(day).strftime("%b %Y")


def change(points, days):
    """Percent change from the last reading at least `days` before the newest one, or None."""
    limit = (dt.date.fromisoformat(points[-1][0]) - dt.timedelta(days=days)).isoformat()
    old = [v for d, v in points if d <= limit]
    return 100 * (points[-1][1] / old[-1] - 1) if old and old[-1] else None


def pill(label, pct):
    if pct is None:
        return "<span class=pill>%s<b>-</b></span>" % label
    kind, arrow = ("up", "&#9650;") if pct >= 0.05 else ("down", "&#9660;") if pct <= -0.05 else ("", "&#8226;")
    return '<span class="pill %s">%s<b>%s %.1f%%</b></span>' % (kind, label, arrow, abs(pct))


def graph(points):
    values = [v for _, v in points]
    lo, hi, avg = min(values), max(values), sum(values) / len(values)
    y = lambda v: 96 - (v - lo) * 86 / ((hi - lo) or 1)
    xy = [(i * 300 / (len(values) - 1), y(v)) for i, v in enumerate(values)]
    line = " ".join("%.1f,%.1f" % p for p in xy)
    data = json.dumps([[d, money(v), round(px / 3, 2), round(py, 1)] for (d, v), (px, py) in zip(points, xy)])
    mid = points[len(points) // 2][0]
    return ('<div class=plot data-points="%s"><svg viewBox="0 0 300 104" preserveAspectRatio="none" role="img" aria-label="Price from %s to %s, low %s, high %s">'
            '<polygon class=area points="0,104 %s 300,104"/><line class=avg x1="0" x2="300" y1="%.1f" y2="%.1f"/>'
            '<polyline class=line points="%s"/></svg>'
            '<i class=end style="top:%.1f%%"></i><i class=cursor hidden></i><output hidden></output>'
            '<span class=hi>high %s</span><span class=lo>low %s</span></div>'
            "<div class=axis><span>%s</span><span>%s</span><span>%s</span></div>") % (
        e(data), short(points[0][0]), short(points[-1][0]), money(lo), money(hi), line, y(avg), y(avg), line,
        xy[-1][1] / 1.04, money(hi), money(lo), short(points[0][0]), short(mid), short(points[-1][0]))


def swing(points, days=28):
    """How far the price moved in about a month, 8 times in 10, over the history shown."""
    moves, j = [], 0
    dates = [dt.date.fromisoformat(d) for d, _ in points]
    for i, (day, value) in enumerate(points):
        while j < len(points) and (dates[j] - dates[i]).days < days:
            j += 1
        if j < len(points) and value:
            moves.append(abs(points[j][1] / value - 1))
    moves.sort()
    return moves[int(len(moves) * 0.8)] if len(moves) >= 12 else None


def reading(points, place, gap):
    """The answers: is it dear, which way is it moving, and where might it be next month."""
    value = points[-1][1]
    high = max(v for _, v in points)
    quarter, year = change(points, 89), change(points, 364)
    level = "Expensive" if place >= 70 else "Cheap" if place <= 30 else "Mid-range"
    if quarter is None:
        way = "trend not known yet"
    else:
        way = "climbing" if quarter >= 5 else "falling" if quarter <= -5 else "holding steady"
    since = short(points[0][0])
    body = "<p class=verdict>%s, %s</p><dl class=answers>" % (level, way)
    stands = "at its average" if abs(gap) < 2 else "%.0f%% %s its average" % (abs(gap), "above" if gap > 0 else "below")
    peak = "at its highest" if value >= high else "%.0f%% under the peak" % (100 * (1 - value / high))
    body += "<dt>Is it expensive now?</dt><dd>It is %s and %s since %s.</dd>" % (stands, peak, since)
    if quarter is not None:
        more = "" if year is None else " and %s %.0f%% in a year" % ("up" if year >= 0 else "down", abs(year))
        body += "<dt>Which way?</dt><dd>%s %.0f%% in three months%s.</dd>" % ("Up" if quarter >= 0 else "Down", abs(quarter), more)
    move = swing(points)
    if move is not None:
        body += ("<dt>Next month?</dt><dd>Best single guess: about %s. 8 times in 10 the past move stayed within "
                 "%s to %s.</dd>") % (money(value), money(value * (1 - move)), money(value * (1 + move)))
    return body + "</dl>"


def facts(key):
    """Demand and past-record lines for a series, from the saved research."""
    out = ""
    for r in scoring.read(os.path.join(u.HERE, "demand.csv")):
        if r.get("series") == key:
            out += "<dt>Are buyers wanting more?</dt><dd>%s</dd><dt>Supply in 2027</dt><dd>%s</dd>" % (e(r.get("demand") or "-"), e(r.get("balance") or "-"))
    name = {"brent_spot": "Brent", "arabica_monthly": "Arabica"}.get(key) or next((label for n, _, label, _ in u.MONTHLY if n == key), None)
    try:
        with open(os.path.join(u.HERE, "baserates.json"), encoding="utf-8") as f:
            for r in json.load(f):
                if name and name != "Bitcoin" and r["name"].startswith(name):
                    out += "<dt>Higher after 3 years?</dt><dd>%d times in 100, in the past</dd>" % r["rates"]["3 years later"][0]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "<dl>%s</dl>" % out if out else ""


def card(key, name, unit, points, order):
    head = '<article class=card style="animation-delay:%dms"><h3>%s</h3>' % (order * 70, e(name))
    if not points:
        return head + "<p class=dim>No data yet. Press Refresh prices.</p></article>"
    day, value = points[-1]
    monthly = key.endswith("_monthly")
    when = "%s monthly average" % short(day) if monthly else "on " + dt.date.fromisoformat(day).strftime("%d %b %Y")
    body = head + "<p class=big>%s <span class=dim>%s</span></p><p class=dim>%s</p>" % (money(value), e(unit), when)
    if len(points) < 2:
        return body + ("<div class=collect>Collecting history: 1 reading so far.<br>The chart and changes appear as you open the app on more days.</div>"
                       "%s</article>") % facts(key)
    body += "<div class=pills>%s%s%s</div>%s" % (
        pill("1 month", change(points, 28)), pill("3 months", change(points, 89)), pill("1 year", change(points, 364)), graph(points))
    values = [v for _, v in points]
    lo, hi, avg = min(values), max(values), sum(values) / len(values)
    place = 100 * (value - lo) / ((hi - lo) or 1)
    gap = 100 * (value / avg - 1)
    body += ('<div class=range title="Where today sits between the low and the high"><i style="left:%.0f%%"></i></div>'
             '<div class=axis><span>Cheapest</span><span>Most expensive</span></div>') % place
    body += reading(points, place, gap)
    return body + facts(key) + "</article>"


CSS = """
body{max-width:1120px}.cards{grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:16px}
.card{padding:14px 16px;border-radius:14px;border-color:#8884;background:linear-gradient(160deg,#8881,#8880);box-shadow:0 1px 3px #0002;opacity:0;animation:rise .5s ease-out forwards;transition:transform .15s,box-shadow .15s}
.card:hover{transform:translateY(-3px);box-shadow:0 8px 24px #0003}.card h3{margin:0;font-size:13px;letter-spacing:.08em;text-transform:uppercase;opacity:.7}
.card p{margin:2px 0}.big{font-size:32px;font-weight:600;font-variant-numeric:tabular-nums}
.pills{display:flex;gap:6px;margin:10px 0}.pill{flex:1;border-radius:8px;background:#8882;padding:4px 6px;font-size:11px;text-align:center}.pill b{display:block;font-size:14px}
.pill.up b{color:#2fae7a}.pill.down b{color:#e06666}
.plot{position:relative;height:110px;touch-action:none}.plot svg{width:100%;height:100%;overflow:visible}
polyline.line{stroke:#3a9d7a;stroke-width:2;fill:none;vector-effect:non-scaling-stroke;clip-path:inset(-5% 100% -5% 0);animation:draw 1.4s .2s ease-out forwards}
.area{fill:#3a9d7a;opacity:0;animation:fade .8s 1s forwards}.avg{stroke:#888;stroke-dasharray:4 4;vector-effect:non-scaling-stroke;opacity:.7}
.plot i,.plot output,.plot span{position:absolute;pointer-events:none}.end{right:-4px;width:8px;height:8px;margin-top:-4px;border-radius:50%;background:#3a9d7a;animation:pulse 2s infinite}
.cursor{top:0;bottom:0;width:1px;background:#888}.plot output{top:-6px;transform:translateX(-50%);white-space:nowrap;background:Canvas;border:1px solid #8886;border-radius:6px;padding:1px 7px;font-size:12px}
.hi,.lo{left:2px;font-size:11px;opacity:.6}.hi{top:0}.lo{bottom:0}.axis{display:flex;justify-content:space-between;font-size:11px;opacity:.6}
.range{position:relative;height:6px;margin:12px 0 6px;border-radius:3px;background:linear-gradient(90deg,#2fae7a,#c9a227,#e06666)}.range i{position:absolute;top:-4px;width:4px;height:14px;margin-left:-2px;border-radius:2px;background:CanvasText}
.verdict{font-size:18px;font-weight:600;margin:10px 0 4px!important}dl.answers{display:block;border:0;padding:0;margin:0 0 6px;font-size:13px}dl.answers dt{font-weight:600;opacity:1;margin-top:6px}dl.answers dd{text-align:left;opacity:.85}dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:8px 0 0;padding-top:8px;border-top:1px solid #8884;font-size:12px}dt{opacity:.65}dd{margin:0;text-align:right}
.collect{margin:14px 0;padding:22px 10px;text-align:center;border:1px dashed #8886;border-radius:10px;font-size:13px;opacity:.75}
@keyframes rise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}@keyframes draw{to{clip-path:inset(-5% 0 -5% 0)}}@keyframes fade{to{opacity:.14}}
@keyframes pulse{0%{box-shadow:0 0 0 0 #3a9d7a99}100%{box-shadow:0 0 0 9px #3a9d7a00}}
@media (prefers-reduced-motion:reduce){*{animation-duration:.01ms!important;animation-delay:0ms!important;animation-iteration-count:1!important;transition:none!important}}
"""

# Hover (or touch) a chart to read the price on that date.
JS = """
for (const plot of document.querySelectorAll('.plot')) {
  const points = JSON.parse(plot.dataset.points), cursor = plot.querySelector('.cursor'), tip = plot.querySelector('output');
  plot.addEventListener('pointermove', (event) => {
    const box = plot.getBoundingClientRect(), share = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    const p = points[Math.round(share * (points.length - 1))];
    cursor.hidden = tip.hidden = false;
    cursor.style.left = p[2] + '%';
    tip.style.left = Math.min(82, Math.max(18, p[2])) + '%';
    tip.textContent = p[0] + ':  ' + p[1];
  });
  plot.addEventListener('pointerleave', () => { cursor.hidden = tip.hidden = true; });
}
"""
