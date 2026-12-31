"""Draws the desk scene for the profile README as one animated, self-contained SVG.

    python scene.py                             live time and weather  -> scene.svg
    python scene.py --time 18:05 --code 63      pretend it is 18:05 and raining

What is real: the clock, the weather, the haze over the mountains (air quality),
the keyboard lights (one key per day of GitHub activity, today at the bottom
right) and the puppy's bowl (fuller the more you did today).

Weather and air quality data by Open-Meteo.com, CC BY 4.0.

Everything is plain vector pixels (no embedded images, no scripts), because that
is all GitHub allows inside a README. Needs Pillow.
"""

import argparse
import json
import math
import os
import random
import re
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

# ---- Change these -----------------------------------------------------------
NAME = "GenJi"
GITHUB_USER = "fedupGenJi"
PLACE = "DHULIKHEL"
LAT, LON = 27.62, 85.55
TZ = timezone(timedelta(hours=5, minutes=45))  # Nepal, no daylight saving
WALLPAPER_COLOURS = 64  # more = smoother wallpaper, bigger file
WALLPAPER_DETAIL = 3  # most wallpaper pixels per room pixel; 3 keeps small writing readable
# -----------------------------------------------------------------------------

ROOT = Path(__file__).parent
W, H = 360, 220
WIN = (18, 16, 98, 74)  # window glass
SCREEN = (133, 42, 90, 56)  # laptop screen: x, y, width, height
CLOCK = (246, 32)
LAMP = (283, 77)


# ---- Small helpers ----------------------------------------------------------
def rgb(c):
    return tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) if isinstance(c, str) else tuple(c[:3])


def mix(a, b, t):
    a, b = rgb(a), rgb(b)
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def hexa(c):
    s = "%02x%02x%02x" % tuple(c[:3])
    return "#" + (s[::2] if s[0] == s[1] and s[2] == s[3] and s[4] == s[5] else s)


def layer(size=(W, H)):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def sprite(im, x, y, rows, pal):
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch in pal:
                im.putpixel((x + i, y + j), rgb(pal[ch]) + (255,))


def shade(im, shape, box, amount=0.6):
    """Darken what is already drawn under a shape (a contact shadow)."""
    mask = Image.new("L", im.size, 0)
    getattr(ImageDraw.Draw(mask), shape)(box, fill=255)
    px, m = im.load(), mask.load()
    for y in range(im.height):
        for x in range(im.width):
            if m[x, y] and px[x, y][3]:
                r, g, b, a = px[x, y]
                px[x, y] = (int(r * amount), int(g * amount), int(b * amount), a)


def paths(im):
    """Turn a pixel image into one SVG path per colour, merging runs along rows."""
    px, runs = im.load(), defaultdict(list)
    for y in range(im.height):
        x = 0
        while x < im.width:
            c = px[x, y]
            start = x
            while x < im.width and px[x, y] == c:
                x += 1
            if c[3]:
                runs[c].append((start, y, x - start))
    out = []
    for c, rs in runs.items():
        d, ox, oy = [], 0, 0
        for x, y, n in rs:
            dx, dy = x - ox, y - oy
            d.append(f"m{dx}{'' if dy < 0 else ' '}{dy}h{n}v1h-{n}z")
            ox, oy = x, y
        op = f' opacity="{c[3] / 255:.2g}"' if c[3] < 255 else ""
        out.append(f'<path fill="{hexa(c)}"{op} d="{"".join(d)}"/>')
    return "".join(out)


FONT = {k: bytes.fromhex(v) for k, v in (p.split(":") for p in """
A:7C1211127C B:7F49494936 C:3E41414122 D:7F4141413E E:7F49494941 F:7F09090901 G:3E41415173
H:7F0808087F I:417F41 J:2040413F01 K:7F08142241 L:7F40404040 M:7F021C027F N:7F0408107F
O:3E4141413E P:7F09090906 Q:3E4151215E R:7F09192946 S:2649494932 T:03017F0103 U:3F4040403F
V:1F2040201F W:3F4038403F X:6314081463 Y:0304780403 Z:6159494D43 0:3E5149453E 1:427F40
2:7249494946 3:2141494D33 4:1814127F10 5:2745454539 6:3C4A494931 7:4121110907 8:3649494936
9:464949291E .:6060 -:080808 °:020502 _:000000 ':0300 !:5F /:2010080402
a:2054545478 b:7F48444438 c:3844444420 d:384444487F e:3854545418 f:087E090102 g:0C5252523E
h:7F08040478 i:447D40 j:2040443D k:7F102844 l:417F40 m:7C04180478 n:7C08040478 o:3844444438
p:7C14141408 q:081414187C r:7C08040408 s:4854545420 t:043F444020 u:3C4040207C v:1C2040201C
w:3C4030403C x:4428102844 y:0C5050503C z:4464544C44""".split())}


def text_width(s, k=1):
    return sum(len(FONT.get(c, b"\0" * 3)) + 1 for c in s.replace(" ", "_")) * k - k


def text(d, x, y, s, fill, k=1):
    for ch in s.replace(" ", "_"):
        cols = FONT.get(ch, b"\0" * 3)
        for i, col in enumerate(cols):
            for j in range(7):
                if col >> j & 1:
                    d.rectangle((x + i * k, y + j * k, x + i * k + k - 1, y + j * k + k - 1), fill=fill)
        x += (len(cols) + 1) * k


# ---- Time and weather -------------------------------------------------------
def fetch(url, body=None, headers={}):
    request = urllib.request.Request(url, body, {"User-Agent": "profile-readme-scene", **headers})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.read().decode()
        except OSError:
            if attempt == 3:
                raise
            time.sleep(5 * 2**attempt)


def fetch_weather():
    """Needed for the picture: if this fails, the workflow keeps the last good one."""
    data = json.loads(fetch(
        f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
        "&current=temperature_2m,weather_code,cloud_cover&daily=sunrise,sunset"
        "&timezone=Asia%2FKathmandu&forecast_days=1"
    ))
    mins = lambda s: int(s[11:13]) * 60 + int(s[14:16])
    now, day = data["current"], data["daily"]
    return dict(
        code=now["weather_code"], temp=now["temperature_2m"], cover=now["cloud_cover"],
        sunrise=mins(day["sunrise"][0]), sunset=mins(day["sunset"][0]),
    )


def fetch_aqi():
    """US air quality index: 0-50 good, 151+ unhealthy."""
    return round(json.loads(fetch(
        f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={LAT}&longitude={LON}&current=us_aqi"
    ))["current"]["us_aqi"])


def fetch_activity():
    """GitHub's own 0-4 activity level for each day, oldest first, ending today."""
    token = os.environ.get("GITHUB_TOKEN")
    if not token:  # on your own computer: read the public calendar page
        page = fetch(f"https://github.com/users/{GITHUB_USER}/contributions")
        cells = [(re.search(r'data-date="([^"]+)"', c), re.search(r'data-level="(\d)"', c)) for c in re.findall(r"<td[^>]*>", page)]
        days = sorted((d[1], int(n[1])) for d, n in cells if d and n)
    else:
        query = "query($u:String!){user(login:$u){contributionsCollection{contributionCalendar{weeks{contributionDays{date contributionLevel}}}}}}"
        reply = json.loads(fetch(
            "https://api.github.com/graphql", json.dumps({"query": query, "variables": {"u": GITHUB_USER}}).encode(),
            {"Authorization": f"Bearer {token}"},
        ))
        weeks = reply["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
        scale = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]
        days = sorted((d["date"], scale.index(d["contributionLevel"])) for w in weeks for d in w["contributionDays"])
    if not days:
        raise ValueError("no days found")
    return [level for _, level in days]


def optional(what, get):
    """Extras must never stop the picture: without them the scene just looks plain."""
    try:
        return get()
    except Exception as error:
        print(f"::warning::{what} unavailable, drawing without it ({type(error).__name__}: {error})")


def describe(code, cover):
    """WMO weather code -> label, cloud amount 0-1, and what is falling."""
    table = [
        ((0,), "CLEAR", 0.0, None), ((1,), "MOSTLY CLEAR", 0.2, None),
        ((2,), "SOME CLOUD", 0.5, None), ((3,), "OVERCAST", 0.9, None),
        ((45, 48), "FOG", 0.8, "fog"), ((51, 53, 55, 56, 57), "DRIZZLE", 0.8, "drizzle"),
        ((61, 63, 65, 66, 67), "RAIN", 1.0, "rain"), ((71, 73, 75, 77, 85, 86), "SNOW", 0.9, "snow"),
        ((80, 81, 82), "SHOWERS", 0.8, "rain"), ((95, 96, 99), "STORM", 1.0, "storm"),
    ]
    for codes, label, cloud, fall in table:
        if code in codes:
            return label, cloud, fall
    return "CLOUDY", cover / 100, None


# sky top, sky middle, sky horizon, room light, snow, rock, hills
SKIES = {
    "night": ("#0b1030", "#141c46", "#26305e", (0.40, 0.44, 0.62), "#7f8dbd", "#2c365f", "#141b33"),
    "dawn": ("#2c3468", "#7a5a8c", "#e59a86", (0.66, 0.62, 0.76), "#e8b4b4", "#5a5282", "#2a3148"),
    "rise": ("#6d9bd0", "#f0c4a0", "#ffd98f", (0.94, 0.86, 0.80), "#ffe3c4", "#8a7f9c", "#48664f"),
    "day": ("#4f9fe0", "#83c3ee", "#c5e6f5", (1.0, 1.0, 1.0), "#ffffff", "#8fa6c4", "#4f8a50"),
    "set": ("#5a6fb0", "#f09a6c", "#ffc56b", (0.94, 0.80, 0.70), "#ffc49a", "#8a6a8c", "#46573f"),
    "dusk": ("#1f2756", "#5c447c", "#c46a72", (0.56, 0.52, 0.70), "#b58aa8", "#463f6c", "#1e2540"),
}


def sky_at(minute, sunrise, sunset):
    keys = [(sunrise - 70, "night"), (sunrise - 20, "dawn"), (sunrise + 15, "rise"), (sunrise + 80, "day"),
            (sunset - 80, "day"), (sunset - 8, "set"), (sunset + 25, "dusk"), (sunset + 70, "night")]
    if minute <= keys[0][0] or minute >= keys[-1][0]:
        return SKIES["night"]
    for (t0, a), (t1, b) in zip(keys, keys[1:]):
        if minute <= t1:
            t = (minute - t0) / (t1 - t0)
            a, b = SKIES[a], SKIES[b]
            return tuple(
                tuple(p + (q - p) * t for p, q in zip(x, y)) if i == 3 else mix(x, y, t)
                for i, (x, y) in enumerate(zip(a, b))
            )


def moon_phase(day):
    """0 = new, 0.5 = full."""
    return ((day - date(2000, 1, 6)).days % 29.530588) / 29.530588


# ---- Outside the window -----------------------------------------------------
def draw_outside(now, wx, sky, cloud, fall, haze):
    x0, y0, x1, y1 = WIN
    w, h = x1 - x0, y1 - y0
    minute = now.hour * 60 + now.minute
    dark = sum(sky[3]) / 3
    grey = mix("#1b2133", "#aab4c0", max(0, (dark - 0.45) / 0.55))
    g = cloud**2 * 0.75
    top, mid, low = (mix(c, grey, g) for c in sky[:3])
    snow, rock, hill = (mix(c, grey, g * 0.55) for c in sky[4:])
    smog = tuple(int(v * k) for v, k in zip(rgb("#cdbfa6"), sky[3]))
    top, mid, low = mix(top, smog, haze * 0.35), mix(mid, smog, haze * 0.6), mix(low, smog, haze * 0.8)
    hill = mix(hill, low, haze * 0.3)

    back, d = layer()
    bands = 14
    for i in range(bands):
        t = i / (bands - 1)
        c = mix(top, mid, t * 2) if t < 0.5 else mix(mid, low, t * 2 - 1)
        d.rectangle((x0, y0 + h * i // bands, x1, y1), fill=c)

    rnd = random.Random(7)
    twinkles = []
    sr, ss = wx["sunrise"], wx["sunset"]
    is_day = sr <= minute <= ss
    if dark < 0.6 and cloud < 0.85:
        for i in range(int(42 * (1 - cloud) * (1 - haze * 0.8))):
            x, y = rnd.randint(x0 + 1, x1 - 1), rnd.randint(y0 + 1, y0 + 34)
            if i % 4 == 0:
                twinkles.append((x, y))
            else:
                back.putpixel((x, y), mix(top, "#ffffff", rnd.choice((0.35, 0.6, 0.9))) + (255,))
    if cloud < 0.85:
        if is_day:  # f: how far across the sky, 0-1
            f = (minute - sr) / (ss - sr)
        else:
            f = ((minute - ss) % 1440) / (1440 - (ss - sr))
        cx, cy = round(x0 + 8 + f * (w - 16)), round(y0 + 34 - 25 * math.sin(math.pi * f))
        mid_x = (x0 + x1) // 2
        if abs(cx - mid_x) < 8:  # step out from behind the window bar
            cx = mid_x + (8 if cx >= mid_x else -8)
        if is_day:
            warm = mix("#ffb24d", "#fff3b0", min(1, math.sin(math.pi * f) * 2))
            for r, t in ((9, 0.18), (7, 0.4)):
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=mix(back.getpixel((cx, cy)), warm, t))
            d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=warm)
        else:
            p = moon_phase(now.date())
            halo = mix(back.getpixel((cx, cy)), "#cfd8ff", 0.13)
            d.ellipse((cx - 8, cy - 8, cx + 8, cy + 8), fill=halo)
            for yy in range(-5, 6):
                half = math.sqrt(max(0, 5.4**2 - yy * yy))
                for xx in range(-5, 6):
                    if abs(xx) > half:
                        continue
                    edge = half * math.cos(2 * math.pi * p)
                    lit = xx > edge if p < 0.5 else xx < -edge
                    c = "#f4efd6" if lit else mix(halo, "#8890b8", 0.25)
                    if lit and (xx, yy) in ((-1, -2), (0, -2), (2, 1), (-2, 2), (1, 3)):
                        c = "#d9d2b4"
                    back.putpixel((cx + xx, cy + yy), rgb(c) + (255,))

    # The Himalaya, then the terraced hills below town
    front, d = layer()
    peaks = [(0, 40), (7, 31), (12, 35), (20, 22), (26, 30), (31, 27), (39, 15), (47, 28), (53, 24),
             (60, 33), (66, 27), (73, 35), (80, 30)]
    ridge = {}
    for (ax, ay), (bx, by) in zip(peaks, peaks[1:]):
        for x in range(ax, bx + 1):
            ridge[x] = ay + (by - ay) * (x - ax) / (bx - ax) + (x * 7 % 3 == 0)
    hidden = 0.0 if fall is None else {"fog": 0.92, "storm": 0.8, "rain": 0.7}.get(fall, 0.5)
    hidden = max(hidden, haze * 0.9)
    for x, ry in ridge.items():
        ry = round(ry)
        nxt = ridge.get(x + 1, ry)
        for y in range(ry, 50):
            depth = y - ry
            lit = nxt < ry + 0.2
            line = 7 + (x * 5 % 7)
            c = snow if depth < line and (lit or depth < 3) else mix(snow, rock, 0.55) if depth < line else rock
            if depth >= line and (x + y) % 9 == 0:
                c = mix(rock, snow, 0.5)
            c = mix(c, low, min(1, hidden + 0.35 * max(0, (y - 28) / 22)))
            front.putpixel((x0 + x, y0 + y), c + (255,))
    for x in range(w + 1):
        y = round(44 + 3 * math.sin(x / 9) + 2 * math.sin(x / 4 + 1))
        d.line((x0 + x, y0 + y, x0 + x, y1), fill=mix(mix(hill, low, 0.35), low, hidden * 0.6))
    for x in range(w + 1):
        y = round(50 + 3 * math.sin(x / 13 + 2))
        d.line((x0 + x, y0 + y, x0 + x, y1), fill=hill)
        for k in (3, 6):
            if (x // 5) % 4 != 1:
                front.putpixel((x0 + x, min(y1, y0 + y + k)), mix(hill, "#c9d98a", 0.18) + (255,))
    lights = dark < 0.7
    for hx, hy, wall in ((10, 49, "#d98a6a"), (17, 51, "#e8d9b8"), (56, 48, "#e8d9b8"), (63, 50, "#c97a5c"), (70, 49, "#dcc49a")):
        c = tuple(int(v * k) for v, k in zip(rgb(wall), sky[3]))
        d.rectangle((x0 + hx, y0 + hy, x0 + hx + 4, y0 + hy + 3), fill=c)
        d.line((x0 + hx - 1, y0 + hy - 1, x0 + hx + 5, y0 + hy - 1), fill=mix(c, "#5a2f28", 0.6))
        d.point((x0 + hx + 1, y0 + hy + 1), fill="#ffd977" if lights else mix(c, "#333344", 0.6))
        d.point((x0 + hx + 3, y0 + hy + 1), fill="#ffc04d" if lights else mix(c, "#333344", 0.6))

    out = [paths(back)]
    for i, (x, y) in enumerate(twinkles):
        out.append(f'<rect class="tw" style="animation-delay:-{i * 0.7:.1f}s" x="{x}" y="{y}" width="1" height="1" fill="#fff"/>')

    # Clouds drift across and wrap around
    base = mix(mix(low, "#ffffff", 0.65 * dark + 0.05), grey, g)
    rnd = random.Random(3)
    for i in range(round(cloud * 9)):
        cw, im = rnd.randint(18, 32), None
        im, d = layer((cw, 10))
        d.rectangle((0, 6, cw - 1, 8), fill=base)
        d.rectangle((3, 3, cw - 6, 7), fill=base)
        d.rectangle((7, 1, cw - 11, 4), fill=mix(base, "#ffffff", 0.18 * dark))
        d.rectangle((2, 8, cw - 4, 9), fill=mix(base, top, 0.35))
        dur = rnd.randint(70, 130)
        y = y0 + rnd.randint(0, 24)
        rest = rnd.random()
        out.append(
            f'<g transform="translate({x0 - cw} {y})"><g class="cl" style="transform:translateX({int(rest * (w + cw))}px);'
            f'animation-duration:{dur}s;animation-delay:-{rest * dur:.0f}s">{paths(im)}</g></g>'
        )
    out.append(paths(front))

    if fall == "fog":
        for i, y in enumerate((26, 36, 45)):
            out.append(f'<rect class="fog" style="animation-delay:-{i * 5}s" x="{x0 - 20}" y="{y0 + y}" width="{w + 40}" height="{7 + i}" fill="{hexa(mix(low, "#ffffff", 0.3 * dark))}" opacity=".55"/>')
    if fall in ("rain", "drizzle", "storm", "snow"):
        n = {"drizzle": 16, "rain": 38, "storm": 54, "snow": 34}[fall]
        rnd, drops = random.Random(5), []
        for _ in range(n):
            x, y = rnd.randint(x0, x1), rnd.randint(0, h - 1)
            for yy in (y0 + y, y0 + y - h):
                drops.append(f"M{x}.5 {yy}v{1 if fall == 'snow' else 2 if fall == 'drizzle' else 4}")
        colour = "#ffffff" if fall == "snow" else hexa(mix("#5f7fc0", "#cfe4ff", dark))
        out.append(f'<g class="{"snow" if fall == "snow" else "rain"}"><path stroke="{colour}" opacity=".8" d="{"".join(drops)}"/></g>')
    if fall == "storm":
        out.append(f'<g class="bolt" opacity="0"><rect x="{x0}" y="{y0}" width="{w + 1}" height="{h + 1}" fill="#dfe6ff" opacity=".5"/>'
                   f'<path stroke="#fff" stroke-width="2" fill="none" d="M{x0 + 52} {y0}v9h-4v8h5v7h-5v8"/></g>')
    return "".join(out)


# ---- The room (one still picture, lit per pixel) ----------------------------
def desk_x(y, side):
    t = (y - 104) / 48
    return round(62 - 11 * t) if side < 0 else round(298 + 11 * t)


def draw_room(label, temp, aqi, activity):
    im, d = layer()
    glow, e = layer()  # things that give off light keep their own colour

    # Wall, skirting, floor
    d.rectangle((0, 0, W, 167), fill="#58c4ab")
    rnd = random.Random(2)
    for _ in range(150):
        x, y = rnd.randint(0, W - 3), rnd.randint(0, 160)
        d.line((x, y, x + rnd.randint(0, 2), y), fill=rnd.choice(("#52bca3", "#5fcab2")))
    d.rectangle((0, 162, W, 167), fill="#e6dcc8")
    d.line((0, 162, W, 162), fill="#f5eedd")
    d.rectangle((0, 168, W, H), fill="#8a5238")
    d.line((0, 168, W, 168), fill="#5f3626")
    for i, y in enumerate((176, 186, 198, 212)):
        d.line((0, y, W, y), fill="#73422d")
        prev = (168, 176, 186, 198)[i]
        for x in range((i * 47) % 70 - 20, W, 78):
            d.line((x, prev + 1, x, y), fill="#73422d")
            d.line((x + 12, (prev + y) // 2, x + 34, (prev + y) // 2), fill="#935b40")

    # Window
    x0, y0, x1, y1 = WIN
    d.rectangle((x0 - 5, y0 - 5, x1 + 5, y1 + 5), fill="#5d3825")
    d.rectangle((x0 - 4, y0 - 4, x1 + 4, y1 + 4), fill="#8a573a")
    d.rectangle((x0 - 1, y0 - 1, x1 + 1, y1 + 1), fill="#5d3825")
    d.rectangle((x0 - 9, y1 + 5, x1 + 9, y1 + 8), fill="#9c6646")
    d.line((x0 - 9, y1 + 8, x1 + 9, y1 + 8), fill="#5d3825")
    shade(im, "rectangle", (x0 - 7, y1 + 9, x1 + 7, y1 + 10), 0.85)
    d.rectangle((x0, y0, x1, y1), fill=(0, 0, 0, 0))
    mx = (x0 + x1) // 2
    d.rectangle((mx - 1, y0, mx + 1, y1), fill="#8a573a")
    d.line((mx + 1, y0, mx + 1, y1), fill="#5d3825")

    # Name sign
    tw = text_width(NAME, 2)
    sx = 178 - tw // 2
    shade(im, "rectangle", (sx - 6, 10, sx + tw + 7, 32), 0.8)
    d.rectangle((sx - 8, 8, sx + tw + 7, 30), fill="#4a2c20")
    d.rectangle((sx - 6, 10, sx + tw + 5, 28), fill="#f4e8d2")
    text(d, sx, 12, NAME, "#3a231b", 2)

    # Clock face
    cx, cy = CLOCK
    shade(im, "ellipse", (cx - 14, cy - 13, cx + 16, cy + 17), 0.8)
    d.ellipse((cx - 15, cy - 15, cx + 15, cy + 15), fill="#2b2f3a")
    d.ellipse((cx - 13, cy - 13, cx + 13, cy + 13), fill="#f6efdf")
    for k in range(12):
        a = math.radians(k * 30)
        d.point((round(cx + 11 * math.sin(a)), round(cy - 11 * math.cos(a))), fill="#2b2f3a" if k % 3 == 0 else "#a79f8e")

    # Weather panel
    rows = [PLACE, f"{round(temp)}°C", label]
    px, pw = 268, 82
    shade(im, "rectangle", (px + 2, 18, px + pw + 2, 50), 0.8)
    d.rectangle((px, 16, px + pw, 48), fill="#2b2f3a")
    e.rectangle((px + 2, 18, px + pw - 2, 46), fill="#10202a")
    for i, (s, c) in enumerate(zip(rows, ("#6fe3c4", "#ffd27a", "#9fc4d8"))):
        text(e, px + 5, 20 + i * 9, s, c)
    if aqi is not None:
        s = f"AQI {aqi}"
        c = next(c for limit, c in ((50, "#7fdc8a"), (100, "#f2d95c"), (150, "#ff9f4a"), (200, "#ff6b5e"), (9999, "#d58bff")) if aqi <= limit)
        text(e, px + pw - 4 - text_width(s), 29, s, c)

    # Desk: legs, apron, top
    shade(im, "polygon", [(58, 200), (302, 200), (312, 206), (48, 206)], 0.72)
    shade(im, "rectangle", (64, 168, 296, 176), 0.6)
    shade(im, "rectangle", (64, 172, 296, 199), 0.82)
    for lx in (56, 296):
        d.rectangle((lx, 158, lx + 8, 202), fill="#4a2c20")
        d.line((lx, 158, lx, 202), fill="#633d2c")
    d.rectangle((56, 156, 304, 169), fill="#4a2c20")
    d.line((56, 169, 304, 169), fill="#33201a")
    for a, b in ((69, 173), (187, 291)):
        d.rectangle((a, 159, b, 166), outline="#5d3a2a")
        d.line(((a + b) // 2 - 6, 162, (a + b) // 2 + 6, 162), fill="#b98a5a")
    d.polygon([(62, 104), (298, 104), (309, 152), (51, 152)], fill="#77492f")
    for i, y in enumerate((107, 111, 116, 121, 127, 134, 142, 148)):
        a = desk_x(y, -1) + (i * 37) % 30
        while a < desk_x(y, 1) - 30:
            d.line((a, y, a + 26, y), fill="#6b402a")
            a += 58
    d.line((62, 104, 298, 104), fill="#8d5a3c")
    d.rectangle((51, 152, 309, 156), fill="#5c3725")
    d.line((51, 152, 309, 152), fill="#96633f")

    # Deskmat: blossom, red sun, Fuji, red lettering
    mat, m = layer()
    m.polygon([(111, 113), (299, 113), (307, 150), (107, 150)], fill="#171b2b")
    m.ellipse((212, 114, 248, 143), fill="#d3262b")
    m.polygon([(208, 150), (218, 142), (230, 135), (240, 131), (246, 130), (250, 131), (262, 136), (278, 141),
               (287, 146), (294, 149), (294, 150)], fill="#93a7ae")
    m.polygon([(226, 150), (232, 144), (238, 148), (244, 143), (250, 149), (262, 144), (268, 148), (280, 145),
               (288, 149), (307, 150), (307, 151)], fill="#171b2b")
    for a, b in (((250, 135), (260, 139)), ((262, 139), (273, 143)), ((234, 136), (228, 140)), ((243, 133), (240, 139)), ((275, 143), (285, 145))):
        m.line((a, b), fill="#566a78")
    for fx, fy, c in ((112, 115, "#c9cede"), (110, 122, "#7d849c"), (116, 127, "#d9dcea"),
                      (109, 134, "#a4aabf"), (119, 136, "#7d849c"), (111, 143, "#d9dcea"), (121, 144, "#a4aabf")):
        sprite(mat, fx, fy, ["##.##", "##o##", ".ooo.", "##o##", "##.##"], {"#": c, "o": "#e8a9bb"})
    glyphs = ("##### #.#.# ##### #.#.# #####", ".###. #.#.# #.#.# #.#.# .#.#.", "##.## #..## ##... #.### #.#.#",
              "..#.. ##### ..#.. .#.#. #..##", "####. ..#.. .###. #...# .###.", ".###. .###. #.#.# ##### ..#.#")
    for i, gl in enumerate(glyphs):
        sprite(mat, 292 + i * 7 // 5, 115 + i * 6, gl.split(), {"#": "#c93a40"})
    m.line((111, 113, 299, 113), fill="#2b3148")
    m.line((107, 150, 307, 150), fill="#0d101b")
    im.alpha_composite(mat)

    # Laptop on its cooling stand
    shade(im, "polygon", [(119, 116), (237, 116), (241, 123), (115, 123)], 0.55)
    d.polygon([(127, 111), (229, 111), (234, 119), (122, 119)], fill="#22252d")
    d.rectangle((122, 118, 234, 121), fill="#16181e")
    d.line((122, 118, 234, 118), fill="#3a3f4b")
    for x in range(146, 212, 3):
        d.point((x, 120), fill="#343945")
    d.polygon([(131, 101), (225, 101), (229, 113), (127, 113)], fill="#2d313b")
    d.rectangle((127, 113, 229, 115), fill="#1c1f26")
    d.line((127, 113, 229, 113), fill="#454b59")
    for i, y in enumerate((103, 105, 107)):
        for x in range(136 - i, 219 + i, 3):
            d.line((x, y, x + 1, y), fill="#4c5364")
    d.polygon([(165, 109), (191, 109), (192, 112), (164, 112)], fill="#393e4a")
    d.rectangle((131, 110, 133, 111), fill="#2f7fd0")
    d.rectangle((135, 110, 138, 111), fill="#76b900")
    d.rectangle((213, 110, 223, 111), fill="#5b6273")
    sx, sy, sw, sh = SCREEN
    d.rectangle((sx - 3, sy - 3, sx + sw + 2, sy + sh + 3), fill="#15171d")
    d.line((sx - 3, sy - 3, sx + sw + 2, sy - 3), fill="#3a3f4b")
    d.point((sx + sw // 2, sy - 2), fill="#4c5364")
    e.point((sx + 6, 102), fill="#e06bff")

    # Keyboard: grey keys fading darker, green backlight, knob
    shade(im, "rectangle", (133, 124, 217, 142), 0.5)
    d.rectangle((132, 122, 216, 140), fill="#1b1d23")
    d.line((132, 122, 216, 122), fill="#3a3e48")
    keys = [(134 + c * 4, r) for c in range(19) for r in range(5) if not (r == 4 and 4 <= c <= 9)]
    days = dict(zip(keys[::-1], (activity or [])[::-1]))  # newest day on the last key
    for r in range(5):
        y = 124 + r * 3
        key = mix("#a9aca9", "#4d5254", r / 4)
        for x in [x for x, row in keys if row == r] + [210]:
            d.rectangle((x, y, x + 2, y + 1), fill=key)
            d.line((x, y, x + 2, y), fill=mix(key, "#ffffff", 0.18))
            if days.get((x, r)):
                lit = ("#1f7d47", "#28a85a", "#36d673", "#8dffb8")[days[x, r] - 1]
                e.rectangle((x, y, x + 2, y + 1), fill=lit)
        for x in range(137, 206, 4):
            if not (r == 4 and 149 <= x < 173):
                e.point((x, y + 1), fill="#1c6b40" if activity else "#36e07a")
    d.rectangle((150, 136, 172, 137), fill="#4d5254")  # space bar
    d.line((150, 136, 172, 136), fill="#6d7174")
    d.ellipse((209, 123, 213, 126), fill="#8d929c")
    d.point((210, 124), fill="#e2e6ee")

    # Wooden wrist rest with the car sticker
    shade(im, "rectangle", (130, 144, 217, 151), 0.6)
    d.rectangle((129, 142, 216, 150), fill="#b57a45")
    d.line((130, 141, 215, 141), fill="#cf965c")
    d.line((129, 150, 216, 150), fill="#7d4f2b")
    for a, b, y in ((150, 176, 144), (172, 204, 146), (160, 186, 148), (196, 213, 143)):
        d.line((a, y, b, y), fill="#96602f")
    d.rectangle((180, 147, 190, 148), fill="#7a3a26")
    sprite(im, 132, 142, ["....kk....", "...kwkr...", ".yyyyyyyy.", "yywyyyyyoo", "yyyyyyyyyo", ".kk....kk."],
           {"y": "#f2d04c", "k": "#26242a", "w": "#f3f0e6", "r": "#d3383c", "o": "#e08a3a"})

    # Mouse and its cable
    d.line([(229, 110), (240, 111), (247, 115), (246, 123), (249, 131)], fill="#3a3f4c")
    shade(im, "ellipse", (246, 132, 262, 149), 0.55)
    d.ellipse((244, 130, 257, 146), fill="#1d2029")
    d.arc((244, 130, 257, 146), 150, 300, fill="#434958")
    d.line((250, 132, 250, 136), fill="#6b7386")
    d.line((245, 138, 246, 142), fill="#363b48")
    e.rectangle((250, 140, 252, 142), fill="#5f86ff")
    e.point((252, 141), fill="#1d2029")
    e.point((251, 141), fill="#c9d6ff")

    # Water bottle
    shade(im, "ellipse", (244, 106, 268, 114), 0.6)
    d.rectangle((245, 85, 258, 111), fill="#1d9a5b")
    d.rectangle((246, 83, 257, 112), fill="#1d9a5b")
    d.rectangle((246, 91, 257, 111), fill="#128049")
    d.line((246, 91, 257, 91), fill="#4fd08e")
    d.line((247, 85, 247, 109), fill="#5fdc9c")
    d.line((257, 85, 257, 110), fill="#0c6238")
    d.line((247, 112, 256, 112), fill="#0c6238")
    sprite(im, 251, 100, [".##.", "#..#", "####", "#..#", "#..#"], {"#": "#e6f2ea"})
    d.rectangle((246, 75, 257, 82), fill="#173a30")
    d.line((246, 80, 257, 80), fill="#e3b341")
    d.line((246, 79, 257, 79), fill="#f0c95c")
    d.rectangle((248, 72, 254, 75), fill="#122c25")
    d.rectangle((252, 71, 257, 74), fill="#e3b341")
    d.line((252, 71, 257, 71), fill="#ffe08a")

    # White lamp
    shade(im, "ellipse", (267, 104, 297, 115), 0.6)
    d.ellipse((267, 104, 292, 113), fill="#c3c8cc")
    d.ellipse((267, 101, 292, 110), fill="#f2f3f1")
    d.ellipse((272, 104, 275, 106), outline="#b9bfc4")
    for y in range(79, 105):
        x = 283 + round(2.4 * math.sin((y - 79) / 26 * math.pi))
        d.line((x, y, x + 1, y), fill="#eef0ee")
        d.point((x + 2, y), fill="#b3babf")
    d.ellipse((269, 71, 297, 81), fill="#c3c8cc")
    d.ellipse((269, 68, 297, 78), fill="#f7f8f6")
    d.arc((269, 68, 297, 78), 180, 340, fill="#ffffff")

    # --- Left side: the decorations ---
    # Artificial grass plant: three spiky tufts in a square white pot
    shade(im, "ellipse", (70, 104, 88, 111), 0.6)
    d.rectangle((72, 98, 83, 108), fill="#ece9e2")
    d.rectangle((80, 98, 83, 108), fill="#c4c2bd")
    d.rectangle((71, 96, 84, 98), fill="#f7f5ef")
    d.line((73, 96, 82, 96), fill="#6b5a48")
    for cx, cy, size, blades in ((83, 88, 7, 26), (71, 89, 7, 26), (77, 81, 9, 32)):
        for y in range(cy - 12, cy + 12):
            for x in range(cx - 12, cx + 12):
                far = math.hypot(x - cx, y - cy)
                blade = int((math.atan2(y - cy, x - cx) / math.tau + 0.5) * blades)
                if far > size * (1.15 if blade % 2 else 0.8) - blade * 7 % 3 * 0.6:
                    continue
                light = far / size + (cy - y) / size * 0.45 + (0.22 if blade % 2 else -0.2)
                green = ("#1a4021", "#25602c", "#35803a", "#56a845", "#80c95e")[max(0, min(4, int(light * 3.4)))]
                im.putpixel((x, y), rgb(green) + (255,))

    # Blue camper lamp with its two astronauts
    shade(im, "ellipse", (86, 107, 116, 115), 0.6)
    d.line([(90, 97), (90, 81), (92, 79), (97, 79)], fill="#8fd8ec")
    d.line([(91, 97), (91, 82)], fill="#5fb4d0")
    d.rectangle((98, 84, 102, 89), fill="#79cbe4")
    d.line((97, 86, 97, 88), fill="#5fb4d0")
    d.ellipse((96, 75, 105, 84), fill="#8fd8ec")
    d.arc((96, 75, 105, 84), 0, 120, fill="#5fb4d0")
    d.rectangle((101, 78, 104, 81), fill="#cfeef5")
    d.rounded_rectangle((87, 95, 113, 110), 5, fill="#79cbe4")
    d.line((92, 95, 107, 95), fill="#b4e8f4")
    d.rectangle((92, 97, 100, 99), fill="#3f94b2")
    d.line((88, 106, 112, 106), fill="#5fb4d0")
    d.polygon([(103, 99), (109, 99), (112, 104), (103, 104)], fill="#2d5f80")
    d.rectangle((105, 101, 107, 104), fill="#f1f4f6")
    d.point((107, 101), fill="#1c2430")
    for x in (91, 105):
        d.ellipse((x, 107, x + 5, 112), fill="#5fb4d0")
        d.rectangle((x + 2, 109, x + 3, 110), fill="#d8f2f8")

    # Little yellow figure in the red cap
    shade(im, "ellipse", (60, 113, 75, 118), 0.6)
    sprite(im, 61, 102, ["kk.......kk", ".yk.rrr.ky.", "..yrrrrry..", "...wrrrw...", "..wwwwwww..", "..wwwrwww..",
                         "..yyyyyyy..", "..ykyyyky..", "..yryyyry.y", "...yyyyy.yy", "..yyyyyyyy.", "..yyoyoyy..", "...yy.yy..."],
           {"y": "#f4c930", "k": "#26242a", "r": "#d3383c", "w": "#f1f0ea", "o": "#d9a31f"})
    # Cow
    shade(im, "ellipse", (77, 119, 92, 125), 0.6)
    sprite(im, 77, 111, ["...wwkkww...", ".wwwwkkwwkw.", "wwkwwwwwwkkw", "wwwwwwwwwwww", "wwkwwwwkwwww", "wwwwwwwwwwkw",
                         ".pppppppwww.", "ppppppppwww.", "ppqpppqpwww.", "ppppppppww..", ".ppppppw...."],
           {"w": "#f2f3f3", "k": "#2c3038", "p": "#f3b395", "q": "#b9705a"})
    # Purple and orange octopuses
    sprite(im, 68, 115, ["..uuuu..", ".uuuuuu.", "uuvuuvuu", "uuuuuuuu", ".uuuuuu.", "uu.uu.uu"], {"u": "#6b4fa6", "v": "#2c2147"})
    shade(im, "rectangle", (59, 127, 71, 128), 0.6)
    sprite(im, 59, 119, ["...oooo....", "..ooaooo...", "..oaooao...", "..okooko...", ".oooooooo..", "oo.oo.oo.o.", "o..o..o..oo", ".oo..o..oo."],
           {"o": "#e0702f", "a": "#f4a261", "k": "#3a1d12"})
    # Red car
    shade(im, "rectangle", (92, 118, 108, 119), 0.6)
    sprite(im, 91, 112, ["....kkkkkk....", "...kgkkkgkk...", ".rrrrrrrrrrrr.", "rrhhhrrrrhhrrr", "rrrrrrrrrrrrrr", ".kk........kk."],
           {"r": "#9c1f30", "k": "#1f2027", "g": "#7f8ea0", "h": "#e0566a"})

    # Black wallet and earphones
    d.polygon([(114, 103), (127, 103), (124, 112), (111, 112)], fill="#2a2d35")
    d.line((111, 112, 124, 112), fill="#15171c")
    d.line((115, 104, 119, 104), fill="#5b6070")
    for box in ((88, 121, 101, 126), (90, 120, 103, 125), (89, 122, 100, 126)):
        d.ellipse(box, outline="#1c1e25")
    d.rectangle((94, 120, 96, 122), fill="#f2f3f3")
    d.line((102, 125, 106, 124), fill="#d9b45a")

    # Notebook and green pen
    shade(im, "polygon", [(58, 131), (104, 131), (105, 151), (55, 151)], 0.65)
    d.polygon([(59, 130), (102, 130), (102, 149), (55, 149)], fill="#2f6fb8")
    d.polygon([(60, 129), (102, 129), (101, 147), (57, 147)], fill="#f3f1ea")
    rnd = random.Random(4)
    for i, y in enumerate(range(132, 146, 3)):
        a = 61 - i // 2
        d.line((a, y, a + rnd.randint(9, 15), y), fill="#98a2b8")
        d.line((84, y, 84 + rnd.randint(7, 13), y), fill="#98a2b8")
    for i, y in enumerate(range(130, 148, 2)):
        d.line((79 - i // 5, y, 82 - i // 5, y), fill="#33363f")
    d.line((85, 134, 97, 143), fill="#5a9a1f")
    d.line((85, 133, 97, 142), fill="#8fd036")
    d.point((98, 144), fill="#33363f")

    # Puppy's bowl
    shade(im, "ellipse", (325, 207, 349, 213), 0.7)
    d.polygon([(327, 203), (345, 203), (348, 210), (324, 210)], fill="#d8574a")
    d.ellipse((327, 201, 345, 205), fill="#a83f36")
    d.ellipse((329, 201, 343, 204), fill="#6e2a25")
    full = activity[-1] if activity else 2  # today's level, 0 = still empty
    if full:
        inset = max(0, 3 - full)
        d.ellipse((329 + inset, 203 - full, 343 - inset, 204), fill="#7a4a2b")
        for i in range(full * 3):
            d.point((331 + inset + i * 5 % (12 - inset * 2), 203 - i % full), fill=("#a86d42", "#5c351d")[i % 2])
    d.line((325, 209, 347, 209), fill="#a83f36")
    d.rectangle((334, 206, 338, 207), fill="#f4e8d2")
    return im, glow


def light_room(im, glow, ambient, lamp_on, screen_colour, day):
    """Room light + lamp pool + laptop glow + daylight from the window, in flat steps."""
    px = im.load()
    dim = max(0, 1 - sum(ambient) / 3)
    for y in range(H):
        for x in range(W):
            r, g, b, a = px[x, y]
            if not a:
                continue
            k = list(ambient)
            if lamp_on:
                far = math.hypot(x - LAMP[0], (y - LAMP[1] - 12) * 1.15)
                v = max(0, 1 - far / 135)
                v *= min(1, max(0.3, 0.3 + (y - 52) / 34))  # the shade throws light down
                if y > (156 if 51 <= x <= 309 else 167):
                    v *= 0.45  # and the desk top blocks most of it
                v = round(v**1.6 * 10) / 10
                k = [k[0] + v * 0.75, k[1] + v * 0.6, k[2] + v * 0.3]
                warm = v * (r + g + b) / 765  # pale surfaces pick up the lamp's colour
                r, g, b = r + 95 * warm, g + 40 * warm, b + 8 * warm
            if y > 99:
                v = max(0, 1 - math.hypot((x - 178) / 1.5, y - 104) / 52)
                v = round(v * 5) / 5 * dim * 0.9
                k = [c + v * s / 255 for c, s in zip(k, screen_colour)]
            if day > 0:
                v = round(max(0, 1 - math.hypot(x - 58, y - 45) / 190) * 6) / 6 * 0.14 * day
                k = [k[0] + v, k[1] + v * 0.95, k[2] + v * 0.8]
            px[x, y] = tuple(min(255, int(c * f / 3 + 0.5) * 3) for c, f in zip((r, g, b), k)) + (a,)
    im.alpha_composite(glow)
    if lamp_on:
        d = ImageDraw.Draw(im)
        d.arc((269, 71, 297, 81), 10, 170, fill="#ffd98a")
        d.arc((270, 70, 296, 80), 15, 165, fill="#fff2c4")
    return im


# ---- Laptop wallpaper -------------------------------------------------------
def load_wallpaper(today):
    """Any image in wallpaper/ wins over default.png. Several take turns, one a day."""
    kinds = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
    files = sorted(p for p in (ROOT / "wallpaper").iterdir() if p.suffix.lower() in kinds)
    mine = [p for p in files if p.stem != "default"] or files
    pic = Image.open(mine[today.toordinal() % len(mine)])
    pic = ImageOps.exif_transpose(pic).convert("RGB")
    detail = max(1, min(WALLPAPER_DETAIL, pic.width // SCREEN[2]))  # never stretch a small picture
    size = (SCREEN[2] * detail, SCREEN[3] * detail)
    pic = ImageOps.fit(pic, size, Image.Resampling.LANCZOS)
    average = pic.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    pic = pic.quantize(WALLPAPER_COLOURS, method=Image.Quantize.MAXCOVERAGE, dither=Image.Dither.NONE).convert("RGBA")
    return pic, average


# ---- Puppy ------------------------------------------------------------------
FUR, SHEEN, FAR, EAR = "#2f313b", "#4a4d5a", "#22242c", "#4a3a36"
WHITE, SHADE, DARK = "#f6f4f1", "#c3c2c9", "#101116"


def outline(im):
    px, out = im.load(), im.copy()
    o = out.load()
    for y in range(im.height):
        for x in range(im.width):
            if not px[x, y][3] and any(
                0 <= x + i < im.width and 0 <= y + j < im.height and px[x + i, y + j][3]
                for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1))
            ):
                o[x, y] = rgb(DARK) + (255,)
    return out


def head(d, x, y, eye="open"):
    """Puppy head facing right; x, y is its top-left corner (13 x 11)."""
    d.rounded_rectangle((x, y, x + 9, y + 9), 3, fill=FUR)
    d.rectangle((x + 6, y + 5, x + 12, y + 8), fill=FUR)
    d.line((x + 4, y, x + 7, y), fill=SHEEN)
    d.line([(x + 9, y + 3), (x + 9, y + 4), (x + 11, y + 4)], fill=WHITE)  # blaze
    d.line((x + 8, y + 5, x + 10, y + 5), fill=WHITE)
    d.line((x + 7, y + 9, x + 11, y + 9), fill=WHITE)  # lip and chin
    d.line((x + 9, y + 8, x + 12, y + 8), fill=WHITE)
    d.line((x + 7, y + 7, x + 10, y + 7), fill=SHEEN)
    d.rectangle((x + 11, y + 5, x + 12, y + 6), fill="#0b0b0f")
    d.point((x + 11, y + 5), fill="#6a6d7a")
    if eye == "open":
        d.rectangle((x + 6, y + 2, x + 7, y + 4), fill="#7d4e30")
        d.point((x + 7, y + 2), fill="#ffffff")
    else:
        d.line((x + 5, y + 4, x + 7, y + 4), fill="#8b8e9c")
    d.rounded_rectangle((x - 1, y + 1, x + 2, y + 8), 1, fill=EAR)
    d.line((x + 3, y + 1, x + 3, y + 7), fill=FAR)


SIZE = (34, 26)


def puppy_walk(p):
    im, d = layer(SIZE)
    up = p % 2
    reach, lift = (3, 0, -3, 0), (0, 0, 0, 2)
    for x, q, near, front in ((18, p + 2, 0, 1), (8, p, 0, 0), (6, p + 2, 1, 0), (20, p, 1, 1)):
        q %= 4
        foot = 23 - lift[q]
        paw = WHITE if near else SHADE
        d.line((x, 17, x + reach[q], foot), fill=paw if front else FUR if near else FAR, width=3)
        d.rectangle((x + reach[q] - 1, foot - 1, x + reach[q] + 1, foot), fill=paw)
    d.line((5, 13 - up, 2, 8 - up + p % 2), fill=FUR, width=2)
    d.point((2, 7), fill=WHITE)
    d.rounded_rectangle((4, 12 - up, 22, 19 - up), 3, fill=FUR)
    d.line((7, 12 - up, 15, 12 - up), fill=SHEEN)
    d.polygon([(18, 11 - up), (22, 11 - up), (22, 19 - up), (17, 19 - up), (16, 17 - up)], fill=WHITE)
    d.line((9, 19 - up, 16, 19 - up), fill=SHADE)
    head(d, 17, 2 - up)
    return outline(im)


def puppy_sit(wag, tongue=True):
    im, d = layer(SIZE)
    d.line((7, 22, 2, 21 if wag else 17), fill=FUR, width=2)
    d.point((2, 21 if wag else 17), fill=WHITE)
    d.polygon([(7, 23), (6, 18), (10, 13), (15, 11), (21, 11), (21, 20), (18, 23)], fill=FUR)
    d.arc((6, 15, 14, 24), 180, 330, fill=SHEEN)
    d.rectangle((10, 22, 15, 23), fill=WHITE)
    d.polygon([(16, 11), (22, 11), (22, 23), (18, 23), (18, 18), (15, 14)], fill=WHITE)
    d.line((20, 18, 20, 23), fill=SHADE)
    head(d, 14, 1)
    if tongue:
        d.rectangle((22, 11, 23, 12), fill="#f0788a")
    return outline(im)


def puppy_sniff(dip):
    im, d = layer(SIZE)
    for x, near, front in ((17, 0, 1), (8, 0, 0), (19, 1, 1), (6, 1, 0)):
        paw = WHITE if near else SHADE
        d.rectangle((x - 1, 17, x + 1, 23), fill=paw if front else FUR if near else FAR)
        d.rectangle((x - 1, 22, x + 1, 23), fill=paw)
    d.line((5, 13, 2 if dip else 4, 7), fill=FUR, width=2)
    d.point((2 if dip else 4, 7), fill=WHITE)
    d.rounded_rectangle((4, 12, 21, 19), 3, fill=FUR)
    d.line((7, 12, 14, 12), fill=SHEEN)
    d.polygon([(16, 13), (21, 13), (21, 19), (16, 19), (15, 17)], fill=WHITE)
    head(d, 18, 10 + dip)
    return outline(im)


def puppy_nap(breath):
    im, d = layer(SIZE)
    d.line((5, 22, 1, 20), fill=FUR, width=2)
    d.point((1, 20), fill=WHITE)
    d.rounded_rectangle((4, 15 - breath, 21, 23), 4, fill=FUR)
    d.line((8, 15 - breath, 15, 15 - breath), fill=SHEEN)
    d.rectangle((8, 22, 12, 23), fill=WHITE)
    d.polygon([(16, 17), (20, 17), (31, 21), (31, 23), (15, 23)], fill=WHITE)
    d.line((21, 23, 31, 23), fill=SHADE)
    head(d, 18, 12, "shut")
    return outline(im)


def draw_puppy(ambient, lamp_on, sleepy):
    """Returns (svg, css). He walks between stops, pausing to sit, sniff and nap."""
    lift = 0.26 if lamp_on else 0
    tint = [min(1, c + lift) for c in ambient]

    def art(im):
        px = im.load()
        for y in range(im.height):
            for x in range(im.width):
                r, g, b, a = px[x, y]
                px[x, y] = (int(r * tint[0]), int(g * tint[1]), int(b * tint[2]), a)
        return paths(im)

    def flip(name, frames):
        n = len(frames)
        return f'<g class="{name}">' + "".join(
            f'<g class="f{n}" style="animation-delay:{i * 0.6 / n - 0.6:.2f}s{"" if i == 0 else ";opacity:0"}">{art(f)}</g>'
            for i, f in enumerate(frames)
        ) + "</g>"

    # (go to x, then do this, for so many seconds)
    stops = [(120, "sit", 5), (296, "sniff", 6), (206, "sit", 4), (60, "nap", 24 if sleepy else 9), (14, "sit", 3)]
    speed, t, x = 17, 0.0, 14
    track, face, poses = [], [], []
    for to, pose, secs in stops:
        face.append((t, 1 if to >= x else -1))
        poses.append((t, "walk"))
        track.append((t, x, abs(to - x)))
        t += abs(to - x) / speed
        poses.append((t, pose))
        track.append((t, to, 1))
        t += secs
        x = to
    total = t
    pc = lambda s: f"{s / total * 100:.3f}%"
    css = "@keyframes roam{" + "".join(f"{pc(s)}{{transform:translateX({x}px);animation-timing-function:steps({n})}}" for s, x, n in track)
    css += f"to{{transform:translateX({x}px)}}}}"
    css += "@keyframes face{" + "".join(f"{pc(s)}{{transform:scaleX({f})}}" for s, f in face) + f"to{{transform:scaleX({face[0][1]})}}}}"
    for name in ("walk", "sit", "sniff", "nap"):
        css += f"@keyframes {name}{{" + "".join(f"{pc(s)}{{opacity:{int(p == name)}}}" for s, p in poses) + f"to{{opacity:{int(name == 'walk')}}}}}"
        css += f".{name}{{opacity:{int(name == 'sit')};animation:{name} {total:.2f}s step-end infinite}}"
    css += (
        f".roam{{transform:translateX(120px);animation:roam {total:.2f}s linear infinite}}"
        f".face{{transform-origin:17px 0;animation:face {total:.2f}s step-end infinite}}"
        ".f4{animation:f4 .6s step-end infinite}.f2{animation:f2 .6s step-end infinite}.nap .f2{animation-duration:2.4s}"
        "@keyframes f4{0%{opacity:1}25%{opacity:0}}@keyframes f2{0%{opacity:1}50%{opacity:0}}"
        ".z{animation:z 3s linear infinite}@keyframes z{0%{opacity:0;transform:translate(0,4px)}30%{opacity:.9}100%{opacity:0;transform:translate(5px,-9px)}}"
    )
    zed, d = layer((14, 7))
    text(d, 0, 0, "Z", mix("#8fb0d8", "#ffffff", 0.4))
    zed = ImageOps.mirror(zed.crop((0, 0, 5, 7)))  # he naps facing left, which flips it back
    zs = "".join(f'<g transform="translate({26 + i * 4} {1 - i * 5})"><g class="z" style="animation-delay:-{i * 1.5}s">{paths(zed)}</g></g>' for i in range(2))
    nap = flip("nap", [puppy_nap(0), puppy_nap(1)]).removesuffix("</g>") + zs + "</g>"
    svg = (
        f'<g transform="translate(0 190)"><g class="roam"><path stroke="#000" opacity=".25" stroke-width="2" d="M5 24.5h22"/>'
        f'<g class="face">{flip("walk", [puppy_walk(i) for i in range(4)])}{flip("sit", [puppy_sit(0), puppy_sit(1)])}'
        f'{flip("sniff", [puppy_sniff(0), puppy_sniff(1)])}{nap}</g></g></g>'
    )
    return svg, css


# ---- Put it together --------------------------------------------------------
def build(now, wx, aqi=None, activity=None):
    label, cloud, fall = describe(wx["code"], wx["cover"])
    minute = now.hour * 60 + now.minute
    sky = sky_at(minute, wx["sunrise"], wx["sunset"])
    gloom = 1 - 0.2 * cloud
    ambient = tuple(c * gloom for c in sky[3])
    lamp_on = sum(ambient) / 3 < 0.74
    day = max(0, (sum(sky[3]) / 3 - 0.7) / 0.3) * (1 - cloud * 0.8)

    haze = min(1, max(0, ((aqi or 0) - 50) / 200))
    pic, average = load_wallpaper(now.date())
    room = light_room(*draw_room(label, wx["temp"], aqi, activity), ambient, lamp_on, average, day)
    outside = draw_outside(now, wx, sky, cloud, fall, haze)
    dog, dog_css = draw_puppy(ambient, lamp_on, sleepy=now.hour >= 22 or now.hour < 6)

    x0, y0, x1, y1 = WIN
    sx, sy, sw, sh = SCREEN
    cx, cy = CLOCK
    ha, ma, sa = (now.hour % 12 + now.minute / 60) * 30, (now.minute + now.second / 60) * 6, now.second * 6
    ink = hexa(tuple(int(v * min(1, k + 0.15)) for v, k in zip(rgb("#2b2f3a"), ambient)))

    def hand(cls, angle, secs, length, width, colour, timing="linear"):
        css = (f".{cls}{{transform-origin:{cx + .5}px {cy + .5}px;transform:rotate({angle:.1f}deg);animation:{cls} {secs}s {timing} infinite}}"
               f"@keyframes {cls}{{from{{transform:rotate({angle:.1f}deg)}}to{{transform:rotate({angle + 360:.1f}deg)}}}}")
        return css, f'<path class="{cls}" stroke="{colour}" stroke-width="{width}" shape-rendering="auto" d="M{cx + .5} {cy + 2}V{cy - length}"/>'

    hands = [hand("hh", ha, 43200, 6, 2, ink), hand("mh", ma, 3600, 10, 1.4, ink), hand("sh", sa, 60, 10, 0.6, "#d3383c", "steps(60)")]
    css = "".join(h[0] for h in hands) + dog_css + (
        f".cl{{animation:cl linear infinite}}@keyframes cl{{from{{transform:translateX(0)}}to{{transform:translateX({x1 - x0 + 34}px)}}}}"
        ".tw{animation:tw 4s ease-in-out infinite}@keyframes tw{50%{opacity:.15}}"
        f".rain{{animation:fall .55s linear infinite}}.snow{{animation:fall 7s linear infinite}}@keyframes fall{{to{{transform:translateY({y1 - y0}px)}}}}"
        ".fog{animation:fog 16s ease-in-out infinite alternate}@keyframes fog{from{transform:translateX(-14px)}to{transform:translateX(14px)}}"
        ".bolt{animation:bolt 9s step-end infinite}@keyframes bolt{0%{opacity:0}62%{opacity:1}63%{opacity:0}64.5%{opacity:.8}65.5%{opacity:0}}"
        ".kb{animation:kb 5s ease-in-out infinite}@keyframes kb{50%{opacity:.45}}"
        "@media(prefers-reduced-motion:reduce){*{animation:none!important}.z{opacity:0}}"
    )
    title = f"{NAME}'s desk in {PLACE.title()}: {now:%H:%M}, {round(wx['temp'])}°C, {label.lower()}"
    if aqi is not None:
        title += f", air quality index {aqi}"
    glare = f'<path fill="#fff" opacity=".07" d="M{sx + 52} {sy}h22l-30 {sh}h-22z"/>'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W * 4}" height="{H * 4}" role="img" aria-label="{title}">'
        f"<title>{title}</title><style>{css}</style>"
        f'<clipPath id="r"><rect width="{W}" height="{H}" rx="5"/></clipPath>'
        f'<clipPath id="w"><rect x="{x0}" y="{y0}" width="{x1 - x0 + 1}" height="{y1 - y0 + 1}"/></clipPath>'
        f'<g clip-path="url(#r)" shape-rendering="crispEdges"><g clip-path="url(#w)">{outside}</g>{paths(room)}'
        f'<g transform="translate({sx} {sy}) scale({sw / pic.width:.4f})">{paths(pic)}</g>{glare}'
        f'<rect class="kb" x="250" y="140" width="3" height="3" fill="#8fb0ff" opacity=".5"/>'
        f'{"".join(h[1] for h in hands)}{dog}</g></svg>'
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Draw the desk scene.")
    ap.add_argument("-o", "--out", default="scene.svg")
    ap.add_argument("--time", help="pretend time, HH:MM (skips the weather service)")
    ap.add_argument("--code", type=int, default=0, help="pretend WMO weather code, used with --time")
    ap.add_argument("--temp", type=float, default=15, help="pretend temperature, used with --time")
    ap.add_argument("--aqi", type=int, default=40, help="pretend air quality index, used with --time")
    ap.add_argument("--today", type=int, default=2, choices=range(5), help="pretend activity today, used with --time")
    a = ap.parse_args()
    now = datetime.now(TZ)
    if a.time:
        hh, mm = map(int, a.time.split(":"))
        now = now.replace(hour=hh, minute=mm, second=0)
        wx = dict(code=a.code, temp=a.temp, cover=50, sunrise=6 * 60 + 10, sunset=18 * 60 + 5)
        rnd = random.Random(8)
        aqi, activity = a.aqi, [rnd.choice((0, 0, 0, 1, 1, 2, 3, 4)) for _ in range(99)] + [a.today]
    else:
        wx = fetch_weather()
        aqi, activity = optional("Air quality", fetch_aqi), optional("GitHub activity", fetch_activity)
    svg = build(now, wx, aqi, activity)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(svg, encoding="utf-8")
    print(f"{a.out}: {len(svg) // 1024} KB, {now:%H:%M}, weather code {wx['code']}, AQI {aqi}, today's activity {activity[-1] if activity else None}")
