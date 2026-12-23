"""Turns the library into the web version's data files: titles.json, vibes.js and the posters it uses.

Usage: build_web.py POSTER_SOURCE_DIR OUTPUT_DIR
"""
import html, json, os, re, shutil, sys

sys.dont_write_bytecode = True
from build_library import CATALOG, OUT, ROOT

src, out = sys.argv[1:3]
def unescape(v):  # OMDb sends some names with HTML entities
    if isinstance(v, str):
        return html.unescape(v)
    if isinstance(v, list):
        return [unescape(x) for x in v]
    return {k: unescape(x) for k, x in v.items()} if isinstance(v, dict) else v


lib = unescape(json.load(open(OUT, encoding="utf-8")))
have = {i: t for i, t in lib["titles"].items() if t["rating"] and os.path.exists(f"{src}/{i}.jpg")}
rows = []
for i, t in have.items():
    sim = [[x["id"], x["why"]] for x in lib["links"].get(i, []) if x["id"] in have]
    director = ", ".join(t["director"].split(", ")[:2])
    rows.append({**{k: t[k] for k in ("id", "title", "year", "type", "rating", "genres", "cast", "plot")}, "director": director,
                 "runtime": t["runtime"], "themes": t.get("themes", []), "keywords": t.get("keywords", []), "sim": sim})
os.makedirs(f"{out}/posters", exist_ok=True)
with open(f"{out}/titles.json", "w", encoding="utf-8") as f:
    f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
for i in have:
    shutil.copy(f"{src}/{i}.jpg", f"{out}/posters/{i}.jpg")

# The vibes come from the app's catalog, so both versions offer the same ones.
kotlin = open(CATALOG, encoding="utf-8").read()
kotlin = kotlin[:kotlin.index('theme("space") {')]
vibes = []
strings = lambda s: re.findall(r'"([^"]+)"', s)
for block in kotlin.split("ThemeVibe(")[1:]:
    s = strings(block)
    if len(s) < 5 or "ColorProfile(0x" not in block:
        continue
    colors = ["#" + c.lower() for c in re.findall(r"0xFF(\w{6})", block)]
    head, _, rule_text = block.partition("ThemeRule(")
    v = dict(id=s[0], name=s[1], mood=s[2], emoji=s[3], text=s[4], colors=colors, seeds=strings(head)[5:])
    if rule_text:
        rule = {}
        for name in ("genres", "keywords"):
            if m := re.search(name + r" = listOf\(([^)]*)\)", rule_text):
                rule[name] = strings(m[1])
        for name, key in (("minYear", "min"), ("maxYear", "max"), ("minRating", "rating")):
            if m := re.search(name + r" = ([\d.]+)", rule_text):
                rule[key] = float(m[1]) if "." in m[1] else int(m[1])
        if "MediaType.SERIES" in rule_text:
            rule["type"] = "series"
        v["rule"] = rule
    vibes.append(v)
emoji = dict(re.findall(r'"([\w-]+)" to "([^"]+)"', open(os.path.join(os.path.dirname(CATALOG), "GenreVibes.kt"), encoding="utf-8").read()))
with open(f"{out}/vibes.js", "w", encoding="utf-8") as f:
    f.write("const VIBES = [\n" + ",\n".join("  " + json.dumps(v, ensure_ascii=False) for v in vibes) + "\n];\n")
    f.write("const GENRE_EMOJI = " + json.dumps(emoji, ensure_ascii=False) + ";\n")
    f.write("// A vibe for a genre the viewer filters on that no built-in vibe covers.\n")
    f.write("const genreVibe = g => ({ id: 'genre:' + g, name: g, mood: 'Your filter', emoji: GENRE_EMOJI[g] || '🎬', "
            "text: `The best ${g} titles in the library, matched to your filters.`, colors: ['#1e3a6b', '#7c4dff'], seeds: [g], rule: { genres: [g] } });\n")
for name in ("index.html", "app.js", "engine.js"):
    shutil.copy(f"{ROOT}/web/{name}", f"{out}/{name}")
print(f"{len(rows)} titles, {sum(len(r['sim']) for r in rows)} links, {len(vibes)} vibes")
