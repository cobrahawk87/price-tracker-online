"""Short-term questions, your guesses and Brier scores. 0 is perfect; always saying 50% scores 0.25."""
import csv, datetime as dt, os
import update as u

QUESTIONS = os.path.join(u.HERE, "questions.csv")
GUESSES = os.path.join(u.HERE, "guesses.csv")


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        return list(csv.DictReader(f))


def percent(text):
    text = (text or "").strip().rstrip("% ")
    return int(text) if text.isdigit() and int(text) <= 100 else None


def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def outcome(q, prices):
    """True, False, or None while the data cannot answer it yet."""
    day, limit, direction = u.iso(q.get("check_on") or ""), number(q.get("threshold")), q.get("direction")
    if not day or limit is None or direction not in ("above", "below"):
        return None
    series = {r["period"]: number(r["value"]) for r in prices if r.get("series") == q.get("series")}
    series = {k: v for k, v in series.items() if u.iso(k or "") and v is not None}
    start = dt.date.fromisoformat(day)
    if q["series"] == "arabica_monthly":  # the month before the check date
        value = series.get((start.replace(day=1) - dt.timedelta(days=1)).replace(day=1).isoformat())
    elif q["series"] == "perth_ulp_average":  # that day only: prices swing through the week
        value = series.get(day)
    else:  # markets close on some days: the last reading up to the date, once the data has reached it
        earlier = [k for k in series if (start - dt.timedelta(days=5)).isoformat() <= k <= day]
        value = series[max(earlier)] if earlier and max(series) >= day else None
    if value is None:
        return None
    return value > limit if direction == "above" else value < limit


def closes(q, day):
    """First day a guess is refused. A monthly average is closed once its month is over."""
    return day[:8] + "01" if q.get("series") == "arabica_monthly" else day


def questions(today):
    """Every short question with your guess (if any) and its outcome (if known)."""
    prices = read(u.CSV)
    mine = {}
    for g in read(GUESSES):
        mine.setdefault(g.get("question"), percent(g.get("chance")))  # the first guess counts
    out = []
    for q in read(QUESTIONS):
        text, day = q.get("question") or "", u.iso(q.get("check_on") or "")
        if not text or not day:
            continue
        out.append({"question": text, "check_on": day, "claude": percent(q.get("chance")), "mine": mine.get(text),
                    "closes": closes(q, day), "outcome": outcome(q, prices) if day <= today else None,
                    # FuelWatch gives no history, so a missed day can never be filled in
                    "missed": q.get("series") == "perth_ulp_average" and day < today
                              and not any(p.get("series") == q["series"] and p.get("period") == day for p in prices)})
    return sorted(out, key=lambda q: q["check_on"])


def brier(pairs):
    return sum((p / 100 - o) ** 2 for p, o in pairs) / len(pairs) if pairs else None


def scoreboard(rows):
    """Compares you and Claude only on questions you both answered."""
    done = [r for r in rows if r["outcome"] is not None and r["claude"] is not None]
    both = [r for r in done if r["mine"] is not None]
    return {"claude_all": (brier([(r["claude"], r["outcome"]) for r in done]), len(done)),
            "you": (brier([(r["mine"], r["outcome"]) for r in both]), len(both)),
            "claude_same": (brier([(r["claude"], r["outcome"]) for r in both]), len(both))}


def add_guess(question, chance, today):
    """Returns an error message, or None when saved. No guesses on or after the check date, no changes."""
    value = percent(chance)
    if value is None:
        return "Type a whole number from 0 to 100."
    row = next((r for r in questions(today) if r["question"] == question), None)
    if not row:
        return "That question is no longer in the list."
    if row["mine"] is not None:
        return "You already guessed this one."
    if row["closes"] <= today:
        return "Too late: guesses for this one have closed."
    first = not os.path.exists(GUESSES) or os.path.getsize(GUESSES) == 0
    with open(GUESSES, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if first:
            w.writerow(["made", "question", "chance"])
        w.writerow([today, question, value])
    return None
