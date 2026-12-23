"""Builds data/library.json: titles (OMDb) and the "similar to" map between them (Gemini).

Runs in GitHub Actions, resumes where the last run stopped, and stays inside the free tiers.
Posters go to POSTER_DIR, which is never committed. Keys come from the environment only and are
never printed (the OMDb key is part of the URL, so request errors are logged by type alone).
"""
import json, os, re, sys, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CATALOG = os.path.join(ROOT, "core/src/main/kotlin/com/cinecascade/core/data/Catalog.kt")
OUT = os.path.join(ROOT, "data/library.json")
POSTER_DIR = os.environ.get("POSTER_DIR", "posters")
OMDB_KEY = os.environ.get("OMDB_API_KEY", "")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
OMDB_BUDGET = int(os.environ.get("OMDB_BUDGET") or 650)  # free tier is 1000/day, shared with the app
TARGET = int(os.environ.get("TARGET_TITLES") or 1000)
BATCH, PER_TITLE = 12, 8
MODELS = ["gemini-3.5-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]


def seeds():
    """Reads the app's own catalog so there is a single list of starting titles."""
    out, theme = [], None
    for line in open(CATALOG, encoding="utf-8"):
        if m := re.match(r'\s*theme\("(\w+)"\)', line):
            theme = m[1]
        elif m := re.match(r'\s*(movie|series)\((.*)\)\s*$', line):
            strings = [s.replace('\\"', '"') for s in re.findall(r'"((?:[^"\\]|\\.)*)"', m[2])]
            year = int(re.search(r'",\s*(\d{4}),', m[2])[1])
            out.append(dict(title=strings[0], year=year, type=m[1], theme=theme,
                            keywords=strings[4].split()))
    return out


def norm(title):
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"^(the|a|an) ", "", text))


def key(t):
    return f"{norm(t['title'])}|{t['year']}|{t['type']}"


class Omdb:
    def __init__(self):
        self.used, self.stopped = 0, False

    def get(self, **params):
        if self.used >= OMDB_BUDGET or self.stopped:
            self.stopped = True
            return None
        self.used += 1
        url = "https://www.omdbapi.com/?" + urllib.parse.urlencode({**params, "apikey": OMDB_KEY})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 401:  # invalid key or daily limit
                    print("OMDb refused the key or the daily limit is reached; stopping lookups")
                    self.stopped = True
                    return None
            except Exception as e:
                print("OMDb request failed:", type(e).__name__)
            time.sleep(2 * (attempt + 1))
        self.stopped = True
        return None

    def find(self, t):
        """Returns (record, answered). `answered` is False when OMDb could not be asked."""
        for params in (dict(y=t["year"]), {}):
            d = self.get(t=t["title"], type=t["type"], plot="short", **params)
            if d is None:
                return None, False
            if d.get("Response") == "True":
                year = re.match(r"\d{4}", d.get("Year", ""))
                if year and abs(int(year[0]) - t["year"]) <= 2:
                    return record(d), True
        return None, True


def record(d):
    text = lambda k: "" if d.get(k) in (None, "N/A") else d[k]
    items = lambda k: [x.strip() for x in text(k).split(",") if x.strip()]
    return dict(
        id=d["imdbID"], title=d["Title"], year=int(d["Year"][:4]), type=d["Type"],
        rating=float(text("imdbRating") or 0), votes=int(text("imdbVotes").replace(",", "") or 0),
        genres=items("Genre"), director=text("Director") or text("Writer"), cast=items("Actors"),
        plot=text("Plot"), runtime=text("Runtime"), rated=text("Rated"), country=text("Country"),
        awards=text("Awards"), posterUrl=text("Poster"),
    )


class Gemini:
    def __init__(self):
        self.models = list(MODELS)

    def similar(self, batch):
        listing = "\n".join(f"{t['id']}: {t['title']} ({t['year']}, {t['type']}; {', '.join(t['genres'])})" for t in batch)
        prompt = (
            f"For each film or TV series below, name {PER_TITLE} real titles its fans would love next. "
            "Mix well-known favourites with hidden gems, vary decades and countries, and avoid giving only sequels. "
            "Use the English title IMDb lists, the correct release year, and type movie or series. "
            "'why' is one concrete phrase of at most 9 words on what connects the two.\n\n" + listing)
        s = {"type": "STRING"}
        pick = {"type": "OBJECT", "required": ["title", "year", "type", "why"], "properties": {
            "title": s, "year": {"type": "INTEGER"}, "type": {"type": "STRING", "enum": ["movie", "series"]}, "why": s}}
        schema = {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["id", "similar"],
                  "properties": {"id": s, "similar": {"type": "ARRAY", "items": pick}}}}
        body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {
            "responseMimeType": "application/json", "responseSchema": schema, "temperature": 0.8}}).encode()
        while self.models:
            model, limited = self.models[0], 0
            for attempt in range(3):
                req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", body,
                    {"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY})
                try:
                    with urllib.request.urlopen(req, timeout=240) as r:
                        d = json.load(r)
                    return json.loads("".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"]))
                except urllib.error.HTTPError as e:
                    print(f"Gemini {model}: HTTP {e.code}")
                    if e.code in (400, 401, 403, 404):
                        break
                    time.sleep(35)
                except Exception as e:
                    print(f"Gemini {model}:", type(e).__name__)
                    time.sleep(5)
            self.models.pop(0)  # unusable or out of free quota: try the next one
        return None


def save(lib):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    lib["titles"] = dict(sorted(lib["titles"].items()))
    lib["links"] = dict(sorted(lib["links"].items()))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(lib, f, ensure_ascii=False, indent=0)


def poster(t):
    path = os.path.join(POSTER_DIR, t["id"] + ".jpg")
    if not t["posterUrl"].startswith("https://"):
        return False
    for _ in range(3):
        try:
            with urllib.request.urlopen(t["posterUrl"], timeout=30) as r:
                data = r.read()
            if data[:2] != b"\xff\xd8":
                return False
            with open(path, "wb") as f:
                f.write(data)
            return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
        except Exception:
            pass
        time.sleep(1)
    return False


def main():
    if not OMDB_KEY:
        sys.exit("OMDB_API_KEY is missing")
    lib = {"titles": {}, "links": {}, "lookup": {}}
    if os.path.exists(OUT):
        lib = json.load(open(OUT, encoding="utf-8"))
    titles, links, lookup = lib["titles"], lib["links"], lib["lookup"]
    omdb = Omdb()

    def resolve(t):
        """Title -> IMDb id. Misses are remembered as "" so they are never asked for twice."""
        k = key(t)
        if k not in lookup:
            if len(titles) >= TARGET and "theme" not in t:
                return ""
            rec, answered = omdb.find(t)
            if not answered:
                return None
            lookup[k] = rec["id"] if rec and rec["posterUrl"] else ""
            if lookup[k]:
                titles.setdefault(rec["id"], rec)
        return lookup[k]

    wanted = seeds()
    for t in wanted:
        if tid := resolve(t):
            titles[tid].setdefault("themes", [])
            if t["theme"] not in titles[tid]["themes"]:
                titles[tid]["themes"].append(t["theme"])
            titles[tid]["keywords"] = t["keywords"]
    save(lib)
    print(f"Seeds: {len(wanted)}, titles: {len(titles)}, OMDb requests: {omdb.used}")
    print("Not on OMDb with a poster:", [t["title"] for t in wanted if lookup.get(key(t)) == ""])

    if GEMINI_KEY:
        ai = Gemini()
        while not omdb.stopped:
            todo = sorted((t for t in titles.values() if t["id"] not in links), key=lambda t: "themes" not in t)[:BATCH]
            if not todo:
                break
            answer = ai.similar(todo)
            if answer is None:
                print("Gemini free quota is used up or the key was refused; the next run continues here")
                break
            got = {a.get("id"): a.get("similar", []) for a in answer if isinstance(a, dict)}
            for source in todo:
                found, complete = [], True
                for s in got.get(source["id"], []):
                    tid = resolve(s)
                    if tid is None:
                        complete = False
                        break
                    if tid and tid != source["id"] and tid not in [x["id"] for x in found]:
                        found.append({"id": tid, "why": s["why"]})
                if complete:
                    links[source["id"]] = found
            save(lib)
            print(f"Mapped {len(links)}/{len(titles)} titles, OMDb requests: {omdb.used}", flush=True)
            time.sleep(7)
    else:
        print("GEMINI_API_KEY is missing: skipped the similarity map")

    os.makedirs(POSTER_DIR, exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        ok = sum(pool.map(poster, list(titles.values())))
    print(f"Done: {len(titles)} titles, {len(links)} mapped, {ok} posters")


if __name__ == "__main__":
    main()
