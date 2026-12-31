"""Draws the neofetch-style "about me" card as one animated, self-contained SVG.

    python card.py                 live GitHub stats                -> card.svg
    python card.py --narrow        same card stacked for phones     -> card.svg
    python card.py --demo          made-up numbers, for previews only

The portrait is a text file: the letters first, then (after a blank line) one
colour code per letter. Both halves can be edited by hand. Two are included,
portrait.txt and puppy.txt; pick one with PORTRAIT below.

Needs Pillow, because it borrows the pixel lettering from scene.py.
"""

import argparse
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import escape
from pathlib import Path

from scene import FONT, GITHUB_USER, ROOT, TZ, fetch, layer, optional, paths, text, text_width

# ---- Change these -----------------------------------------------------------
HOST = "aakash@genji"
PORTRAIT = "portrait.txt"
ABOUT = [
    ("Name", "Aakash Thakur"),
    ("Work", "Full stack developer, remote"),
    ("Studies", "Kathmandu University"),
    ("Location", "Dhulikhel, Nepal"),
    ("Focus", "Apps for actual problems (mine)"),
    ("Languages", "Python, Rust, Dart, JavaScript"),
    ("", "HTML, CSS, SQL"),  # no name: carries on from the row above
    ("Frameworks", "Flutter, Actix Web"),
    ("Databases", "PostgreSQL, MySQL"),
]
CONTACT = [
    ("LinkedIn", "aakash-thakur-3a1725282"),
    ("Kaggle", "genjii3435"),
    ("Instagram", "lowkey_aakash"),
    ("GitHub", GITHUB_USER),
]
# -----------------------------------------------------------------------------

DEMO = {"repos": 1234, "stars": 5678, "followers": 9999, "contributions": 12345, "joined": "2001-01-01T00:00:00Z"}

PANEL, FRAME, DOTS = "#10202a", "#2b2f3a", "#48606e"
MINT, YELLOW, GREEN, PALE = "#6fe3c4", "#ffd27a", "#36d673", "#d5e4ec"
TONES = {"f": "#74849b", "s": "#a3b0c3", "w": "#f6f4f1", "t": "#f0788a", "e": YELLOW, "g": "#ffffff",  # e and g are the puppy's eyes, which blink
       "a": "#4f6377", "b": "#768ba1", "c": "#a3b5c6", "h": "#d0dce5"}  # a, b, c, h, then w: dark to light
KEYCAPS = ("#58c4ab", GREEN, YELLOW, "#e0702f", "#d3383c", "#f0788a", "#6b4fa6", "#2f6fb8")  # all from the desk

COLS, CW, LINE = 41, 11.4, 25  # letters per row, letter width, row height
PAD, ART_W, GAP = 24, 304, 20.6  # 840 wide in all, like the README on a computer
INFO_W = COLS * CW
FONT["@"] = bytes.fromhex("3E415D555D510E")


# ---- GitHub numbers ---------------------------------------------------------
def stats_from_token():
    query = """query($u:String!){user(login:$u){createdAt followers{totalCount}
      repositories(ownerAffiliations:OWNER,privacy:PUBLIC,first:100,orderBy:{field:STARGAZERS,direction:DESC}){totalCount nodes{stargazerCount}}
      contributionsCollection{contributionCalendar{totalContributions}}}}"""
    user = json.loads(fetch(
        "https://api.github.com/graphql", json.dumps({"query": query, "variables": {"u": GITHUB_USER}}).encode(),
        {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"},
    ))["data"]["user"]
    return {
        "repos": user["repositories"]["totalCount"],
        "stars": sum(r["stargazerCount"] for r in user["repositories"]["nodes"]),
        "followers": user["followers"]["totalCount"],
        "contributions": user["contributionsCollection"]["contributionCalendar"]["totalContributions"],
        "joined": user["createdAt"],
    }


def public_profile():
    user = json.loads(fetch(f"https://api.github.com/users/{GITHUB_USER}"))
    return {"repos": user["public_repos"], "followers": user["followers"], "joined": user["created_at"]}


def public_stars():
    stars, page = 0, 1
    while True:
        repos = json.loads(fetch(f"https://api.github.com/users/{GITHUB_USER}/repos?per_page=100&page={page}"))
        stars += sum(r["stargazers_count"] for r in repos)
        if len(repos) < 100:
            return {"stars": stars}
        page += 1


def public_contributions():
    page = fetch(f"https://github.com/users/{GITHUB_USER}/contributions")
    found = re.search(r"([\d,]+)\s+contributions?\s+in the last year", page)
    return {"contributions": int(found[1].replace(",", ""))}


def load_stats():
    """Whatever GitHub will tell us. A number that cannot be loaded is simply not in here."""
    if os.environ.get("GITHUB_TOKEN"):
        return optional("GitHub stats", stats_from_token) or {}
    jobs = (("GitHub profile", public_profile), ("GitHub stars", public_stars), ("GitHub contributions", public_contributions))
    with ThreadPoolExecutor() as pool:  # together, because a refused request is retried for a while
        return {k: v for part in pool.map(lambda job: optional(*job), jobs) for k, v in (part or {}).items()}


def uptime(joined, now):
    then = datetime.fromisoformat(joined.replace("Z", "+00:00")).astimezone(TZ)
    months = (now.year - then.year) * 12 + now.month - then.month - (now.day < then.day)
    parts = [(months // 12, "year"), (months % 12, "month")]
    return ", ".join(f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in parts if n) or "less than a month"


def github_rows(stats, now):
    """Rows of one or two (name, value) pairs. Short ones pair up; missing ones close the gap."""
    joined = stats.get("joined")
    short = [("Repos", stats.get("repos")), ("Stars", stats.get("stars")),
             ("Followers", stats.get("followers")), ("Joined", joined and joined[:4])]
    short = [(k, f"{v:,}" if isinstance(v, int) else v) for k, v in short if v is not None]
    rows = [short[i : i + 2] for i in range(0, len(short), 2)]
    if "contributions" in stats:
        rows.append([("Contributions", f"{stats['contributions']:,} in the last year")])
    if joined:
        rows.append([("Uptime", uptime(joined, now))])
    return rows


# ---- Drawing ----------------------------------------------------------------
def pixels(s, x, y, k, colour):
    """Heading in the desk's own pixel lettering. Returns (svg, width)."""
    im, d = layer((text_width(s, k) + k, 9 * k))
    text(d, 0, 0, s, colour, k)
    return f'<g transform="translate({x:g} {y:g})" shape-rendering="crispEdges">{paths(im)}</g>', text_width(s, k)


def words(s, x, y, cls, room=INFO_W):
    """Text that is exactly as wide as we say, whatever font the viewer has."""
    wide = min(len(s) * CW, room)
    return f'<text class="{cls}" x="{x:.1f}" y="{y:g}" textLength="{wide:.1f}" lengthAdjust="spacingAndGlyphs">{escape(s)}</text>'


def pair(name, value, x, y, cols, cls):
    """name ........ value, over `cols` letters."""
    out = words(name, x, y, "k") if name else ""
    out += words(value, x + max(cols - len(value), len(name) + 1) * CW, y, cls, (cols - len(name) - 1) * CW)
    dots = cols - len(name) - len(value) - 2
    if name and dots > 0:
        out += f'<path class="d" d="M{x + (len(name) + 1.4) * CW:.1f} {y - 2:g}h{dots * CW - 6:.1f}"/>'
    return out


def draw_info(stats, now, x, y):
    """The right-hand side. Returns (svg, y of the last row)."""
    rows = []
    title, wide = pixels(HOST, x, y, 3, YELLOW)
    rows.append(f'{title}<path class="l" d="M{x + wide + 14:g} {y + 12}H{x + INFO_W:.1f}"/>')
    y += 24
    sections = [(None, [[r] for r in ABOUT], "v"), ("Contact", [[r] for r in CONTACT], "v"), ("On GitHub", github_rows(stats, now), "n")]
    for name, lines, cls in sections:
        if not lines:
            continue
        if name:
            title, wide = pixels(name, x, y + 20, 2, YELLOW)
            rows.append(f'{title}<path class="l" d="M{x + wide + 12:g} {y + 28}H{x + INFO_W:.1f}"/>')
            y += 38
        for line in lines:
            y += LINE
            half = (COLS - 3) // 2
            cols = [half, COLS - 3 - half] if len(line) == 2 else [COLS]
            rows.append("".join(pair(k, v, x + i * (half + 3) * CW, y, cols[i], cls) for i, (k, v) in enumerate(line)))
    return "".join(rows), y


def draw_portrait(x, y):
    """Returns (svg, height)."""
    letters, colours = (ROOT / PORTRAIT).read_text(encoding="utf-8").rstrip("\n").split("\n\n")
    letters, colours = letters.split("\n"), colours.split("\n")
    w = ART_W / max(map(len, letters))
    h = w * 1.85
    out, lids = [], []
    for j, (row, tint) in enumerate(zip(letters, colours)):
        for run in re.finditer(r"(\S)\1*", tint):
            a, b = run.span()
            out.append(f'<text class="{run[1]}" x="{a * w:.1f}" y="{(j + .8) * h:.1f}" textLength="{(b - a) * w:.1f}">{escape(row[a:b], quote=False)}</text>')
        lids += [f"M{eye.start() * w:.1f} {(j + .6) * h:.1f}h{3 * w:.1f}" for eye in re.finditer("[eg]+", tint)]
    tall = len(letters) * h
    return (
        f'<g transform="translate({x:g} {y:g})"><g font-size="{w / .58:.1f}" font-weight="700">{"".join(out)}</g>'
        + (f'<path class="lid" stroke="{TONES["s"]}" stroke-width="2" d="{"".join(lids)}"/>' if lids else "") + "</g>"
    ), tall


def build(stats, now, narrow=False):
    command = "$ neofetch"
    top = PAD + 6
    art_y = top + 32
    portrait, tall = draw_portrait(PAD if not narrow else PAD + (INFO_W - ART_W) / 2, art_y)
    if narrow:
        w = 2 * PAD + INFO_W
        info, last = draw_info(stats, now, PAD, art_y + tall + 28)
        end = last + 52
    else:
        w = 2 * PAD + ART_W + GAP + INFO_W
        info, last = draw_info(stats, now, PAD + ART_W + GAP, top - 6)
        end = max(last, art_y + tall + 60)
        slack = end - 46 - art_y - tall  # let the portrait sit in the middle of what is left
        portrait = f'<g transform="translate(0 {max(0, slack / 2):.0f})">{portrait}</g>'
    h = round(end + PAD - 4)
    w = round(w)

    # The last lines of the terminal: colour blocks, drawn as keys from the desk's keyboard, then the prompt
    caps_x = PAD + 3 * CW + 20 if narrow else PAD
    caps_y = end - 14 if narrow else end - 42
    caps = "".join(
        f'<rect x="{caps_x + i * 30:g}" y="{caps_y:g}" width="24" height="14" fill="{c}"/>'
        f'<path fill="#fff" opacity=".3" d="M{caps_x + i * 30:g} {caps_y:g}h24v3h-24z"/>' for i, c in enumerate(KEYCAPS)
    )
    label = "About Aakash Thakur: " + "; ".join(f"{k}: {v}" for k, v in ABOUT + CONTACT if k)
    label += "".join(f"; {k}: {v}" for row in github_rows(stats, now) for k, v in row)
    css = (
        'text{font-family:ui-monospace,SFMono-Regular,Menlo,"Cascadia Mono","DejaVu Sans Mono","Liberation Mono",Consolas,monospace;white-space:pre}'
        f".k{{fill:{MINT}}}.v{{fill:{PALE}}}.n{{fill:{GREEN}}}.d{{stroke:{DOTS};stroke-width:2;stroke-dasharray:2 {CW - 2:g}}}.l{{stroke:{DOTS};stroke-width:2}}"
        + "".join(f".{k}{{fill:{c}}}" for k, c in TONES.items())
        # Complete from the first frame, so a preview or a slow page never shows a blank card. Only these two move.
        + ".cur{animation:cur 1.2s step-end infinite}@keyframes cur{50%{opacity:0}}"
        ".lid{opacity:0;animation:lid 6.5s step-end 3s infinite}.e,.g{animation:eye 6.5s step-end 3s infinite}"
        "@keyframes lid{0%{opacity:1}2.5%{opacity:0}}@keyframes eye{0%{opacity:0}2.5%{opacity:1}}"
        "@media(prefers-reduced-motion:reduce){*{animation:none!important}}"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{escape(label)}">'
        f'<title>{escape(label)}</title><style>{css}</style>'
        f'<rect width="{w}" height="{h}" rx="12" fill="{FRAME}"/><rect x="6" y="6" width="{w - 12}" height="{h - 12}" rx="7" fill="{PANEL}"/>'
        f'<g font-size="19">{words("$", PAD, top + 9, "n")}{words(command[2:], PAD + 2 * CW, top + 9, "v")}'
        f'{portrait}{info}<g>{caps}{words("$", PAD, end, "n")}'
        f'<rect class="cur" x="{PAD + 2 * CW:g}" y="{end - 15:g}" width="{CW:g}" height="19" fill="{GREEN}"/></g></g></svg>'
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Draw the about-me card.")
    ap.add_argument("-o", "--out", default="card.svg")
    ap.add_argument("--narrow", action="store_true", help="portrait on top, for phone screens")
    ap.add_argument("--demo", action="store_true", help="made-up numbers instead of asking GitHub")
    a = ap.parse_args()
    stats = DEMO if a.demo else load_stats()
    svg = build(stats, datetime.now(TZ), a.narrow)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(svg, encoding="utf-8")
    print(f"{a.out}: {len(svg) // 1024} KB, {'DEMO numbers' if a.demo else stats or 'no GitHub numbers'}")
