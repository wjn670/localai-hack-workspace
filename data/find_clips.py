"""List licensed emergency-vehicle videos on Wikimedia Commons into data/clips_candidates.csv.

Usage: python data/find_clips.py
Only uses the public Commons API (no scraping). Keeps license + author for attribution.
"""
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://commons.wikimedia.org/w/api.php"
CATEGORIES = [
    "Videos of ambulances", "Videos of police cars", "Videos of fire engines",
    "Videos of emergency vehicles", "Videos of police vehicles",
    "Videos of fire trucks", "Videos of emergency lighting",
    "Videos of ambulances by country", "Videos of fire engines by country",
    "Videos of police cars by country", "Dashcam videos",
]
SEARCHES = ["ambulance lights siren", "police car lights", "fire engine lights",
            "dashcam", "dash cam", "emergency vehicle lights", "blue lights"]


def call(**params):
    params["format"] = "json"
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "localai-hack-data/0.1"})
    for attempt in range(6):
        time.sleep(1.5)  # be polite to the API
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 5:
                raise
            time.sleep(int(e.headers.get("Retry-After", 30)))


def titles_in_category(cat, depth=2, seen=None):
    seen = seen if seen is not None else set()
    if cat in seen or depth < 0:
        return []
    seen.add(cat)
    out, cont = [], {}
    while True:
        d = call(action="query", list="categorymembers", cmtitle="Category:" + cat,
                 cmlimit=500, cmtype="file|subcat", **cont)
        for m in d.get("query", {}).get("categorymembers", []):
            if m["ns"] == 6:
                out.append(m["title"])
            elif m["ns"] == 14:
                out += titles_in_category(m["title"][9:], depth - 1, seen)
        if "continue" not in d:
            return out
        cont = d["continue"]


def titles_from_search(q):
    d = call(action="query", list="search", srsearch=q + " filetype:video",
             srnamespace=6, srlimit=50)
    return [x["title"] for x in d.get("query", {}).get("search", [])]


def info(titles):
    rows = []
    for i in range(0, len(titles), 40):
        d = call(action="query", titles="|".join(titles[i:i + 40]), prop="imageinfo",
                 iiprop="url|size|mime|extmetadata|mediatype")
        for p in d.get("query", {}).get("pages", {}).values():
            ii = (p.get("imageinfo") or [None])[0]
            if not ii or ii.get("mediatype") != "VIDEO":
                continue
            md = ii.get("extmetadata", {})
            val = lambda k: re.sub("<[^>]+>", "", md.get(k, {}).get("value", ""))
            rows.append({
                "title": p["title"], "url": ii["url"], "mb": round(ii["size"] / 1e6, 1),
                "license": val("LicenseShortName"), "author": val("Artist")[:80],
                "description": val("ImageDescription")[:200].replace("\n", " "),
            })
    return rows


if __name__ == "__main__":
    titles = set()
    for c in CATEGORIES:
        try:
            titles.update(titles_in_category(c))
        except Exception as e:
            print("skip category", c, e)
    for q in SEARCHES:
        titles.update(titles_from_search(q))
    rows = sorted(info(sorted(titles)), key=lambda r: r["title"])
    with open("data/clips_candidates.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(len(rows), "video candidates written")
