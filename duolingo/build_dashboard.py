#!/usr/bin/env python3
"""
Regenerate the static dashboard page from data/weekly_duolingo.json.

Run this after parse_duolingo.py adds new weeks (the GitHub Actions workflow
does this automatically). Writes to index.html right here in this folder, so
GitHub Pages can serve it straight from the repo root (each dashboard is its
own top-level folder, e.g. akaukora.github.io/dashboards/duolingo/).

dashboard_template.html is a bare content fragment (title/link/style, then
the page body, then a script) with no <!DOCTYPE>/<html>/<head>/<body> of its
own -- that's deliberate, since the same fragment is also pasted into an
Artifact-hosted preview that supplies its own document shell. GitHub Pages
serves this file standalone though, with nothing to wrap it, so this script
adds a real HTML5 document shell around it -- crucially including the
viewport meta tag, without which mobile browsers render it as a shrunk-down
desktop page instead of a responsive one.
"""
import json
import os
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "data", "weekly_duolingo.json")
LEAGUE_PATH = os.path.join(HERE, "data", "league_weekly.json")
# Dated observations of the real course Score / unit position. Every entry here
# replaces a modeled point, and two or more with a Score make the forecast
# measurable instead of inferred from XP. See the README for how to add one.
SCORE_PATH = os.path.join(HERE, "data", "score_history.json")
# Offline (classroom) French course sessions -- time Duolingo cannot see.
OFFLINE_PATH = os.path.join(HERE, "data", "offline_sessions.json")
# WordDive minutes, logged by hand (via the log page or a direct edit): one row
# per period, columns start,end,minutes. Usually a Monday-to-Sunday week.
WORDDIVE_PATH = os.path.join(HERE, "data", "worddive_weekly.csv")
# Duolingo minutes from iPhone Screen Time, logged by hand: a fallback for
# weeks Duolingo sends no report email for. Same columns as WordDive.
SCREENTIME_PATH = os.path.join(HERE, "data", "duolingo_screentime.csv")
# Screen Time counts every minute the app is open (menus, leagues, ads) and
# only on the phone, so it isn't the same measure as the report's minutes.
# Once this many weeks have both, Screen Time is scaled by their ratio.
MIN_CALIBRATION_WEEKS = 3
TEMPLATE_PATH = os.path.join(HERE, "dashboard_template.html")
OUT_PATH = os.path.join(HERE, "index.html")

# A league week must overlap a report week by at least this many days before
# its score is used as a stand-in for that week.
MIN_OVERLAP_DAYS = 4

# How many nearby reported weeks to draw on when converting a stand-in week's
# XP into an estimate of minutes. A local window is used rather than a
# lifetime average because the XP-per-minute rate drifts a long way over time
# (roughly 7.9 in early 2025 to 13.8 by mid-2026, as Duolingo's scoring and
# his lesson mix changed). A lifetime figure would overstate minutes for the
# recent gaps by about a third.
RATIO_WINDOW_WEEKS = 12

DOC_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
"""
DOC_MID = "</head>\n<body>\n"
DOC_TAIL = "\n</body>\n</html>\n"


def _d(s):
    y, m, dd = (int(x) for x in s.split("-"))
    return date(y, m, dd)


def _overlap_days(a0, a1, b0, b1):
    lo, hi = max(a0, b0), min(a1, b1)
    return (hi - lo).days + 1 if hi >= lo else 0


def _local_xp_per_minute(target, reported):
    """Median XP-per-minute across the reported weeks nearest `target` in time.

    Deliberately local rather than lifetime: the rate climbs from roughly 7.9
    early in 2025 to 13.8 by mid-2026, so a single lifetime figure would
    overstate minutes for the recent gaps by about a third. The median (not the
    mean) keeps a single freak week from skewing the estimate -- individual
    weeks range from about 2.4 to 22.4 XP per minute.
    """
    usable = [r for r in reported
              if (r.get("minutes") or 0) > 0 and (r.get("xp") or 0) > 0 and not r.get("xp_missing")]
    if not usable:
        return None
    usable.sort(key=lambda r: abs((_d(r["week_start"]) - target).days))
    window = usable[:RATIO_WINDOW_WEEKS]
    ratios = sorted(r["xp"] / r["minutes"] for r in window)
    mid = len(ratios) // 2
    return ratios[mid] if len(ratios) % 2 else (ratios[mid - 1] + ratios[mid]) / 2


def read_period_csv(path):
    """start,end,minutes rows (WordDive, Screen Time), sorted by start."""
    out = []
    if os.path.exists(path):
        import csv
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("start") and row.get("minutes", "").strip():
                    out.append({"start": row["start"].strip(),
                                "end": (row.get("end") or row["start"]).strip(),
                                "minutes": float(row["minutes"])})
    return sorted(out, key=lambda r: r["start"])


def _per_day(periods):
    """Spread each period's minutes evenly over its days: {date: minutes}."""
    days = {}
    for r in periods:
        a, b = _d(r["start"]), _d(r["end"])
        n = (b - a).days + 1
        for i in range(max(n, 0)):
            day = a + timedelta(days=i)
            days[day] = days.get(day, 0) + r["minutes"] / n
    return days


def _week_from_days(days, week):
    """A report week's total, or None unless every one of its 7 days is
    covered -- a part-covered week would understate the time."""
    vals = [days.get(week + timedelta(days=i)) for i in range(7)]
    return None if any(v is None for v in vals) else sum(vals)


def screentime_scale(email_rows, st_days):
    """Ratio of reported to Screen Time minutes over weeks that have both,
    or None until there are MIN_CALIBRATION_WEEKS of them."""
    rep = st = 0.0
    n = 0
    for r in email_rows:
        m = r.get("minutes")
        if not m:
            continue
        w = _week_from_days(st_days, _d(r["week_start"]))
        if w:
            rep += m; st += w; n += 1
    return (rep / st if n >= MIN_CALIBRATION_WEEKS and st else None), n


def duolingo_days(email_rows, league_rows, screentime_rows=()):
    """Duolingo minutes / XP / lessons per calendar day, with each day's source.

    Report emails are authoritative: a report week's figures are spread evenly
    over its seven days. A day no email covers takes its time from Screen Time
    (scaled to the report's measure once calibrated), else from the league XP
    at the local XP-per-minute rate; its XP comes from the league score. Built
    per day so the dashboard can use Monday-to-Sunday weeks -- the weeks
    WordDive, Screen Time and the classes run on -- even though Duolingo's own
    reports run Saturday to Friday.
    """
    days = {}
    for r in email_rows:
        start = _d(r["week_start"])
        m, x, l = r.get("minutes"), r.get("xp"), r.get("lessons")
        if r.get("xp_missing"):
            x = None
        for i in range(7):
            days[start + timedelta(days=i)] = {
                "minutes": m / 7 if isinstance(m, (int, float)) else None,
                "xp": x / 7 if isinstance(x, (int, float)) else None,
                "lessons": l / 7 if isinstance(l, (int, float)) else None,
                "src": "email",
            }

    st_days = _per_day(screentime_rows)
    scale, overlap = screentime_scale(email_rows, st_days)

    league_day = {}
    for L in sorted(league_rows or [], key=lambda L: L["window_start"]):
        a, b = _d(L["window_start"]), _d(L["window_end"])
        n = (b - a).days + 1
        ratio = _local_xp_per_minute(a, email_rows)
        for i in range(n):
            league_day[a + timedelta(days=i)] = {
                "xp": L["xp"] / n, "ratio": ratio,
                "window": f"{a.isoformat()} to {b.isoformat()}",
                "competition": L.get("competition", "leagues")}

    first = min(days) if days else None
    for day in sorted(set(st_days) | set(league_day)):
        if day in days or (first and day < first):
            continue
        lg, st = league_day.get(day), st_days.get(day)
        rec = {"minutes": None, "xp": lg["xp"] if lg else None, "lessons": None, "src": "estimate"}
        if st is not None:
            rec.update(minutes=st * (scale or 1.0), time_source="screentime", st_raw=st)
        elif lg and lg["ratio"]:
            rec.update(minutes=lg["xp"] / lg["ratio"], time_source="league", ratio=lg["ratio"])
        if lg:
            rec.update(window=lg["window"], competition=lg["competition"])
        days[day] = rec

    print(f"Screen Time calibration: {overlap} overlapping week(s)" +
          (f", scale {scale:.2f}" if scale else f"; used as logged until {MIN_CALIBRATION_WEEKS}"))
    return days, scale


def monday_weeks(days, scale=None):
    """Sum daily figures into Monday-to-Sunday weeks. A metric is known for a
    week only when every day of it is (days before the first report count as
    zero: that's before the course began), so a half-covered week shows as
    "no figure" rather than an understated one."""
    if not days:
        return [], 0
    first, last = min(days), max(days)
    week = first - timedelta(days=first.weekday())
    out, n_est = [], 0
    while week <= last:
        span = [week + timedelta(days=i) for i in range(7)]
        recs = [days.get(d) for d in span]
        if any(recs):
            row = {"week_start": week.isoformat(), "week_end": span[-1].isoformat()}
            for m in ("minutes", "xp", "lessons"):
                vals = [0.0 if (r is None and d < first) else (r or {}).get(m) for d, r in zip(span, recs)]
                row[m] = round(sum(vals)) if all(v is not None for v in vals) else None
            est = [r for r in recs if r and r["src"] != "email"]
            row["email_days"] = sum(1 for r in recs if r and r["src"] == "email")
            row["estimated"] = bool(est)
            if est:
                n_est += 1
                srcs = [r.get("time_source") for r in est]
                row["time_source"] = "screentime" if "screentime" in srcs else ("league" if "league" in srcs else None)
                if "screentime" in srcs:
                    row["screentime_minutes"] = round(sum(r.get("st_raw", 0) for r in est))
                    row["screentime_scale"] = round(scale, 2) if scale else None
                ratios = [r["ratio"] for r in est if r.get("ratio")]
                if ratios:
                    row["xp_per_min_used"] = round(sum(ratios) / len(ratios), 1)
                wins = [r["window"] for r in est if r.get("window")]
                if wins:
                    row["league_window"] = wins[0] if len(set(wins)) == 1 else f"{wins[0].split(' to ')[0]} to {wins[-1].split(' to ')[1]}"
                    row["competition"] = next(r["competition"] for r in est if r.get("competition"))
            out.append(row)
        week += timedelta(days=7)
    return out, n_est


def main():
    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    league = []
    if os.path.exists(LEAGUE_PATH):
        with open(LEAGUE_PATH, encoding="utf-8") as f:
            league = json.load(f)

    last_email_end = max((r["week_end"] for r in data), default=None)
    days, st_scale = duolingo_days(data, league, read_period_csv(SCREENTIME_PATH))
    data, n_est = monday_weeks(days, st_scale)

    score_obs = []
    if os.path.exists(SCORE_PATH):
        with open(SCORE_PATH, encoding="utf-8") as f:
            score_obs = sorted(json.load(f), key=lambda o: o["date"])

    offline = []
    if os.path.exists(OFFLINE_PATH):
        with open(OFFLINE_PATH, encoding="utf-8") as f:
            offline = sorted(json.load(f), key=lambda o: o["date"])

    template = open(TEMPLATE_PATH, encoding="utf-8").read()
    template = template.replace("__LAST_EMAIL_END__", json.dumps(last_email_end))
    template = template.replace("__OFFLINE_JSON__", json.dumps(offline, ensure_ascii=False))
    worddive = []
    if os.path.exists(WORDDIVE_PATH):
        import csv
        with open(WORDDIVE_PATH, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("start") and row.get("minutes", "").strip():
                    worddive.append({"start": row["start"].strip(),
                                     "end": (row.get("end") or row["start"]).strip(),
                                     "minutes": float(row["minutes"])})
        worddive.sort(key=lambda r: r["start"])
    template = template.replace("__WORDDIVE_JSON__", json.dumps(worddive, ensure_ascii=False))
    template = template.replace(
        "__BUILT_AT__",
        json.dumps(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    template = template.replace("__SCORE_OBS_JSON__", json.dumps(score_obs, ensure_ascii=False))
    filled = template.replace("__DATA_JSON__", json.dumps(data, ensure_ascii=False))

    # Split the fragment right after the closing </style> tag: everything
    # before it (title/link/style) is genuine <head> content, everything
    # after (the page markup + the closing <script>) is <body> content.
    marker = "</style>"
    idx = filled.index(marker) + len(marker)
    head_content, body_content = filled[:idx], filled[idx:]

    out = DOC_HEAD + head_content + DOC_MID + body_content + DOC_TAIL
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        f.write(out)
    scored = sum(1 for o in score_obs if o.get("score") is not None)
    print(f"Wrote {OUT_PATH} with {len(data)} weeks "
          f"({len(data) - n_est} from emails, {n_est} with days estimated from Screen Time or league scores; Monday-to-Sunday weeks); "
          f"{len(score_obs)} position observation(s), {scored} with a Score; "
          f"{len(offline)} classroom session(s); {len(worddive)} WordDive period(s).")


if __name__ == "__main__":
    main()
