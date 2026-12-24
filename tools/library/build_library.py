"""Builds data/library.json: titles (OMDb) and the "similar to" map between them (Gemini).

Runs in GitHub Actions, resumes where the last run stopped, and stays inside the free tiers.
Posters go to POSTER_DIR, which is never committed. Keys come from the environment only and are
never printed (the OMDb key is part of the URL, so request errors are logged by type alone).
"""
import datetime, difflib, json, os, re, sys, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CATALOG = os.path.join(ROOT, "core/src/main/kotlin/com/cinecascade/core/data/Catalog.kt")
OUT = os.path.join(ROOT, "data/library.json")
POSTER_DIR = os.environ.get("POSTER_DIR", "posters")
OMDB_KEY = os.environ.get("OMDB_API_KEY", "")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
OMDB_BUDGET = int(os.environ.get("OMDB_BUDGET") or 650)  # per UTC day; free tier is 1000/day, shared with the app
TARGET = int(os.environ.get("TARGET_TITLES") or 1000)
BATCH, PER_TITLE = 12, 8
# Starting titles that OMDb's title lookup misses; the year and type are still checked.
KNOWN_IDS = {
    "Ex Machina": "tt0470752", "Gosford Park": "tt0280707", "Se7en": "tt0114369", "Paddington 2": "tt4468740",
    "Star Wars: A New Hope": "tt0076759", "Star Wars: The Empire Strikes Back": "tt0080684",
    "Agatha Christie's Poirot": "tt0094525", "Snatch": "tt0208092", "The Witch": "tt4263482",
    "28 Days Later": "tt0289043", "Children of Men": "tt0206634", "Enemy": "tt2316411", "Her": "tt1798709",
    "Ghost in the Shell": "tt0113568", "Glass Onion: A Knives Out Mystery": "tt11564570", "Split": "tt4972582",
    "It Follows": "tt3235888", "Mad Max 2: The Road Warrior": "tt0082694", "Memento": "tt0209144",
    "Snowpiercer": "tt1706620", "Your Name": "tt5311514", "Insomnia": "tt0278504", "Talk to Me": "tt10638522",
    "Schindler's List": "tt0108052", "Hidden Figures": "tt4846340", "1917": "tt8579674",
}
MODELS = ["gemini-3.5-flash"]  # tried first; other flash models the key offers follow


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


def same_film(wanted, found, votes):
    """OMDb also answers with podcasts, trailers and near-names; those have few votes or another title."""
    return votes >= 1000 and difflib.SequenceMatcher(None, norm(wanted), norm(found)).ratio() >= 0.85


def drop_wrong(lib):
    """Removes earlier wrong matches so they are looked up again."""
    for k, i in list(lib["lookup"].items()):
        t = lib["titles"].get(i)
        if t and i not in KNOWN_IDS.values() and not same_film(k.split("|")[0], t["title"], t["votes"]):
            del lib["lookup"][k]
            lib["titles"].pop(i)
            lib["picks"].pop(i, None)
            lib["links"].pop(i, None)
    for i, similar in lib["links"].items():
        lib["links"][i] = [x for x in similar if x["id"] in lib["titles"]]


class Omdb:
    def __init__(self, usage):
        self.usage, self.stopped = usage, False
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        if usage.get("day") != today:
            usage.update(day=today, count=0)

    def get(self, **params):
        if self.usage["count"] >= OMDB_BUDGET or self.stopped:
            self.stopped = True
            return None
        self.usage["count"] += 1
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

    def find(self, t, known_id=None):
        """Returns (record, answered). `answered` is False when OMDb could not be asked."""
        known_id = known_id or KNOWN_IDS.get(t["title"])
        tries = [dict(i=known_id)] if known_id else [
            dict(t=t["title"], type=t["type"], y=t["year"]), dict(t=t["title"], type=t["type"])]
        why = "not found"
        for params in tries:
            d = self.get(plot="short", **params)
            if d is None:
                return None, False
            if d.get("Response") != "True":
                why = d.get("Error", why)
                continue
            year = re.match(r"\d{4}", d.get("Year", ""))
            if not year or abs(int(year[0]) - t["year"]) > 2 or d.get("Type") != t["type"]:
                why = f"got {d.get('Title')} ({d.get('Year')}, {d.get('Type')})"
            elif not known_id and not same_film(t["title"], d["Title"], record(d)["votes"]):
                why = f"got {d['Title']} with {d.get('imdbVotes')} votes"
            elif d.get("Poster", "N/A") == "N/A":
                why = "no poster"
            else:
                return record(d), True
        print(f"Skipped {t['title']} ({t['year']}): {why}")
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
        try:
            req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
                                         headers={"x-goog-api-key": GEMINI_KEY})
            with urllib.request.urlopen(req, timeout=30) as r:
                offered = json.load(r).get("models", [])
            names = [m["name"].removeprefix("models/") for m in offered
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
            # Text flash models only: each has its own free daily quota.
            flash = [n for n in names if re.fullmatch(r"gemini-[\d.]+-flash(-lite)?(-preview)?", n)]
            self.models += [n for n in sorted(flash, reverse=True) if n not in self.models]
        except Exception as e:
            print("Could not list Gemini models:", type(e).__name__)
        print("Gemini models:", self.models)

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
    # Sort a copy: main() keeps references to the live dicts.
    ordered = {k: dict(sorted(v.items())) for k, v in lib.items()}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(ordered, f, ensure_ascii=False, indent=0)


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
    lib = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    # picks: Gemini's raw answers. links: the picks that OMDb confirmed. lookup: title -> IMDb id, "" = skip.
    for part in ("titles", "picks", "links", "lookup", "usage"):
        lib.setdefault(part, {})
    drop_wrong(lib)
    titles, picks, links, lookup = lib["titles"], lib["picks"], lib["links"], lib["lookup"]
    omdb = Omdb(lib["usage"])

    def resolve(t):
        """Title -> IMDb id, "" for a title to skip, None when OMDb cannot be asked right now."""
        k = key(t)
        known = lookup.get(k)
        if known == "" or known in titles:
            return known
        if len(titles) >= TARGET and "theme" not in t:
            return ""
        rec, answered = omdb.find(t, known)
        if not answered:
            return None
        lookup[k] = rec["id"] if rec else ""
        if rec:
            titles.setdefault(rec["id"], rec)
        return lookup[k]

    def link_all():
        """Turns picks into links; picks that OMDb has not confirmed yet are left for a later run."""
        for source, similar in list(picks.items()):
            found = {}
            for s in similar:
                tid = resolve(s)
                if tid and tid != source:
                    found.setdefault(tid, s["why"])
            links[source] = [{"id": i, "why": w} for i, w in found.items()]

    for t in seeds():
        if tid := resolve(t):
            titles[tid].setdefault("themes", [])
            if t["theme"] not in titles[tid]["themes"]:
                titles[tid]["themes"].append(t["theme"])
            titles[tid]["keywords"] = t["keywords"]
    link_all()
    save(lib)
    print(f"Titles: {len(titles)}, OMDb requests today: {lib['usage']['count']}")

    ai = Gemini() if GEMINI_KEY else None
    if not ai:
        print("GEMINI_API_KEY is missing: skipped the similarity map")
    deadline = time.time() + 75 * 60  # leaves time to save and fetch posters
    while ai and time.time() < deadline:
        todo = sorted((t for t in titles.values() if t["id"] not in picks), key=lambda t: "themes" not in t)[:BATCH]
        if not todo:
            break
        answer = ai.similar(todo)
        if answer is None:
            print("Gemini free quota is used up or the key was refused; the next run continues here")
            break
        asked, before = {t["id"] for t in todo}, len(picks)
        for a in answer:
            if isinstance(a, dict) and a.get("id") in asked and a.get("similar"):
                picks[a["id"]] = a["similar"]
        if len(picks) == before:
            print("Gemini's answer held none of the titles asked for; stopping")
            break
        link_all()
        save(lib)
        print(f"Asked for {len(picks)}/{len(titles)} titles, OMDb requests today: {lib['usage']['count']}", flush=True)
        time.sleep(7)

    os.makedirs(POSTER_DIR, exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        ok = sum(pool.map(poster, list(titles.values())))
    print(f"Done: {len(titles)} titles, {sum(map(len, links.values()))} links, {ok} posters")


if __name__ == "__main__":
    main()
