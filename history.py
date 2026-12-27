"""Downloads long price history and counts how often the price was higher some time later."""
import bisect, csv, datetime as dt, io, json, os
import update as u

OUT = os.path.join(u.HERE, "baserates.json")
SERIES = [("Brent oil (daily)", "DCOILBRENTEU", "1987-01-01"), ("Bitcoin (daily)", "CBBTCUSD", "2014-12-01"), ("Arabica coffee (monthly average)", "PCOFFOTMUSDM", "1990-01-01")] + [
    (label + " (monthly average)", code, "1990-01-01") for _, code, label, _ in u.MONTHLY]
HORIZONS = [("1 month later", 1), ("3 months later", 3), ("3 years later", 36)]


def parse(text):
    out = []
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        if len(row) == 2 and row[1] not in ("", "."):
            out.append((dt.date.fromisoformat(row[0]), float(row[1])))
    return out


def later(day, months):
    """Calendar months, so monthly data is not skipped by short months."""
    y, m = divmod(day.month - 1 + months, 12)
    return dt.date(day.year + y, m + 1, min(day.day, 28))


def rate(points, months):
    """(share of starting points where the first reading at least `months` later was higher, how many)."""
    dates = [d for d, _ in points]
    up = total = 0
    for day, value in points:
        i = bisect.bisect_left(dates, later(day, months))
        if i < len(points):
            total += 1
            up += points[i][1] > value
    return (round(100 * up / total), total) if total else (None, 0)


def main():
    result = []
    for name, code, since in SERIES:  # one at a time, so the PC stays usable
        try:
            points = parse(u.get(u.FRED % (code, since)))
            if not points:
                raise ValueError("no data")
        except Exception as ex:
            print("FAILED %s: %s" % (name, ex))
            continue
        row = {"name": name, "from": points[0][0].isoformat(), "to": points[-1][0].isoformat(), "rates": {}}
        for label, months in HORIZONS:
            row["rates"][label] = rate(points, months)
        result.append(row)
        print(name, row["from"], row["to"], row["rates"])
    if len(result) == len(SERIES):  # never replace a full file with a partial one
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)


if __name__ == "__main__":
    main()
