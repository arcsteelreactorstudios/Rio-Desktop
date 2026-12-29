"""Deep research: many searches at once with the pages read and only the fitting parts kept, and finding the website
that a screenshot shows.

A screenshot is read by Windows' own text recognition on this PC, so this works with models that can't see. The picture
never leaves the PC; a few of the lines in it are what is searched for. Pages that only work in a real browser are opened
in a separate, empty Edge, not in the one of the browser pane, where the user may be signed in.
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

import agent.tools as base

QUERIES, HITS, PAGES = 6, 8, 10                # searches at once, results of each, pages that are read
ROOM = 10_500                                  # characters of passages in one answer (tools.MAX_OUT cuts at 12000)
THIN = 400                                     # a page with less text than this probably needs a real browser
SEARCH_TIME, READ_TIME = 14, 9                 # seconds for all searches, and for all pages: slow ones are left out
VIEW = {"width": 1280, "height": 800}
_edge = threading.Lock()                       # one extra browser at a time


# ===================================================================== searching and reading
def _together(job, items: list, late, limit: float, done=lambda result: False) -> list:
    """job(item) for all of them at once, or until shortly after one result is all that's needed; `late` stands in for what isn't there in time."""
    pool = ThreadPoolExecutor(max(1, len(items)))
    jobs = [pool.submit(job, i) for i in items]
    end, open_ = time.monotonic() + limit, set(jobs)
    while open_ and (left := end - time.monotonic()) > 0:
        ready, open_ = wait(open_, left, FIRST_COMPLETED)
        if any(done(j.result()) for j in ready):           # a moment more: the site's front page may fit as well
            end = min(end, time.monotonic() + 2)
    pool.shutdown(wait=False, cancel_futures=True)
    return [j.result() if j.done() else late for j in jobs]


def _search(queries: list[str]) -> list[dict]:
    """Results of all searches, the ones found by several searches or high up first."""
    def one(q):
        try:
            return base.web_search(q, HITS)["results"]
        except Exception:
            return []
    found: dict[str, dict] = {}
    for hits in _together(one, queries, [], SEARCH_TIME):
        for i, h in enumerate(hits):
            if str(h["url"]).startswith("http") and "bing.com/aclick" not in h["url"]:      # not the adverts
                f = found.setdefault(h["url"].split("#")[0].rstrip("/"), {**h, "points": 0})
                f["points"] += 1 / (i + 2)
    return sorted(found.values(), key=lambda f: -f["points"])


def _read(urls: list[str], public_only: bool, enough=lambda pages: False, done=lambda page: False) -> dict[str, dict]:
    """{url: {"title", "text", "date"} or {"error"}}"""
    def one(url):
        try:
            return base.fetch_url(url, public_only=public_only, limit=60_000, whole=True)
        except Exception as exc:
            return {"error": str(exc)[:150]}
    pages = dict(zip(urls, _together(one, urls, {"error": "too slow"}, READ_TIME, done)))
    if not public_only and not enough(pages):  # what only a browser shows
        hard = [u for u in urls if len(pages[u].get("text", "")) < THIN][:3]
        for url, page in (_browse(hard) if hard else {}).items():
            if len(page.get("text", "")) > len(pages[url].get("text", "")):
                pages[url] = page
    return pages


def _browse(urls: list[str], picture: bool = False, html: bool = False) -> dict[str, dict]:
    from playwright.sync_api import Error, sync_playwright
    out = {}
    try:
        with _edge, sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge", headless=True)
            page = edge.new_context(viewport=VIEW, accept_downloads=False).new_page()
            for url in urls:
                try:
                    answer = page.goto(url, wait_until="domcontentloaded", timeout=12_000)
                    if answer and answer.status >= 400:
                        out[url] = {"error": f"the site answered with error {answer.status}"}
                        continue
                    try:
                        page.wait_for_load_state("networkidle", timeout=2500)
                    except Error:
                        pass                   # some pages never stop loading
                    out[url] = {"title": page.title(), "text": " ".join(page.evaluate("document.body ? document.body.innerText : ''").split())[:60_000]}
                    if html:
                        out[url].update(html=page.content(), url=page.url)
                    if picture:
                        out[url]["picture"] = page.screenshot(type="jpeg", quality=80)
                except Error as exc:
                    out[url] = {"error": exc.message.splitlines()[0][:150]}
            edge.close()
    except Error as exc:
        return {u: out.get(u) or {"error": exc.message.splitlines()[0][:150]} for u in urls}
    return out


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]{2,}", text.lower())


COMMON = set("the and for that with from this are was were has have had not but you your our their its what which who how why when where can "
             "will all any more than into about over also just best top new".split())


def _passages(pages: list[dict], question: str) -> list[list[str]]:
    """The parts of each page that fit the question best, in the order of the page."""
    asked = set(_words(question)) - COMMON
    parts = []
    for p in pages:
        words = p["text"].split(" ")
        parts.append([" ".join(words[i:i + 90]) for i in range(0, len(words), 80)])
    known = [[asked & set(_words(c)) for c in cs] for cs in parts]
    every = [k for ks in known for k in ks]
    worth = {w: math.log(1 + len(every) / (1 + sum(w in k for k in every))) for w in asked}
    room = ROOM // max(1, len(pages))
    out = []
    for cs, ks in zip(parts, known):
        best = sorted(range(len(cs)), key=lambda i: (-sum(worth[w] for w in ks[i]), i))
        keep, used = [], 0
        for i in best:
            if keep and (used + len(cs[i]) > room or not ks[i]):
                break
            keep.append(i)
            used += len(cs[i])
        out.append([cs[i][:room] for i in sorted(keep)])
    return out


def deep_search(question: str, queries: list[str], public_only: bool = False) -> dict:
    queries = list(dict.fromkeys(q.strip() for q in map(str, queries) if q.strip()))[:QUERIES] or [question]
    hits = _search(queries)
    if not hits:
        raise RuntimeError("no search gave results. Try other words, or try again in a minute.")
    first, seen = [], {}                       # at most two pages of one site, so that the sources are different ones
    for h in hits:
        site = urlsplit(h["url"]).netloc.removeprefix("www.")
        if seen.get(site, 0) < 2 and len(first) < PAGES:
            seen[site] = seen.get(site, 0) + 1
            first.append(h)
    read = _read([h["url"] for h in first], public_only, lambda pages: sum(len(p.get("text", "")) > THIN for p in pages.values()) >= 5)
    good = [(h, read[h["url"]]) for h in first if len(read[h["url"]].get("text", "")) > 80][:7]
    parts = _passages([p for _, p in good], question + " " + " ".join(queries))
    used = {h["url"] for h, _ in good}
    return {"question": question, "searched": queries,
            "pages": [{"title": p.get("title") or h["title"], "url": h["url"], **({"date": p["date"]} if p.get("date") else {}), "passages": ps}
                      for (h, p), ps in zip(good, parts)],
            "could_not_read": [h["url"] for h in first if h["url"] not in used][:5],
            "other_results": [{"title": str(h["title"])[:80], "url": h["url"]} for h in hits if h["url"] not in used and h not in first][:6]}


# ===================================================================== a screenshot
READ_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$as = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-For($op, $type) { $t = $as.MakeGenericMethod($type).Invoke($null, @($op)); $null = $t.Wait(-1); $t.Result }
$file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:RIO_PICTURE)) ([Windows.Storage.StorageFile])
$stream = Wait-For ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-For ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'Windows has no text recognition for your languages' }
$result = Wait-For ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @($result.Lines | ForEach-Object { @{ text = $_.Text; height = ($_.Words | ForEach-Object { $_.BoundingRect.Height } | Measure-Object -Maximum).Maximum } })
ConvertTo-Json -Compress @{ lines = $lines }
"""


def picture_lines(path: Path) -> list[dict]:
    """The lines of text in a picture: [{"text", "height"}], from top to bottom."""
    fd, name = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            k = min(2.0, 4000 / max(im.size))  # small letters are read much better when they are enlarged
            im.resize((max(40, round(im.width * k)), max(40, round(im.height * k))), Image.LANCZOS).save(name)
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(READ_PS.encode("utf-16-le")).decode()],
                           env=dict(os.environ, RIO_PICTURE=str(Path(name).resolve())), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode or not r.stdout.strip():
            raise RuntimeError("Windows couldn't read the text in this picture")
        return [ln for ln in json.loads(r.stdout)["lines"] if ln["text"].strip()]
    finally:
        os.unlink(name)


ADDRESS = re.compile(r"(?<![@\w.-])(?:https?://)?((?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|app|ai|co|uk|de|fr|nl|es|it|eu|us|ca|au|in|gg|tv|me|info|edu|gov|xyz|shop|store|site|online|tech))(/[\w./%-]*)?(?![\w@])", re.I)
PRIVATE = re.compile(r"@|\d{5,}|\d[\d ()-]{7,}\d|password|£|\$\d", re.I)         # not to be sent to a search engine


def _to_search(lines: list[dict]) -> list[str]:
    """What to search for: the biggest lines (names, headlines) and the longest ones, word for word."""
    use = [ln for ln in lines if not PRIVATE.search(ln["text"]) and not ADDRESS.search(ln["text"]) and len(_words(ln["text"])) >= 1 and len(ln["text"]) > 3]
    big = [ln["text"] for ln in sorted(use, key=lambda x: -x["height"])[:3]]
    long = [ln["text"] for ln in sorted(use, key=lambda x: -len(_words(x["text"]))) if len(_words(ln["text"])) >= 5][:2]
    exact = [f'"{" ".join(t.split()[:10])}"' for t in long]
    return list(dict.fromkeys([*([" ".join(big)[:120]] if big else []), *exact, *([big[0] + " website"] if big else []), *[" ".join(t.split()[:14]) for t in long]]))


def _fits(lines: list[str], text: str) -> tuple[float, list[str]]:
    """How much of the picture's text is on this page (0 to 1), and which lines."""
    page = f" {' '.join(_words(text))} "
    known = set(page.split())
    same, weight, total = [], 0.0, 0.0
    for ln in lines:
        words = _words(ln)
        if not words or (len(words) == 1 and len(words[0]) < 4):
            continue
        w = min(len(words), 10)
        total += w
        if f" {' '.join(words)} " in page:
            weight += w
            same.append(ln)
        elif len(words) >= 4:                  # one badly read letter shouldn't cost a whole line
            share = sum(x in known for x in words) / len(words)
            weight += w * share / 2 if share > 0.6 else 0
    return (weight / total if total else 0.0), sorted(same, key=len, reverse=True)


def find_website(path: Path | None, queries: list[str], urls: list[str], public_only: bool = False) -> dict:
    lines = picture_lines(path) if path else []
    text = [ln["text"] for ln in lines]
    if not text and not queries and not urls:
        return {"found": False, "note": "There is no readable text in this picture. If you can see it, describe what is special about it in `queries`, or ask the user for a hint."}
    shown = list(dict.fromkeys("https://" + m[1].lower() + (m[2] or "") for t in text for m in ADDRESS.finditer(t)))[:4]
    asked = [q for q in map(str, queries) if q.strip()]
    searched = list(dict.fromkeys([*asked, *_to_search(lines)]))[:QUERIES]
    hits = _search(searched) if searched else []
    order = [u if "://" in u else "https://" + u for u in map(str, urls) if u.strip()] + shown
    for h in hits:
        root = "{0.scheme}://{0.netloc}".format(urlsplit(h["url"]))
        order += [h["url"], root] if len(order) < 12 else [h["url"]]          # often it is the site's front page
    order = list({u.rstrip("/"): u for u in reversed(order)}.values())[::-1][:18]
    fit = lambda p: _fits(text, f"{p.get('title', '')} {p['text']}")      # noqa: E731
    sure = lambda p: bool(p.get("text")) and fit(p)[0] > 0.7              # noqa: E731
    pages = _read(order, public_only, lambda pages: any(map(sure, pages.values())), sure)
    rated = []
    for u in order:
        p = pages[u]
        if p.get("text"):
            share, same = fit(p)
            rated.append({"url": u, "title": p.get("title", ""), "match": round(share * 100), "same_text": [s[:90] for s in same[:4]], "address_in_picture": u in shown})
    rated.sort(key=lambda r: (-r["match"], len(r["url"])))
    best = rated[0]["match"] if rated else 0
    return {"found": best >= 45, "best_matches": rated[:5], "text_in_picture": " | ".join(text)[:2500], "searched": searched,
            "could_not_read": [u for u in order if not pages[u].get("text")][:5],
            "note": ("The searches gave nothing, maybe because the search engines are slow just now. Try once more, with other `queries`." if searched and not hits and best < 45 else
                     "The first one is very likely it: most of the picture's text is on that page." if best >= 45 else
                     "No page fits well. Search again with other `queries` (brand names, headlines, what the site is about) or likely addresses in `urls`. "
                     "Sites change, and other sites quote the same text, so say how sure you are.")}


def look_at_page(url: str) -> tuple[dict, str]:
    """(what the page is, its picture as a data URL)"""
    page = _browse([url if "://" in url else "https://" + url], picture=True).popitem()[1]
    if "error" in page:
        raise RuntimeError(page["error"])
    with Image.open(io.BytesIO(page["picture"])) as im:
        size = im.size
    return {"size": size}, "data:image/jpeg;base64," + base64.b64encode(page["picture"]).decode()
