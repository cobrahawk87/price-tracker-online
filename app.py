"""Fetches the latest prices, writes app.html and opens it. --no-open skips opening."""
import base64, contextlib, csv, datetime as dt, hashlib, html, io, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
import update as u
import cards
import results
import scoring

OUT = os.path.join(u.HERE, "app.html")
CARDS = [("perth_ulp_average", "Perth unleaded", "c/L"), ("brent_spot", "Brent oil", "US$ a barrel"), ("arabica_monthly", "Arabica coffee", "US c/lb"), ("bitcoin", "Bitcoin", "US$")] + [(name, label, unit) for name, _, label, unit in u.MONTHLY]
e = html.escape


def history():
    out = {}
    if os.path.exists(u.CSV):
        with open(u.CSV, encoding="utf-8", errors="replace", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    out.setdefault(r["series"], {})[r["period"]] = float(r["value"])
                except (TypeError, ValueError, KeyError):
                    pass  # a damaged row is skipped
    return {k: sorted(v.items()) for k, v in out.items()}


def chart(points):
    if len(points) < 2:
        return "<p class=dim>A line appears after the second reading.</p>"
    v = [p[1] for p in points]
    lo, hi = min(v), max(v)
    xy = " ".join("%.1f,%.1f" % (i * 200 / (len(v) - 1), 45 - (x - lo) * 40 / ((hi - lo) or 1)) for i, x in enumerate(v))
    return ('<svg viewBox="0 0 200 50" role="img" aria-label="from %s to %s"><polyline points="%s"/></svg>'
            "<p class=dim>%s to %s &middot; low %g, high %g</p>") % (v[0], v[-1], xy, e(points[0][0]), e(points[-1][0]), lo, hi)


def chance(row):
    text = row.get("Chance", "").strip("* ").rstrip("% ")
    return int(text) if text.isdigit() else None


def number(text):
    """'25%' is 25. Words such as 'No rating' sort below every number."""
    text = text.strip("* ").rstrip("% ")
    return int(text) if text.isdigit() else -1


# Click a heading to sort; click again to reverse. Cells without a number always stay at the bottom.
SCRIPT = """
for (const button of document.querySelectorAll('th button')) button.addEventListener('click', () => {
  const th = button.parentElement, table = th.closest('table'), col = th.cellIndex, numeric = /buying|years|change/.test(button.textContent);
  const old = th.getAttribute('aria-sort');
  const down = old === 'none' ? numeric : old === 'ascending';
  for (const other of table.tHead.rows[0].cells) other.setAttribute('aria-sort', 'none');
  th.setAttribute('aria-sort', down ? 'descending' : 'ascending');
  const value = (row) => row.cells[col].textContent.trim();
  const rows = [...table.tBodies[0].rows].sort((a, b) => {
    if (numeric) {
      const x = parseInt(value(a), 10), y = parseInt(value(b), 10);
      if (isNaN(x) || isNaN(y)) return isNaN(x) - isNaN(y);
      return down ? y - x : x - y;
    }
    return down ? value(b).localeCompare(value(a)) : value(a).localeCompare(value(b));
  });
  table.tBodies[0].append(...rows);
});
"""


def predictions():
    return sorted((r for r in u.table_rows() if chance(r) is not None), key=lambda r: r.get("Check on", ""))


def lean(p):
    return "Likely" if p >= 70 else "Leaning yes" if p > 55 else "Coin toss" if p >= 45 else "Unlikely"


def today():
    return dt.date.today().isoformat()


# tells window.py the window is still open, and says so if the app behind it has stopped
PING = ("setInterval(() => fetch('ping').then(r => { if (!r.ok) throw 0; }).catch(() => "
        "{ const b = document.getElementById('gone'); if (b) b.hidden = false; }), 20000);\n")
GONE = '<p id=gone class=warn role=alert hidden>Price Tracker has stopped. Close this window and open it again from the desktop icon.</p>'


def short_term(today, window=False):
    rows = scoring.questions(today)
    s = scoring.scoreboard(rows)

    def score(key):
        value, count = s[key]
        return "no results yet" if value is None else "%.3f over %d" % (value, count)

    body = ""
    for r in rows:
        claude = "%s%%" % r["claude"]
        mine = "-" if r["mine"] is None else "%d%%" % r["mine"]
        if r["mine"] is None and r["closes"] > today:
            claude = "hidden until you guess"
            if window:
                mine = ('<form method="post" action="guess"><input type="hidden" name="question" value="%s">'
                        '<input name="chance" type="number" min="0" max="100" required aria-label="Your chance in percent"> '
                        "<button>Save</button></form>") % e(r["question"])
        if r["outcome"] is not None:
            state = "Yes" if r["outcome"] else "No"
        else:
            state = "Not scored: no reading that day" if r["missed"] else "Waiting for data" if r["check_on"] <= today else "Open"
        body += "<tr><td>%s</td><td class=num>%s</td><td class=num>%s</td><td class=num>%s</td><td>%s</td></tr>" % (
            e(r["question"]), e(r["check_on"]), mine, claude, state)
    return ("<h2>Short-term questions</h2><p class=dim>Type how likely you think each one is, 0 to 100. A saved guess cannot be changed. Fuel questions need this app opened on the check date.</p>"
            "<p><b>Score</b> (lower is better; always saying 50%% scores 0.250)<br>You: %s &middot; Claude on the same ones: %s &middot; Claude on all: %s</p>"
            "<p class=dim>Fewer than about 20 results says very little.</p>"
            "<table><tr><th>Question</th><th>Check on</th><th>You</th><th>Claude</th><th>Result</th></tr>%s</table>") % (
            score("you"), score("claude_same"), score("claude_all"), body)


def odds(share):
    """One past share as a coloured bar around the coin-toss mark."""
    kind, word = (("up", "usually higher") if share >= 60 else ("up lean", "slightly more often higher") if share >= 56
                  else ("flat", "coin toss") if share >= 45 else ("down", "usually not higher"))
    return ('<td class="odds %s"><b>%d</b><span class=dim> in 100</span><div class=meter><i style="width:%d%%"></i></div>'
            "<small>%s</small></td>") % (kind, share, share, word)


def too_short():
    return '<td class="odds"><small>Not shown: too little history, nearly all one big rise.</small></td>'


def base_rates():
    try:
        with open(os.path.join(u.HERE, "baserates.json"), encoding="utf-8") as f:
            data = json.load(f)
        labels = list(data[0]["rates"])
        data.sort(key=lambda r: (r["name"].startswith("Bitcoin"), -r["rates"][labels[-1]][0]))
        body = "".join("<tr><th>%s<br><span class=dim>since %s</span></th>%s</tr>" % (
            e(r["name"].split(" (")[0]), e(r["from"][:4]), "".join(too_short() if r["name"].startswith("Bitcoin") and k == labels[-1]
                                                   else odds(r["rates"][k][0]) for k in labels)) for r in data)
        short = [r["rates"][k][0] for r in data for k in labels[:-1] if not r["name"].startswith("Bitcoin")]
        longer = [r["rates"][labels[-1]][0] for r in data if not r["name"].startswith("Bitcoin")]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return ""
    tosses = sum(45 <= x <= 55 for x in short)
    return ("<h2>Did the price go up before?</h2>"
            "<div class=takeaways><p><b>Short term is mostly a coin toss.</b> %d of %d one and three month results are between 45 and 55 in 100.</p>"
            "<p><b>Three years leans upward.</b> Every one was higher more often than not: %d to %d times in 100.</p></div>"
            "<p class=dim>Out of 100 past starting points, how many times the price was higher later. The mark in each bar is 50, a coin toss. "
            "Not adjusted for inflation, and the past is only a starting point. Iron ore looks low short term partly because its price often did not move at all, which does not count as higher.</p>"
            "<table class=record><tr><th>Price</th>%s</tr>%s</table>") % (
        tosses, len(short), min(longer), max(longer), "".join("<th>%s</th>" % e(k) for k in labels), body)


RECORD_CSS = """
.takeaways{display:flex;flex-wrap:wrap;gap:10px}.takeaways p{flex:1 1 240px;margin:0;padding:10px 14px;border-radius:10px;background:#8881;border-left:4px solid #3a9d7a}
.record td.odds{vertical-align:top;min-width:92px}.odds b{font-size:20px;font-variant-numeric:tabular-nums}.odds small{display:block;opacity:.75}
.summary{border-radius:14px;padding:12px 18px;margin:12px 0;background:#3a9d7a18;border:1px solid #3a9d7a66}.summary h2{margin:0 0 6px}.summary li{margin:4px 0}
.meter{position:relative;height:8px;margin:3px 0;border-radius:4px;background:#8883}.meter i{display:block;height:100%;border-radius:4px;background:#999;animation:grow 1s ease-out}
.meter:after{content:"";position:absolute;left:50%;top:-2px;bottom:-2px;width:2px;background:CanvasText;opacity:.6}
.up .meter i{background:#2fae7a}.lean .meter i{background:#8cc084}.down .meter i{background:#e06666}@keyframes grow{from{width:0}}
"""


# Items that are only a price to follow. Anything else counts as something you can buy in a shop.
WATCH_ONLY = ("gold", "silver", "copper", "iron ore", "aluminium", "nickel", "uranium", "lithium", "wheat", "data cent",
              "water", "palm", "wood", "bitcoin", "cyber", "video games", "apps", "coffee beans", "brent", "oil", "inflation")


def take_table(items, first_column):
    body = "".join("<tr><th>%s</th>%s<td>%s</td></tr>" % (
        e(c[0]), "".join("<td class=num>%s</td>" % e(x) for x in c[1:-1]), e(c[-1])) for c in items)
    heads = "".join('<th aria-sort="%s"><button type="button">%s</button></th>' % (
        "descending" if name == "Higher in 3 years" else "none", name) for name in first_column)
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (heads, body)


def price_and_change(points):
    """Latest price and its change from a year earlier, when the history reaches that far."""
    if not points:
        return "no free series", "-"
    day, value = points[-1]
    year_ago = "%d%s" % (int(day[:4]) - 1, day[4:])
    old = [v for d, v in points if d <= year_ago]
    change = "%+.0f%%" % (100 * (value / old[-1] - 1)) if old and old[-1] else "-"
    return "%g (%s)" % (value, day), change


def demand_table():
    """demand.csv: item, series, unit, demand, driver, against, buy, source."""
    rows = scoring.read(os.path.join(u.HERE, "demand.csv"))
    hist, body = history(), ""
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items() if k}
        if not r.get("demand"):
            continue
        price, change = price_and_change(hist.get(r.get("series", "")))
        if price == "no free series" and r.get("price_note"):
            price = r["price_note"]
        if hist.get(r.get("series", "")):
            price += " " + r.get("unit", "")
        url = r.get("source", "")
        link = ' <a href="%s" target="_blank" rel="noreferrer">source</a>' % e(url) if url.startswith("https://") else ""
        body += ("<tr><th>%s</th><td>%s</td><td>%s</td><td class=num>%s</td>"
                 "<td>%s<br><span class=dim>Against: %s<br>To buy: %s</span>%s</td></tr>") % (
            e(r.get("item", "")), e(r.get("demand", "")), e(price), e(change), e(r.get("driver", "")),
            e(r.get("against", "")), e(r.get("buy", "")), link)
    if not body:
        return "<p class=dim>No demand research saved yet.</p>"
    heads = "".join('<th aria-sort="none"><button type="button">%s</button></th>' % h for h in
                    ("Item", "Demand", "Latest price", "Price change in 1 year", "Why"))
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (heads, body)


def supply_table():
    body = ""
    for r in scoring.read(os.path.join(u.HERE, "demand.csv")):
        r = {k: (v or "").strip() for k, v in r.items() if k}
        url = r.get("supply_source", "")
        link = ' <a href="%s" target="_blank" rel="noreferrer">source</a>' % e(url) if url.startswith("https://") else ""
        body += "<tr><th>%s</th><td>%s</td><td>%s</td><td><b>%s</b></td><td>%s%s</td></tr>" % (
            e(r.get("item", "")), e(r.get("demand_outlook", "")), e(r.get("supply_outlook", "")), e(r.get("balance", "")),
            e(r.get("confidence", "")), link)
    if not body:
        return "<p class=dim>No supply research saved yet.</p>"
    heads = "".join('<th aria-sort="none"><button type="button">%s</button></th>' % h for h in
                    ("Item", "Demand outlook", "Supply outlook", "Balance", "How sure"))
    return ("<p class=dim>Outlooks for 2027, researched 27 Dec 2026. A shortage does not guarantee a higher price: the price may already include it.</p>"
            "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>") % (heads, body)


def summary(items, hist):
    """The short read at the top, worked out from the same data as the page."""
    points = []
    moves = []
    for key, name, _ in CARDS:
        series = hist.get(key)
        pct = cards.change(series, 364) if series and len(series) > 1 else None
        if pct is not None:
            moves.append((pct, name))
    moves.sort()
    if moves:
        points.append(("Biggest moves in a year", ", ".join("%s %+.0f%%" % (n, p) for p, n in moves[::-1][:3] if p > 0) or "nothing rose",
                       ", ".join("%s %+.0f%%" % (n, p) for p, n in moves[:3] if p < 0) or "nothing fell"))
    rows = [r for r in scoring.read(os.path.join(u.HERE, "demand.csv")) if r.get("item")]
    short = [r["item"].split(" (")[0] for r in rows if r.get("balance") == "Shortage"]
    lean = [r["item"].split(" (")[0] for r in rows if r.get("balance") == "Leans shortage"]
    buy = []
    for c in items:
        if not c[0].lower().startswith(WATCH_ONLY) and c[1].rstrip("%").isdigit():
            buy.append((int(c[1].rstrip("%")), c[0].split(" (")[0]))
    out = ""
    if buy:
        best = max(buy)
        verdict = "Nothing needs buying now." if best[0] < 50 else "%s is the one to look at." % best[1]
        out += "<li><b>Priority:</b> %s Highest buy-now score: %s, %d%%.</li>" % (verdict, e(best[1]), best[0])
    if points:
        out += "<li><b>Up most in a year:</b> %s.</li><li><b>Down most:</b> %s.</li>" % (e(points[0][1]), e(points[0][2]))
    if short or lean:
        out += "<li><b>Running short for 2027:</b> %s.</li>" % e(", ".join(short + ["%s (maybe)" % n for n in lean]))
    today = dt.date.today().isoformat()
    due = sorted(q["check_on"] for q in scoring.read(scoring.QUESTIONS) if q.get("check_on", "") >= today)
    if due:
        out += "<li><b>Next result to check:</b> %s.</li>" % e(due[0])
    return "<section class=summary><h2>Today in 30 seconds</h2><ul>%s</ul></section>" % out if out else ""


def take_tabs(items):
    """Two tabs that work without scripts: what you can buy, and prices you only watch."""
    watch = [c for c in items if c[0].lower().startswith(WATCH_ONLY)]
    buy = [c for c in items if c not in watch]
    # watched prices have no "worth buying" column
    return ('<div class=tabs><input type="radio" name="take" id="t-buy" checked><label for="t-buy">Things you can buy</label>'
            '<input type="radio" name="take" id="t-watch"><label for="t-watch">Prices to watch</label>'
            '<input type="radio" name="take" id="t-demand"><label for="t-demand">Demand and price</label>'
            '<input type="radio" name="take" id="t-supply"><label for="t-supply">Demand vs supply</label>'
            '<input type="radio" name="take" id="t-results"><label for="t-results">Forecasting results</label>'
            '<input type="radio" name="take" id="t-chains"><label for="t-chains">Demand chains</label>'
            '<input type="radio" name="take" id="t-forecast"><label for="t-forecast">Demand forecast</label>'
            "<div id=p-buy>%s</div><div id=p-watch>%s</div><div id=p-demand>%s</div><div id=p-supply>%s</div><div id=p-results>%s</div><div id=p-chains>%s</div><div id=p-forecast>%s</div></div>") % (
        take_table(buy, ("Item", "Worth buying now", "Higher in 3 years", "Why")),
        take_table([[c[0], c[2], c[3]] for c in watch], ("Price", "Higher in 3 years", "Why")), demand_table(), supply_table(), results.panel(), results.chains(), results.demand_forecasts())


def status(window, updated, updating):
    if updating:
        return "Getting the latest prices&hellip; this page updates by itself."
    stamp = updated if window else dt.datetime.now()  # the saved file is built right after fetching
    return "Prices last fetched %s." % stamp.strftime("%d %b %Y, %H:%M") if stamp else "Showing saved prices."


def page(messages, window=False, notice="", updated=None, updating=False):
    hist = history()
    script = SCRIPT + cards.JS + (PING if window else "")
    button = '<form method="post" action="refresh"><button>Refresh prices</button></form>' if window else ""
    boxes = "".join(cards.card(key, name, unit, hist.get(key), i) for i, (key, name, unit) in enumerate(CARDS))
    try:
        with open(os.path.join(u.HERE, "take.txt"), encoding="utf-8-sig", errors="replace") as f:
            written, *lines = f.read().splitlines()
    except (OSError, ValueError):  # missing or empty
        written, lines = "an unknown date", []
        messages = messages + ["FAILED: take.txt is missing or empty, so there is no take to show."]
    notes, items = "", []
    for line in lines:
        cells = [c.strip() for c in line.split("|")]
        if len(cells) == 4:
            items.append(cells)
        elif len(cells) > 1:  # a note such as today's caveats, kept above the sortable table
            notes += "<p class=warn><b>%s:</b> %s</p>" % (e(cells[0]), e(" ".join(cells[1:])))
    items.sort(key=lambda c: number(c[2]), reverse=True)
    take = take_tabs(items)
    today = dt.date.today().isoformat()
    preds = ""
    for r in predictions():
        p, date = chance(r), u.iso(r.get("Check on", ""))
        state = r.get("Result") or ("Due now" if date and date <= today else "Check " + (date or r.get("Check on") or "?"))
        preds += "<tr><td>%s</td><td class=num>%d%%<br><span class=dim>%s</span></td><td>%s</td></tr>" % (e(r.get("Prediction", "")), p, lean(p), e(state))
    warn = ("<p class=warn role=status>%s</p>" % e(notice) if notice else "") + "".join("<p class=warn>%s</p>" % e(m) for m in messages if m.startswith("FAILED")) + summary(items, hist)
    content = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Price Tracker</title>
<meta name="viewport" content="width=device-width, initial-scale=1">%s
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-%s'; connect-src 'self'; form-action 'self'">
<style>
:root{color-scheme:light dark}body{font:15px/1.5 system-ui,sans-serif;max-width:860px;margin:24px auto;padding:0 16px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}.card{border:1px solid #8886;border-radius:8px;padding:0 14px}
.big{font-size:30px;margin:0}.dim{opacity:.65;font-size:13px}svg{width:100%%;height:50px}polyline{fill:none;stroke:#3a9d7a;stroke-width:2}
table{border-collapse:collapse;width:100%%}th,td{border-top:1px solid #8886;padding:7px 10px 7px 0;text-align:left;vertical-align:top}th{font-weight:600}.tabs>input{position:absolute;opacity:0}.tabs>label{display:inline-block;padding:6px 14px;cursor:pointer;border-bottom:3px solid transparent}
.tabs>input:checked+label{border-color:#3a9d7a;font-weight:600}.tabs>input:focus-visible+label{outline:2px solid #3a9d7a}.tabs>div{display:none}
#t-buy:checked~#p-buy,#t-watch:checked~#p-watch,#t-demand:checked~#p-demand,#t-supply:checked~#p-supply,#t-results:checked~#p-results,#t-chains:checked~#p-chains,#t-forecast:checked~#p-forecast{display:block}header{display:flex;justify-content:space-between;align-items:center;gap:12px}
button:not(th button){font:inherit;padding:4px 14px;border:1px solid #3a9d7a;border-radius:6px;background:#3a9d7a;color:#fff;cursor:pointer}
input[type=number]{font:inherit;width:4.5em;padding:3px 6px}form{margin:0;white-space:nowrap}th button{all:unset;cursor:pointer}th button:hover{text-decoration:underline}th button:focus-visible{outline:2px solid #3a9d7a}
th[aria-sort=descending] button::after{content:" \\25BC"}th[aria-sort=ascending] button::after{content:" \\25B2"}
.num{white-space:nowrap}.warn{border:1px solid #c77;border-radius:6px;padding:6px 10px}
</style>
<header><h1>Price Tracker</h1>%s</header>%s<p class=dim>%s</p>%s<div class=cards>%s</div>
%s%s<h2>My take</h2><p class=dim>Claude's judgement calls from %s, not measured odds. Not financial advice.</p>%s%s
<h2>Predictions</h2><p class=dim>Judgement calls, not proven forecasts. Not financial advice.</p><table><tr><th>Prediction</th><th>Chance</th><th>Status</th></tr>%s</table>
<script>%s</script>
</html>""" % ('<meta http-equiv="refresh" content="3">' if updating else "", base64.b64encode(hashlib.sha256(script.encode()).digest()).decode(), button, GONE if window else "", status(window, updated, updating), warn, boxes, "" if os.environ.get("TRACKER_PUBLIC") else short_term(today, window), base_rates(), e(written), notes, take, preds, script)
    if os.environ.get("TRACKER_PUBLIC"):  # the online page: no guesses or personal prediction log
        a, b = content.index("<h2>Predictions</h2>"), content.index("<script>")
        content = content[:a] + content[b:]
    return content.replace("</style>", cards.CSS + RECORD_CSS + results.CSS + "</style>", 1)


def fetch():
    """Runs the price update and returns what it printed."""
    buf = io.StringIO()  # pythonw has no console to print to
    with contextlib.redirect_stdout(buf):
        try:
            u.main()
        except Exception as ex:
            print("FAILED update: %s" % ex)
    return buf.getvalue().splitlines()


def error_page(ex, window=False):
    return ('<!doctype html><meta charset="utf-8"><title>Price Tracker</title><h1>Price Tracker could not build the page</h1>'
            "<p>%s</p><p>Tell Claude this message.</p>") % e("%s: %s" % (type(ex).__name__, ex)) + (
        GONE + "<script>%s</script>" % PING if window else "")


def main():
    messages = fetch()
    try:
        content = page(messages)
    except Exception as ex:  # show the problem: pythonw would otherwise fail silently
        content = error_page(ex)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    if "--no-open" not in sys.argv:
        os.startfile(OUT)


if __name__ == "__main__":
    main()
