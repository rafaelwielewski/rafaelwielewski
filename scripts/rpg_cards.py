"""Generate RPG-style stat cards for the GitHub profile README.

Reads public AND private activity through the GraphQL API with a personal
token (secret GH_STATS_TOKEN) and writes only aggregated numbers to SVG:
no repository or organization name ever leaves this script.

Usage:
  GH_STATS_TOKEN=... python scripts/rpg_cards.py          # real data
  python scripts/rpg_cards.py --mock                       # sample data
"""
import datetime as dt
import json
import os
import sys
import urllib.request
from collections import defaultdict
from xml.sax.saxutils import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "assets")
API = "https://api.github.com/graphql"

# Languages that say little about the work (markup, notebooks, build files).
IGNORED_LANGS = {
    "HTML", "CSS", "SCSS", "Sass", "Less", "Jupyter Notebook", "Makefile",
    "Dockerfile", "Procfile", "Batchfile", "PowerShell", "Shell", "Blade",
    "Twig", "Smarty", "HCL", "Mustache", "Handlebars", "Roff",
}
TOP_LANGS = 5

THEME = {
    "bg": "#2B1D0E", "panel": "#3B2812", "border": "#E8A33D",
    "gold": "#FFD34E", "text": "#F5E6C8", "muted": "#C9B48F",
}

QUERY = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    login
    createdAt
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
      commitContributionsByRepository(maxRepositories: 100) {
        contributions { totalCount }
        repository {
          isFork
          languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
            totalSize
            edges { size node { name } }
          }
        }
      }
    }
  }
}
"""


def gql(token, variables):
    body = json.dumps({"query": QUERY, "variables": variables}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "Authorization": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "rpg-cards",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    if data.get("errors"):
        raise SystemExit(f"GraphQL error: {data['errors']}")
    return data["data"]["viewer"]


def collect(token):
    """Walk the account year by year (the API allows one year per query)."""
    now = dt.datetime.now(dt.timezone.utc)
    first = gql(token, {"from": (now - dt.timedelta(days=1)).isoformat(), "to": now.isoformat()})
    start = dt.datetime.fromisoformat(first["createdAt"].replace("Z", "+00:00"))

    totals = defaultdict(int)
    days = {}
    langs = defaultdict(float)
    langs_by_window = defaultdict(lambda: defaultdict(float))
    year_start = start
    while year_start < now:
        year_end = min(year_start + dt.timedelta(days=365), now)
        c = gql(token, {"from": year_start.isoformat(), "to": year_end.isoformat()})["contributionsCollection"]
        totals["commits"] += c["totalCommitContributions"]
        totals["prs"] += c["totalPullRequestContributions"]
        totals["reviews"] += c["totalPullRequestReviewContributions"]
        totals["contributions"] += c["contributionCalendar"]["totalContributions"]
        totals["hidden"] += c["restrictedContributionsCount"]
        for week in c["contributionCalendar"]["weeks"]:
            for d in week["contributionDays"]:
                days[d["date"]] = d["contributionCount"]
        for item in c["commitContributionsByRepository"]:
            repo = item["repository"]
            if repo["isFork"] or not repo["languages"]["totalSize"]:
                continue
            weight = item["contributions"]["totalCount"]
            total = repo["languages"]["totalSize"]
            for edge in repo["languages"]["edges"]:
                share = weight * edge["size"] / total
                langs[edge["node"]["name"]] += share
                langs_by_window[year_end.date().isoformat()][edge["node"]["name"]] += share
        year_start = year_end

    # Languages: only the last 12 months, so the card shows the current loadout.
    recent = defaultdict(float)
    c = gql(token, {"from": (now - dt.timedelta(days=365)).isoformat(), "to": now.isoformat()})["contributionsCollection"]
    for item in c["commitContributionsByRepository"]:
        repo = item["repository"]
        if repo["isFork"] or not repo["languages"]["totalSize"]:
            continue
        weight = item["contributions"]["totalCount"]
        total = repo["languages"]["totalSize"]
        for edge in repo["languages"]["edges"]:
            recent[edge["node"]["name"]] += weight * edge["size"] / total
    langs = recent
    return {
        "since": start.year,
        "totals": dict(totals),
        "streak": streaks(days),
        "langs": dict(langs),
        "langs_by_window": {k: dict(v) for k, v in langs_by_window.items()},
    }


def streaks(days):
    longest = run = 0
    for date in sorted(days):
        run = run + 1 if days[date] > 0 else 0
        longest = max(longest, run)
    current = 0
    ordered = sorted(days, reverse=True)
    if ordered and days[ordered[0]] == 0:  # today may not have activity yet
        ordered = ordered[1:]
    for date in ordered:
        if days[date] == 0:
            break
        current += 1
    return {"longest": longest, "current": current}


def mock():
    return {
        "since": 2022,
        "totals": {"commits": 4810, "prs": 640, "reviews": 210, "contributions": 7522, "hidden": 0},
        "streak": {"longest": 25, "current": 6},
        "langs": {"Python": 41.0, "PHP": 27.0, "Dart": 14.0, "TypeScript": 10.0, "JavaScript": 5.0, "Vue": 3.0},
    }


def fmt(n):
    return f"{n:,}"


def card_trophies(d):
    t, s = d["totals"], d["streak"]
    years = dt.date.today().year - d["since"]
    items = [
        ("⚔️", fmt(t["contributions"]), "contributions"),
        ("🗡️", fmt(t["commits"]), "commits"),
        ("🛡️", fmt(t["prs"]), "pull requests"),
        ("🔍", fmt(t["reviews"]), "code reviews"),
        ("🔥", f"{s['longest']} days", "longest streak"),
        ("🗓️", f"{years}+ years", "on the adventure"),
    ]
    w, cw, gap = 840, 124, 12
    x0 = (w - (len(items) * cw + (len(items) - 1) * gap)) / 2
    cells = []
    for i, (icon, value, label) in enumerate(items):
        x = x0 + i * (cw + gap)
        cx = x + cw / 2
        cells.append(
            f'<rect x="{x:.0f}" y="54" width="{cw}" height="128" rx="8" fill="{THEME["panel"]}" stroke="{THEME["border"]}"/>'
            f'<text x="{cx:.0f}" y="94" text-anchor="middle" font-size="28" class="shine">{icon}</text>'
            f'<text x="{cx:.0f}" y="132" text-anchor="middle" class="n">{escape(value)}</text>'
            f'<text x="{cx:.0f}" y="157" text-anchor="middle" class="l">{escape(label)}</text>'
        )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="200" viewBox="0 0 {w} 200">
<style>
.t{{font-family:'Courier New',monospace}}
.n{{font-family:'Courier New',monospace;font-size:20px;font-weight:700;fill:{THEME["gold"]}}}
.l{{font-family:'Courier New',monospace;font-size:12px;fill:{THEME["text"]}}}
.shine{{animation:sh 3s ease-in-out infinite}}@keyframes sh{{50%{{opacity:.4}}}}
</style>
<rect width="{w}" height="200" rx="10" fill="{THEME["bg"]}"/>
<text x="{w/2:.0f}" y="34" text-anchor="middle" class="t" font-size="16" font-weight="700" fill="{THEME["gold"]}" letter-spacing="3">🏆 TROPHY ROOM</text>
{"".join(cells)}
</svg>
'''


LANG_COLORS = ["#FFD34E", "#E8A33D", "#C8742B", "#9C5A1E", "#7A4515"]


SLOTS = [("🗡️", "MAIN HAND"), ("🛡️", "OFF-HAND"), ("🏹", "RANGED"), ("🔮", "SPELL"), ("💍", "TRINKET")]


def card_langs(d):
    """'Equipped weapons': the most used languages as an RPG loadout."""
    langs = {k: v for k, v in d["langs"].items() if k not in IGNORED_LANGS}
    total = sum(langs.values()) or 1
    top = sorted(langs.items(), key=lambda kv: kv[1], reverse=True)[:len(SLOTS)]
    w, h = 840, 196
    gap = 12
    cw = (w - 80 - gap * (len(top) - 1)) / max(len(top), 1)
    x, bar_w = 40.0, 760
    segs, cells = [], []
    for i, (name, value) in enumerate(top):
        pct = value / total
        color = LANG_COLORS[i % len(LANG_COLORS)]
        segs.append(f'<rect x="{x:.1f}" y="52" width="{bar_w * pct:.1f}" height="12" fill="{color}"/>')
        x += bar_w * pct
        icon, slot = SLOTS[i]
        cx = 40 + i * (cw + gap)
        mid = cx + cw / 2
        cells.append(
            f'<rect x="{cx:.0f}" y="80" width="{cw:.0f}" height="100" rx="8" fill="{THEME["panel"]}" stroke="{color}"/>'
            f'<text x="{mid:.0f}" y="102" text-anchor="middle" class="s">{icon} {slot}</text>'
            f'<text x="{mid:.0f}" y="138" text-anchor="middle" class="k">{escape(name)}</text>'
            f'<text x="{mid:.0f}" y="164" text-anchor="middle" class="p" fill="{THEME["text"]}">{pct * 100:.0f}% of battles</text>'
        )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
<style>
.s{{font-family:'Courier New',monospace;font-size:12px;font-weight:700;fill:{THEME["muted"]};letter-spacing:1px}}
.k{{font-family:'Courier New',monospace;font-size:18px;font-weight:700;fill:{THEME["gold"]}}}
.p{{font-family:'Courier New',monospace;font-size:12px}}
</style>
<defs><clipPath id="r"><rect x="40" y="52" width="760" height="12" rx="6"/></clipPath></defs>
<rect width="{w}" height="{h}" rx="10" fill="{THEME["bg"]}"/>
<text x="40" y="34" font-family="Courier New,monospace" font-size="14" font-weight="700" fill="{THEME["gold"]}" letter-spacing="3">⚔️ EQUIPPED WEAPONS · most used languages, last 12 months</text>
<rect x="40" y="52" width="760" height="12" rx="6" fill="{THEME["panel"]}"/>
<g clip-path="url(#r)">{"".join(segs)}</g>
{"".join(cells)}
</svg>
'''


def main():
    if "--mock" in sys.argv:
        data = mock()
    else:
        token = os.environ.get("GH_STATS_TOKEN")
        if not token:
            raise SystemExit("Set GH_STATS_TOKEN (or use --mock).")
        data = collect(token)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "trophies.svg"), "w") as f:
        f.write(card_trophies(data))
    with open(os.path.join(OUT, "languages.svg"), "w") as f:
        f.write(card_langs(data))
    for window, wl in sorted(data.get("langs_by_window", {}).items()):
        wl = {k: v for k, v in wl.items() if k not in IGNORED_LANGS}
        tot = sum(wl.values()) or 1
        top = sorted(wl.items(), key=lambda kv: kv[1], reverse=True)[:6]
        print(f"window ending {window}: " + ", ".join(f"{k} {v / tot * 100:.0f}%" for k, v in top))
    t = data["totals"]
    print(f"ok: {t['contributions']} contributions, {t['commits']} commits, "
          f"{t['prs']} PRs, {len(data['langs'])} languages, hidden={t['hidden']}")


if __name__ == "__main__":
    main()
