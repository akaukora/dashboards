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


def merge_estimates(email_rows, league_rows, screentime_rows=()):
    """Email-derived weeks are authoritative. For a week with no report email,
    time comes from Screen Time if every day of it was logged (scaled to the
    report's measure once calibrated), else from the league XP at the local
    XP-per-minute rate; XP comes from the league score when there is one.

    League weeks end ~3 days off the report week and Screen Time weeks run
    Monday to Sunday, so neither is ever mixed into a week that has an email.
    Computed at build time, not stored: a week reverts to the real email
    figures the moment parse_duolingo.py picks that email up.
    """
    rows = sorted(email_rows, key=lambda r: r["week_start"])
    have = {r["week_start"] for r in rows}
    if not rows:
        return rows, 0
    league = [
        (_d(L["window_start"]), _d(L["window_end"]), L["xp"], L.get("competition", "leagues"))
        for L in (league_rows or [])
    ]
    st_days = _per_day(screentime_rows)
    scale, overlap = screentime_scale(rows, st_days)
    last = max([w_end for _, w_end, _, _ in league] + list(st_days.keys()) or [_d(rows[-1]["week_start"])])

    added = []
    week = _d(rows[0]["week_start"])
    while week <= last:
        key = week.isoformat()
        week_end = week + timedelta(days=6)
        if key not in have:
            best, best_ov = None, 0
            for l_start, l_end, xp, comp in league:
                ov = _overlap_days(week, week_end, l_start, l_end)
                if ov > best_ov:
                    best, best_ov = (l_start, l_end, xp, comp), ov
            lg = best if best and best_ov >= MIN_OVERLAP_DAYS else None
            st = _week_from_days(st_days, week)
            if lg or st is not None:
                row = {"week_start": key, "week_end": week_end.isoformat(),
                       "minutes": None, "xp": None, "lessons": None, "estimated": True}
                if lg:
                    l_start, l_end, xp, comp = lg
                    row.update(xp=xp, league_window=f"{l_start.isoformat()} to {l_end.isoformat()}",
                               competition=comp)
                if st is not None:
                    row.update(minutes=round(st * (scale or 1.0)), time_source="screentime",
                               screentime_minutes=round(st), screentime_scale=round(scale, 2) if scale else None)
                elif lg:
                    ratio = _local_xp_per_minute(week, rows)
                    if ratio:
                        row.update(minutes=round(lg[2] / ratio), time_source="league",
                                   xp_per_min_used=round(ratio, 1))
                row["source"] = "+".join(x for x in ("screentime" if st is not None else "", "league" if lg else "") if x)
                added.append(row)
        week += timedelta(days=7)

    merged = sorted(rows + added, key=lambda r: r["week_start"])
    print(f"Screen Time calibration: {overlap} overlapping week(s)" +
          (f", scale {scale:.2f}" if scale else f"; used as logged until {MIN_CALIBRATION_WEEKS}"))
    return merged, len(added)


# Kept for anything still importing the old name.
def merge_league_estimates(email_rows, league_rows):
    return merge_estimates(email_rows, league_rows)


def main():
    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    league = []
    if os.path.exists(LEAGUE_PATH):
        with open(LEAGUE_PATH, encoding="utf-8") as f:
            league = json.load(f)

    data, n_est = merge_estimates(data, league, read_period_csv(SCREENTIME_PATH))

    score_obs = []
    if os.path.exists(SCORE_PATH):
        with open(SCORE_PATH, encoding="utf-8") as f:
            score_obs = sorted(json.load(f), key=lambda o: o["date"])

    offline = []
    if os.path.exists(OFFLINE_PATH):
        with open(OFFLINE_PATH, encoding="utf-8") as f:
            offline = sorted(json.load(f), key=lambda o: o["date"])

    template = open(TEMPLATE_PATH, encoding="utf-8").read()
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
          f"({len(data) - n_est} from emails, {n_est} estimated from Screen Time or league scores); "
          f"{len(score_obs)} position observation(s), {scored} with a Score; "
          f"{len(offline)} classroom session(s); {len(worddive)} WordDive period(s).")


if __name__ == "__main__":
    main()
