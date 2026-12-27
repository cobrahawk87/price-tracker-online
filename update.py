"""Downloads public prices, appends them to prices.csv and lists predictions that are due.
Sends nothing from this computer except the requests for those public pages."""
import csv, datetime as dt, io, os, re, statistics, subprocess, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(HERE, "prices.csv")
LOG = os.path.join(HERE, "..", "predictions.md")
HEAD = ["fetched", "series", "period", "value", "unit", "source"]
FUEL = "https://www.fuelwatch.wa.gov.au/fuelwatch/fuelWatchRSS?Product=1&Region=%d"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=%s&cosd=%s"


def get(url):
    """Uses the curl that ships with Windows: FRED drops Python's own downloader."""
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    if not os.path.exists(curl):
        curl = "curl"  # not on Windows
    r = subprocess.run([curl, "-sSfL", "-m", "40", "--retry", "2", "--retry-all-errors", url], capture_output=True, timeout=150,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise OSError(r.stderr.decode("utf-8", "replace").strip()[:200])
    return r.stdout.decode("utf-8-sig")


def fuel(today):
    """Average of today's unleaded prices at metro Perth stations (North, South, East/Hills)."""
    prices, days = [], set()
    for region in (25, 26, 27):
        channel = ET.fromstring(get(FUEL % region).encode()).find("channel")
        found = [float(i.findtext("price")) for i in channel.findall("item") if i.findtext("price")]
        if not found:
            raise ValueError("no prices for region %d" % region)
        prices += found
        days.add(dt.datetime.strptime(channel.findtext("description")[:10], "%d/%m/%Y").date())
    if len(days) != 1:
        raise ValueError("regions report different days")
    return [("perth_ulp_average", days.pop().isoformat(), round(statistics.mean(prices), 1), "c/L", "FuelWatch, %d stations" % len(prices))]


def fred(series, name, unit, source, since):
    rows = [r for r in csv.reader(io.StringIO(get(FRED % (series, since)))) if len(r) == 2]
    if not rows or rows[0][1] != series:
        raise ValueError("unexpected reply")
    return [(name, day, round(float(v), 2), unit, source) for day, v in rows[1:] if v not in ("", ".")]


def table_rows():
    """Every row of every table in predictions.md, as {column: text}. Forgives common hand edits."""
    cols = None
    if not os.path.exists(LOG):
        return  # the online copy has no prediction log
    with open(LOG, encoding="utf-8", errors="replace") as f:
        for line in f:
            text = line.strip()
            if not text.startswith("|"):
                cols = None
                continue
            text = text[1:]
            if text.endswith("|") and not text.endswith("\\|"):
                text = text[:-1]
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", text)]
            if "Check on" in cells:
                cols = cells
            elif cols and set("".join(cells)) - set("-: "):
                yield dict(zip(cols, cells + [""] * (len(cols) - len(cells))))


def iso(text):
    """'2027-04-01' or '' when it is not a real date in that form."""
    text = text.strip("* ")
    try:
        return dt.date.fromisoformat(text).isoformat() if len(text) == 10 else ""
    except ValueError:
        return ""


# IMF monthly benchmark prices on FRED: (series name, code, label, unit)
MONTHLY = [("copper_monthly", "PCOPPUSDM", "Copper", "US$ a tonne"),
           ("iron_ore_monthly", "PIORECRUSDM", "Iron ore", "US$ a tonne"),
           ("aluminium_monthly", "PALUMUSDM", "Aluminium", "US$ a tonne"),
           ("nickel_monthly", "PNICKUSDM", "Nickel", "US$ a tonne"),
           ("uranium_monthly", "PURANUSDM", "Uranium", "US$ a pound"),
           ("wheat_monthly", "PWHEAMTUSDM", "Wheat", "US$ a tonne"),
           ("palm_oil_monthly", "PPOILUSDM", "Palm oil", "US$ a tonne"),
           ("lumber_monthly", "WPU081", "Wood (US lumber index)", "index, 1982=100")]


def due(today):
    """Predictions whose 'Check on' date has arrived and whose Result is empty."""
    return [iso(r["Check on"]) + "  " + r.get("Prediction", "") for r in table_rows()
            if iso(r["Check on"]) and iso(r["Check on"]) <= today and not r.get("Result")]


def main():
    today = dt.date.today()
    since = (today - dt.timedelta(days=400)).isoformat()
    jobs = {
        "Perth unleaded": lambda: fuel(today),
        "Brent oil": lambda: fred("DCOILBRENTEU", "brent_spot", "US$/barrel", "FRED (EIA), daily", since),
        "Arabica coffee": lambda: fred("PCOFFOTMUSDM", "arabica_monthly", "US c/lb", "FRED (IMF), monthly average", (today - dt.timedelta(days=1150)).isoformat()),
    }
    year = (today - dt.timedelta(days=1150)).isoformat()
    for name, code, label, unit in MONTHLY:
        jobs[label] = lambda name=name, code=code, unit=unit: fred(code, name, unit, "FRED (IMF), monthly average", year)
    jobs["Bitcoin"] = lambda: fred("CBBTCUSD", "bitcoin", "US$", "FRED (Coinbase), daily", year)
    have = {}
    if os.path.exists(CSV):
        with open(CSV, encoding="utf-8", errors="replace", newline="") as f:
            for r in csv.DictReader(f):
                have[(r["series"], r["period"])] = r["value"]  # the latest row for a period wins
    new, failed = [], []
    with ThreadPoolExecutor(3) as pool:  # a few at a time
        running = {name: pool.submit(fn) for name, fn in jobs.items()}
    for name, job in running.items():
        try:
            rows = job.result()
        except Exception as e:
            failed.append("%s: %s" % (name, e))
            continue
        # add only new or revised figures; old rows are never changed
        added = [r for r in rows if have.get((r[0], r[1])) != str(r[2])]
        new += [(today.isoformat(), *r) for r in added]
        last = rows[-1]
        print("%-15s %8s %s for %s (%d new)" % (name, last[2], last[3], last[1], len(added)))
    if new:
        first = not os.path.exists(CSV)
        with open(CSV, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if first:
                w.writerow(HEAD)
            w.writerows(new)
    for f in failed:
        print("FAILED", f)
    d = due(today.isoformat())
    print("\nPredictions to score now:" if d else "\nNo predictions are due yet.")
    for x in d:
        print(" ", x)


if __name__ == "__main__":
    main()
