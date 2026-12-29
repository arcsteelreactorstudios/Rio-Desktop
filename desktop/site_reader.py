"""Reading a whole website for the knowledge stacks: which addresses belong to it, and the real content of each page without
menus, log-in boxes and cookie notices.

It keeps to what the site allows (robots.txt), reads one page at a time with a pause, never signs in and never works around a
site that turns programs away.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests

import agent.tools as base
from desktop import documents

BIGGEST = 20_000_000                           # bytes of one page or document
PAUSE = 0.4                                    # seconds between two pages
THIN = 300                                     # characters: with less, the page probably only works in a real browser
MOST_FOUND = 5000                              # addresses noted for one site
FILES = {".pdf", *documents.KINDS}
NOT_PAGES = re.compile(r"\.(png|jpe?g|gif|webp|svg|ico|bmp|avif|css|js|mjs|json|xml|rss|atom|zip|gz|tgz|7z|rar|exe|msi|dmg|apk|iso|mp3|mp4|webm|mov|avi|wav|ogg|woff2?|ttf|eot)$", re.I)
JUNK = re.compile(r"(?:^|/)(?:log-?in|log-?out|sign-?(?:in|up|out|on)|register|registration|(?:my-?)?account|auth|oauth2?|sso|password(?:-?reset)?|(?:forgot|reset|lost)-?password|"
                  r"cart|basket|checkout|wishlist|unsubscribe|subscribe|newsletter|cookies?(?:-?(?:policy|settings|notice|preferences))?|privacy(?:-?(?:policy|notice))?|gdpr|"
                  r"terms-?(?:of|and)-?.+|legal|imprint|impressum|wp-admin|wp-login\.php|cdn-cgi/.*|share|print)(?:\.(?:html?|php|aspx?))?/?$", re.I)
JUNK_QUERY = re.compile(r"^(?:utm_.*|fbclid|gclid|msclkid|mc_[ce]id|ref|source|sid|sessionid|phpsessid|replytocom|share)$", re.I)
JUNK_ACTION = {"edit", "login", "logout", "history", "register", "print", "submit", "raw"}
BREAK, GAP = "\ue000", "\ue001"                # a new line and a space that survive the tidying up


def tidy(url: str) -> str:
    """The same page always as the same address, or "" when it isn't a web address."""
    try:
        p = urlsplit(url.strip())
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            return ""
        port = f":{p.port}" if p.port and p.port != {"http": 80, "https": 443}[p.scheme] else ""
    except ValueError:
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not JUNK_QUERY.match(k)])
    return urlunsplit((p.scheme, p.hostname + port, p.path or "/", query, ""))


def _site(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def _on_this_network(url: str) -> bool:
    try:
        return any(not ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in socket.getaddrinfo(urlsplit(url).hostname, None))
    except OSError:
        return False


# ===================================================================== what is on a page
def content(html: str, url: str = "") -> dict:
    """{"title", "text": the content with its headings, lists, tables and code, "links": addresses on it}"""
    from bs4 import BeautifulSoup, Comment
    soup = BeautifulSoup(html, "lxml")
    title = " ".join(soup.title.get_text().split()) if soup.title else ""
    at = soup.find("base", href=True)
    here, links = urljoin(url, at["href"]) if at else url, []
    for a in soup.find_all("a", href=True):
        if "nofollow" not in (a.get("rel") or []):
            try:
                links.append(tidy(urljoin(here, a["href"])))
            except ValueError:
                continue
    for x in soup(["script", "style", "noscript", "template", "svg", "iframe", "nav", "footer", "aside", "dialog", "button", "select", "input", "textarea"]):
        x.decompose()
    for x in soup.find_all(string=lambda s: isinstance(s, Comment)):
        x.extract()
    for x in soup.find_all(True):
        if x.decomposed or x.name in ("html", "body", "main", "article"):
            continue
        name = " ".join([*(x.get("class") or []), str(x.get("id") or "")])
        if (x.get("role") in ("navigation", "dialog", "alertdialog", "banner", "contentinfo", "search") or x.get("aria-hidden") == "true" or x.has_attr("hidden")
                or x.name == "header" and not x.find_parent(["main", "article"]) and not x.find("h1")
                or x.name == "form" and x.find_parent("body") and len(x.get_text(strip=True)) < 1500
                or re.search(r"(?i)\b(?:cookie|consent|gdpr|breadcrumbs?|login-?(?:form|box|modal)|newsletter)\b", name) and len(x.get_text(strip=True)) < 3000):
            x.decompose()
    body = soup.body or soup
    whole = len(body.get_text(strip=True))
    for best in (soup.find("main"), soup.find(attrs={"role": "main"}), soup.find("article") if len(soup.find_all("article")) == 1 else None):
        if best and len(best.get_text(strip=True)) > max(200, whole * .35):
            body = best
            break
    for x in body.find_all("pre"):
        x.string = f"{BREAK}```{BREAK}" + x.get_text().strip("\n").replace("\r", "").replace("\n", BREAK).replace(" ", GAP) + f"{BREAK}```{BREAK}"
    for x in body.find_all("img"):
        about = " ".join(str(x.get("alt") or "").split())
        x.replace_with(f" [Picture: {about}] " if len(about.split()) > 2 else " ")
    for x in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        x.insert(0, BREAK * 2 + "#" * int(x.name[1]) + " ")
        x.append(BREAK)
    for x in body.find_all(["td", "th"]):
        x.append(" | ")
    for x in body.find_all("li"):
        x.insert(0, BREAK + "- ")
    for x in body.find_all(["p", "div", "section", "article", "tr", "br", "dt", "dd", "blockquote", "ul", "ol", "table", "figcaption"]):
        x.append(BREAK) if x.name != "br" else x.replace_with(BREAK)
        if x.name in ("p", "div", "section", "table", "dt"):
            x.insert(0, BREAK)
    lines = [" ".join(line.split(" ")).strip().rstrip("|").strip().replace(GAP, " ") for line in re.sub(r"\s+", " ", body.get_text()).split(BREAK)]
    lines = [x for x in lines if x not in ("-", "#", "##", "###", "####", "#####", "######")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return {"title": title or next((x.lstrip("# ") for x in lines if x.startswith("#")), ""), "text": text, "links": [x for x in dict.fromkeys(links) if x]}


# ===================================================================== the site
class Site:
    """scope: "site" (all of it), "part" (what lies under the address) or "page" (only this one)."""
    def __init__(self, start: str, scope: str):
        self.start, self.scope = tidy(start), scope
        if not self.start:
            raise ValueError("That isn't a web address. It has to look like https://example.com")
        self.http = requests.Session()
        self.http.headers.update(base.HTTP_HEADERS)
        if not _on_this_network(self.start):   # a public page must not lead to the router or to this PC
            self.http.trust_env = False
            self.http.mount("http://", base._PublicOnly())
            self.http.mount("https://", base._PublicOnly())
        self.rules, self.maps, self.pause = self._robots()

    def _robots(self):
        rules = RobotFileParser()
        try:
            _, kind, data = self._get(urljoin(self.start, "/robots.txt"), 500_000)
            rules.parse(data.decode("utf-8", "replace").splitlines() if "html" not in kind else [])
        except (requests.RequestException, OSError, ValueError):
            rules.parse([])                    # none: everything is allowed
        return rules, rules.site_maps() or [urljoin(self.start, "/sitemap.xml")], min(10, max(PAUSE, float(rules.crawl_delay("*") or 0)))

    def _get(self, url: str, most: int = BIGGEST) -> tuple[str, str, bytes]:
        with self.http.get(url, timeout=20, stream=True) as r:
            r.raise_for_status()
            data = bytearray()
            for block in r.iter_content(1 << 16):
                data += block
                if len(data) > most:
                    raise ValueError("it is too big")
            return r.url, r.headers.get("content-type", "").lower(), bytes(data)

    def belongs(self, url: str) -> bool:
        p = urlsplit(url)
        if self.scope == "page" or _site(url) != _site(self.start) or NOT_PAGES.search(p.path) or JUNK.search(p.path):
            return False
        if any(k in ("action", "do") and v in JUNK_ACTION for k, v in parse_qsl(p.query)):
            return False
        return self.scope == "site" or p.path.startswith(urlsplit(self.start).path.rsplit("/", 1)[0] + "/")

    def mapped(self) -> list[str]:
        """The addresses in the site's own list of pages."""
        if self.scope == "page":
            return []
        todo, out, done = list(self.maps), [], 0
        while todo and done < 20 and len(out) < MOST_FOUND:
            done += 1
            address = todo.pop(0)
            if _site(address) != _site(self.start):
                continue
            try:
                text = self._get(address)[2].decode("utf-8", "replace")
            except (requests.RequestException, OSError, ValueError):
                continue
            found = [x.replace("&amp;", "&") for x in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)", text)]
            if "<sitemapindex" in text:
                todo += found
            else:
                out += [t for x in found if (t := tidy(x)) and self.belongs(t)]
        return out[:MOST_FOUND]

    def read(self, url: str) -> dict:
        """{"url": where it really is, "title", "text", "links"}; raises ValueError with the reason when it can't be read."""
        if not self.rules.can_fetch("*", url):
            raise ValueError("the site doesn't want programs to read this page")
        time.sleep(self.pause)
        try:
            at, kind, data = self._get(url)
        except requests.HTTPError as exc:
            code = exc.response.status_code
            raise ValueError({401: "it needs a log-in", 403: "the site turns programs away", 404: "it doesn't exist any more", 429: "the site asks to come back later"}.get(code, f"the site answered with error {code}")) from None
        except PermissionError:
            raise ValueError("it leads to a device on your own network") from None
        except (requests.RequestException, OSError):
            raise ValueError("the site didn't answer") from None
        at = tidy(at)
        if url == self.start:
            self.start = at                    # example.com may live at another address
        elif _site(at) != _site(self.start):
            raise ValueError("it leads to another website")
        elif JUNK.search(urlsplit(at).path):
            raise ValueError("it is a log-in page")
        ending = Path(urlsplit(at).path).suffix.lower()
        if "pdf" in kind or ending in FILES:
            with tempfile.TemporaryDirectory(prefix="rio-") as folder:
                file = Path(folder, "file" + (".pdf" if "pdf" in kind else ending))
                file.write_bytes(data)
                return {"url": at, "title": Path(urlsplit(at).path).name, "text": documents.text_of(file), "links": []}
        if kind and not any(k in kind for k in ("html", "text/", "markdown")):
            raise ValueError("it isn't a page with text")
        html = data if "charset" not in kind else data.decode(re.search(r"charset=[\"']?([\w-]+)", kind)[1] if re.search(r"charset=[\"']?([\w-]+)", kind) else "utf-8", "replace")
        if "html" not in kind and "text/" in kind:
            return {"url": at, "title": Path(urlsplit(at).path).name, "text": data.decode("utf-8", "replace"), "links": []}
        page = content(html, at)
        if len(page["text"]) < THIN:           # made by scripts: let a separate, empty browser show it
            from desktop import research
            shown = research._browse([at], html=True).get(at, {})
            if shown.get("html") and _site(shown["url"]) == _site(self.start):
                better = content(shown["html"], at)
                page = better if len(better["text"]) > len(page["text"]) else page
        return {"url": at, **page}
