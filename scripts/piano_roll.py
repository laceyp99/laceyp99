"""Render the last year of GitHub contributions as an animated piano-roll SVG.

Each weekday is a white key of one octave (Sunday = B at the top, Saturday = C at the bottom), each week is a beat, and consecutive
weeks at the same intensity on the same weekday merge into one longer note. A playhead
sweeps left to right; busier notes flash as it passes and their key lights up
for the note's length, as if it were being played.

Usage (stdlib only):
    GITHUB_TOKEN=... python scripts/piano_roll.py [login] [output.svg]
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from dataclasses import dataclass
from datetime import date

API_URL = "https://api.github.com/graphql"
QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date weekday contributionCount contributionLevel } }
      }
    }
  }
}
"""
LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}

# Layout, in SVG units.
WIDTH = 900
TOP = 38  # room for month labels
ROW_H = 26
KEYS_W = 52
GRID_X = KEYS_W + 8
GRID_W = WIDTH - GRID_X - 6
HEIGHT = TOP + ROW_H * 7 + 38
# Weekdays map to white keys B..C (top to bottom). Black keys sit on the line between
# two white keys, except E/F and B/C, so they are drawn at these row boundaries.
BLACK_KEY_BOUNDARIES = (1, 2, 3, 5, 6)
LOOP_SECONDS = 10
# Only notes at or above this level flash (and press their key) as the playhead passes. Levels are
# GitHub's quartiles of your own daily counts, so 3 means "your busier half of
# active days" and stays meaningful as your baseline rises.
FLASH_MIN_LEVEL = 3


@dataclass
class Note:
    row: int
    start: int  # week index
    length: int  # in weeks
    level: int  # 1..4, contribution quartile


def fetch_calendar(login: str, token: str) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        API_URL, data=body, headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    if "errors" in payload:
        raise SystemExit(f"GitHub API error: {payload['errors']}")
    return payload["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def build_notes(weeks: list[dict]) -> list[Note]:
    grid = [[0] * len(weeks) for _ in range(7)]
    for col, week in enumerate(weeks):
        for day in week["contributionDays"]:
            grid[day["weekday"]][col] = LEVELS[day["contributionLevel"]]

    notes: list[Note] = []
    for row, levels in enumerate(grid):
        col = 0
        while col < len(levels):
            if levels[col] == 0:
                col += 1
                continue
            start = col
            while col < len(levels) and levels[col] == levels[start]:
                col += 1
            notes.append(Note(row, start, col - start, levels[start]))
    return notes


def month_labels(weeks: list[dict]) -> list[tuple[int, str, int]]:
    """(week column, month name, contributions that month) for each month start."""
    totals: dict[tuple[int, int], int] = {}
    for week in weeks:
        for day in week["contributionDays"]:
            d = date.fromisoformat(day["date"])
            totals[(d.year, d.month)] = totals.get((d.year, d.month), 0) + day["contributionCount"]

    labels: list[tuple[int, str, int]] = []
    last_month = None
    for col, week in enumerate(weeks):
        first = date.fromisoformat(week["contributionDays"][0]["date"])
        if first.month != last_month:
            labels.append((col, first.strftime("%b"), totals[(first.year, first.month)]))
            last_month = first.month
    # Drop a label squeezed in at the very start (partial first month).
    if len(labels) > 1 and labels[1][0] - labels[0][0] < 3:
        labels.pop(0)
    return labels


def render(calendar: dict) -> str:
    weeks = calendar["weeks"]
    cw = GRID_W / len(weeks)
    notes = build_notes(weeks)
    played = [n for n in notes if n.level >= FLASH_MIN_LEVEL]
    # A key stays down for its note's length, so each distinct length needs its own
    # keyframes (CSS keyframe percentages can't be set per element).
    press_keyframes = " ".join(
        f"@keyframes press{length} {{ 0%, {length / len(weeks) * 100:.2f}% {{ opacity: 1; }} "
        f"{length / len(weeks) * 100 + 0.01:.2f}%, 100% {{ opacity: 0; }} }}"
        for length in sorted({n.length for n in played})
    )
    out: list[str] = []
    add = out.append

    add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}" '
        f'role="img" aria-label="{calendar["totalContributions"]} GitHub contributions in the last year, drawn as a piano roll">')
    add(f"""<style>
  .lane {{ stroke: #1e5631; opacity: .15; }}
  .wk {{ fill: #ffffff; stroke: #d0d7de; }}
  .bk {{ fill: #1f2328; }}
  .lbl {{ font: 14px ui-monospace, "Cascadia Code", Consolas, monospace; fill: #59636e; }}
  .cnt {{ font-weight: 700; fill: #1e5631; }}
  .l1 {{ fill: #9cc59f; }} .l2 {{ fill: #5a9a62; }} .l3 {{ fill: #2f7040; }} .l4 {{ fill: #1e5631; }}
  .n {{ stroke: #86efac; stroke-width: 0; animation: hit {LOOP_SECONDS}s linear infinite; }}
  @keyframes hit {{ 0% {{ stroke-width: 3px; }} 8%, 100% {{ stroke-width: 0; }} }}
  .press {{ fill: #f0883e; opacity: 0; animation: {LOOP_SECONDS}s linear infinite; }}
  {press_keyframes}
  .head {{ fill: #d1242f; animation: sweep {LOOP_SECONDS}s linear infinite; }}
  @keyframes sweep {{ from {{ transform: translateX(0); }} to {{ transform: translateX({GRID_W:.1f}px); }} }}
  @media (prefers-color-scheme: dark) {{
    .lane {{ opacity: .35; }}
    .wk {{ fill: #e6edf3; stroke: #0d1117; }}
    .bk {{ fill: #0d1117; stroke: #3d444d; }}
    .lbl {{ fill: #9198a1; }}
    .cnt {{ fill: #5cc47a; }}
    .l1 {{ fill: #1e5631; }} .l2 {{ fill: #2a7a44; }} .l3 {{ fill: #3a9d58; }} .l4 {{ fill: #5cc47a; }}
    .head {{ fill: #ff7b72; }}
  }}
  @media (prefers-reduced-motion: reduce) {{ .n, .press {{ animation: none; }} .head {{ display: none; }} }}
</style>""")

    # Keyboard and lanes: one lane per white key, separated by faint lines.
    for row in range(1, 7):
        y = TOP + row * ROW_H
        add(f'<line class="lane" x1="{GRID_X}" y1="{y}" x2="{GRID_X + GRID_W}" y2="{y}"/>')
    add(f'<rect class="wk" x="0.5" y="{TOP}" width="{KEYS_W}" height="{ROW_H * 7}" rx="2"/>')
    for row in range(1, 7):
        y = TOP + row * ROW_H
        add(f'<line x1="0.5" y1="{y}" x2="{KEYS_W}" y2="{y}" class="wk"/>')
    # Pressed-key overlays sit under the black keys.
    for note in played:
        delay = note.start / len(weeks) * LOOP_SECONDS
        add(f'<rect class="press" x="1" y="{TOP + note.row * ROW_H + 1}" width="{KEYS_W - 1}" '
            f'height="{ROW_H - 1}" style="animation-name:press{note.length};animation-delay:{delay:.2f}s"/>')
    bk_h = ROW_H * 0.6
    for boundary in BLACK_KEY_BOUNDARIES:
        y = TOP + boundary * ROW_H - bk_h / 2
        add(f'<rect class="bk" x="0.5" y="{y:.1f}" width="{KEYS_W * 0.6:.0f}" height="{bk_h:.1f}" rx="2"/>')

    for col, name, count in month_labels(weeks):
        add(f'<text class="lbl" x="{GRID_X + col * cw:.1f}" y="{TOP - 12}">{name} <tspan class="cnt">{count}</tspan></text>')

    for note in notes:
        x = GRID_X + note.start * cw + 1
        delay = note.start / len(weeks) * LOOP_SECONDS
        flash = "n " if note.level >= FLASH_MIN_LEVEL else ""
        add(f'<rect class="{flash}l{note.level}" x="{x:.1f}" y="{TOP + note.row * ROW_H + 2}" '
            f'width="{note.length * cw - 2:.1f}" height="{ROW_H - 4}" rx="3" style="animation-delay:{delay:.2f}s"/>')

    add(f'<rect class="head" x="{GRID_X}" y="{TOP - 4}" width="2" height="{ROW_H * 7 + 8}"/>')
    add(f'<text class="lbl" x="{GRID_X}" y="{HEIGHT - 10}">{calendar["totalContributions"]} contributions in the last year</text>')
    add("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    login = sys.argv[1] if len(sys.argv) > 1 else "laceyp99"
    output = sys.argv[2] if len(sys.argv) > 2 else "assets/piano-roll.svg"
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("Set GITHUB_TOKEN (locally: GITHUB_TOKEN=$(gh auth token)).")
    svg = render(fetch_calendar(login, token))
    with open(output, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
