"""The "Forecasting results" tab: our own test of methods, and what published research found."""
import html, json, os
import scoring, update as u

e = html.escape


def tested():
    try:
        with open(os.path.join(u.HERE, "backtest.json"), encoding="utf-8") as f:
            data = json.load(f)
        out = ""
        for ahead, title in (("1", "1 month ahead"), ("12", "1 year ahead")):
            base = data[0]["months"][ahead]["miss"]
            rows = []
            for method in base:
                typical = sum(r["months"][ahead]["miss"][method] for r in data) / len(data)
                wins = sum(r["months"][ahead]["miss"][method] < r["months"][ahead]["miss"]["No change"] for r in data)
                rows.append((typical, method, wins))
            rows.sort()
            worst = rows[-1][0]
            body = "".join('<tr><th>%d. %s</th><td class=odds><b>%.1f%%</b><div class=bar><i style="width:%d%%"></i></div></td><td>%s</td></tr>' % (
                n, e(method), typical, round(100 * typical / worst),
                "the yardstick" if method == "No change" else "%d of %d prices" % (wins, len(data)))
                for n, (typical, method, wins) in enumerate(rows, 1))
            out += ("<h3>%s</h3><table class=record><tr><th>Method, best first</th><th>Typical miss</th><th>Beat &quot;no change&quot; on</th></tr>%s</table>") % (title, body)
        return out
    except (OSError, ValueError, KeyError, IndexError, TypeError, ZeroDivisionError):
        return "<p class=dim>Not tested yet.</p>"


def research():
    body = ""
    for r in scoring.read(os.path.join(u.HERE, "research.csv")):
        url = r.get("url") or ""
        link = ' <a href="%s" target="_blank" rel="noreferrer">paper</a>' % e(url) if url.startswith("https://") else ""
        body += "<div class=finding><h4>%s</h4><p>%s</p><p class=dim>Works for: %s<br>Limit: %s<br>%s, %s%s</p></div>" % tuple(
            [e(r.get(k) or "") for k in ("method", "finding", "works_for", "limit", "paper", "year")] + [link])
    return body or "<p class=dim>No research saved yet.</p>"


def panel():
    return ('<div class=takeaways><p><b>To guess a price, "no change" is very hard to beat.</b> Our test found no method clearly better.</p>'
            "<p><b>Our own forecasts are not proven yet.</b> The scores start when the first questions close.</p></div>"
            "<h3>Our test on past prices</h3><p class=dim>Each method guessed past prices using only what was known then. Typical miss is how far off it was: smaller is better. "
            "Monthly averages from about 1990, not bitcoin. This tests price size, not the chance of going up.</p>%s"
            "<h3>What published research found</h3>%s") % (tested(), research())


CSS = """.bar{height:7px;border-radius:4px;background:#8883;min-width:110px}.bar i{display:block;height:100%;border-radius:4px;background:#3a9d7a;animation:grow 1s ease-out}
.finding{border:1px solid #8884;border-radius:10px;padding:8px 14px;margin:10px 0}.finding h4{margin:2px 0}.finding p{margin:4px 0}
"""
