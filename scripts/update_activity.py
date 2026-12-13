"""Refresh the profile cards from GitHub's contribution calendar."""

from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        weeks { contributionDays { date contributionCount contributionLevel } }
      }
    }
    repositories(first: 100, after: $cursor, privacy: PUBLIC, ownerAffiliations: [OWNER]) {
      nodes { primaryLanguage { name } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""
COLORS = {
    "NONE": "#1e2d47",
    "FIRST_QUARTILE": "#174b9e",
    "SECOND_QUARTILE": "#197bea",
    "THIRD_QUARTILE": "#57b8ff",
    "FOURTH_QUARTILE": "#a1deff",
}
SVG = "{http://www.w3.org/2000/svg}"
ET.register_namespace("", SVG[1:-1])


def fetch_activity():
    variables = {"login": os.environ["GITHUB_REPOSITORY_OWNER"], "cursor": None}
    languages = Counter()
    while True:
        request = Request(
            "https://api.github.com/graphql",
            data=json.dumps({"query": QUERY, "variables": variables}).encode(),
            headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
                     "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        if result.get("errors"):
            raise RuntimeError(result["errors"])
        user = result["data"]["user"]
        repos = user["repositories"]
        for repo in repos["nodes"]:
            language = repo["primaryLanguage"]
            languages[language["name"] if language else None] += 1
        if not repos["pageInfo"]["hasNextPage"]:
            break
        variables["cursor"] = repos["pageInfo"]["endCursor"]

    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    days = [(date.fromisoformat(day["date"]), day["contributionCount"], day["contributionLevel"])
            for week in weeks for day in week["contributionDays"]]
    return days, languages


def summarize(days, languages):
    if len(days) < 365 or any(b[0] - a[0] != timedelta(days=1) for a, b in zip(days, days[1:])):
        raise ValueError("Incomplete contribution calendar")
    counts = [count for _, count, _ in days]
    longest = streak = 0
    for count in counts:
        streak = streak + 1 if count else 0
        longest = max(longest, streak)
    return {
        "contributions": sum(counts),
        "active-days": sum(count > 0 for count in counts),
        "streak": f"{longest} day" if longest == 1 else f"{longest} days",
        "best-day": max(counts),
        "repos": sum(languages.values()),
    }


def draw_calendar(group, days, mobile):
    # GitHub columns start on Sunday. Leave the partial weeks at either end unpadded.
    start = days[0][0]
    sunday = start - timedelta(days=(start.weekday() + 1) % 7)
    columns = (days[-1][0] - sunday).days // 7 + 1
    width = 606.85 if mobile else 1054.7
    step = width / columns
    size = f"{step * 0.82:.1f}"
    group[:] = []
    for day, _, level in days:
        column, row = divmod((day - sunday).days, 7)
        x = column * step
        if day.day == 1:
            label = ET.SubElement(group, SVG + "text", {
                "x": f"{min(x, width - 20):.1f}", "y": "-13", "fill": "#a0b4cf",
                "font-family": "Arial, Helvetica, sans-serif", "font-size": "16" if mobile else "17",
                "font-weight": "400", "text-anchor": "start", "letter-spacing": "0",
            })
            label.text = day.strftime("%b")
            label.tail = "\n"
        cell = ET.SubElement(group, SVG + "rect", {
            "x": f"{x:.1f}", "y": f"{row * step:.1f}", "width": size, "height": size,
            "rx": "2" if mobile else "3", "fill": COLORS[level], "stroke": "none", "stroke-width": "1",
        })
        cell.tail = "\n"


def update_card(path, days, languages, stats, stamp, mobile):
    # The checked-in SVG supplies the layout, typography and static labels.
    root, elements = ET.XMLID(path.read_bytes())
    root.find(SVG + "title").text = f"GitHub activity through {stamp}"
    elements["as-of"].text = f"As of {stamp}"
    for key, value in stats.items():
        elements[key].text = str(value)
    draw_calendar(elements["calendar"], days, mobile)
    if mobile:
        counts = {name.lower(): languages[name] for name in ("Python", "JavaScript", "HTML")}
        counts["other"] = stats["repos"] - sum(counts.values())
        x = 32
        for key, count in counts.items():
            span = 604 * count / max(1, stats["repos"])
            bar = elements["bar-" + key]
            bar.set("x", f"{x:.1f}")
            bar.set("width", f"{max(0, span - 3):.1f}")
            x += span
    svg = ET.tostring(root, encoding="unicode").replace(" />", "/>")
    path.write_text(svg + "\n", encoding="utf-8")


def update(days, languages):
    stats = summarize(days, languages)
    stamp = days[-1][0].strftime("%d %b %Y").lstrip("0")
    alt = (f'GitHub activity as of {stamp}. Contributions: {stats["contributions"]}, '
           f'Active days: {stats["active-days"]}, Longest streak: {stats["streak"]}, '
           f'Best day: {stats["best-day"]}, Public repos: {stats["repos"]}')
    readme = Path("README.md")
    content, matches = re.subn(r'(<img src="\./assets/github-activity\.svg" [^>]*alt=")[^"]*"',
                               rf'\g<1>{alt}"', readme.read_text(encoding="utf-8"))
    if matches != 1:
        raise ValueError("Expected one GitHub activity image in README.md")
    update_card(Path("assets/github-activity.svg"), days, languages, stats, stamp, False)
    update_card(Path("assets/github-activity-mobile.svg"), days, languages, stats, stamp, True)
    readme.write_text(content, encoding="utf-8")
    print(alt)


if __name__ == "__main__":
    update(*fetch_activity())
