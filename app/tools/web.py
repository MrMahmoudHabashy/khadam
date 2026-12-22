"""Web search and page fetching without API keys.

Search tries, in order: a private SearXNG instance (if configured), DuckDuckGo
HTML, DuckDuckGo Lite, then Bing. All of them are plain HTML scraping, so they
can rate limit; the fallback chain is what keeps search working.
"""
from __future__ import annotations

import base64
import html as html_lib
import json
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from ..llm.http import get_text
from ..llm.types import ProviderError
from .base import Tool, ToolContext

# A plain desktop UA. DuckDuckGo serves an anti-bot page to some "browser" UAs
# from datacenter IPs, so keep this simple and send Accept: */*.
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64)"
BASE_HEADERS = {"User-Agent": USER_AGENT, "Accept": "*/*"}


def _fetch(url: str, data: dict | None = None, timeout: int = 25) -> str:
    body = urllib.parse.urlencode(data).encode("utf-8") if data else None
    request = urllib.request.Request(url, data=body, method="POST" if body else "GET")
    for key, value in BASE_HEADERS.items():
        request.add_header(key, value)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


# ------------------------------------------------------------------ html text


class _BlockText(HTMLParser):
    """Turn an HTML page into readable text."""

    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {
        "p", "div", "br", "li", "tr", "section", "article", "header", "footer",
        "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(html: str) -> str:
    parser = _BlockText()
    try:
        parser.feed(html)
    except Exception:
        pass
    return parser.text()


# ------------------------------------------------------------------- engines


class _DDGParser(HTMLParser):
    """Collect result links and snippets from DuckDuckGo HTML pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._in_title = False
        self._in_snippet = False
        self._title_buf: list[str] = []
        self._snippet_buf: list[str] = []

    @staticmethod
    def _classes(attrs) -> str:
        for key, value in attrs:
            if key == "class" and value:
                return value
        return ""

    def handle_starttag(self, tag, attrs):
        classes = self._classes(attrs)
        if tag == "a" and "result__a" in classes:
            href = dict(attrs).get("href") or ""
            self._in_title = True
            self._title_buf = []
            self.results.append({"url": clean_ddg_url(href), "title": "", "snippet": ""})
        elif "result__snippet" in classes:
            self._in_snippet = True
            self._snippet_buf = []

    def handle_data(self, data):
        if self._in_title:
            self._title_buf.append(data)
        elif self._in_snippet:
            self._snippet_buf.append(data)

    def handle_endtag(self, tag):
        if self._in_title and tag == "a":
            self._in_title = False
            if self.results:
                self.results[-1]["title"] = " ".join("".join(self._title_buf).split())
        elif self._in_snippet and tag in ("a", "div", "span"):
            self._in_snippet = False
            if self.results:
                self.results[-1]["snippet"] = " ".join("".join(self._snippet_buf).split())


class _DDGLiteParser(HTMLParser):
    """DuckDuckGo Lite uses table rows: link cells then snippet cells."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._capture = False
        self._buf: list[str] = []
        self._pending_url: str | None = None

    def handle_starttag(self, tag, attrs):
        attrs_map = dict(attrs)
        classes = attrs_map.get("class") or ""
        if tag == "a" and "result-link" in classes:
            href = attrs_map.get("href") or ""
            self.results.append({"url": clean_ddg_url(href), "title": "", "snippet": ""})
            self._capture = True
            self._buf = []
        elif tag == "td" and "result-snippet" in classes:
            self._capture = True
            self._buf = []

    def handle_data(self, data):
        if self._capture:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if not self._capture:
            return
        text = " ".join("".join(self._buf).split())
        if tag == "a" and self.results and not self.results[-1]["title"]:
            self.results[-1]["title"] = text
            self._capture = False
        elif tag == "td" and self.results and not self.results[-1]["snippet"]:
            self.results[-1]["snippet"] = text
            self._capture = False


def clean_ddg_url(url: str) -> str:
    if not url:
        return url
    if url.startswith("//"):
        url = "https:" + url
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        target = urllib.parse.parse_qs(parsed.query).get("uddg")
        if target:
            return urllib.parse.unquote(target[0])
    return url


def clean_bing_url(url: str) -> str:
    """Bing wraps results in /ck/a?...&u=a1<base64 of the real url>."""
    if not url:
        return url
    parsed = urllib.parse.urlparse(url)
    if "bing.com" not in parsed.netloc or not parsed.path.startswith("/ck/"):
        return url
    target = urllib.parse.parse_qs(parsed.query).get("u", [""])[0]
    if not target.startswith("a1"):
        return url
    encoded = target[2:]
    encoded += "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(encoded).decode("utf-8", "replace")
    except Exception:
        return url


def _ddg_search(query: str, region: str, limit: int) -> list[dict]:
    page = _fetch("https://html.duckduckgo.com/html/", {"q": query, "kl": region or "wt-wt"})
    parser = _DDGParser()
    parser.feed(page)
    return [r for r in parser.results if r.get("url")][:limit]


def _ddg_lite_search(query: str, limit: int) -> list[dict]:
    page = _fetch("https://lite.duckduckgo.com/lite/", {"q": query})
    parser = _DDGLiteParser()
    parser.feed(page)
    results = [r for r in parser.results if r.get("url")]
    if not results:  # some builds still use the classic class names
        parser2 = _DDGParser()
        parser2.feed(page)
        results = [r for r in parser2.results if r.get("url")]
    return results[:limit]


def _bing_search(query: str, limit: int) -> list[dict]:
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "setlang": "ar"})
    page = _fetch(url)
    results: list[dict] = []
    for block in page.split('class="b_algo"')[1:]:
        match = re.search(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not match:
            continue
        link = clean_bing_url(html_lib.unescape(match.group(1)))
        title = html_lib.unescape(" ".join(re.sub(r"<[^>]+>", " ", match.group(2)).split()))
        snippet_match = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snippet = ""
        if snippet_match:
            snippet = html_lib.unescape(
                " ".join(re.sub(r"<[^>]+>", " ", snippet_match.group(1)).split())
            )
        # Bing titles are prefixed with the site breadcrumb; drop it when it holds a url.
        if "http" in title[:80] or "›" in title[:80]:
            title = title.split("›")[-1].strip()
        results.append({"url": link, "title": title, "snippet": snippet})
        if len(results) >= limit:
            break
    return results


def _searxng_search(base_url: str, query: str, limit: int) -> list[dict]:
    url = base_url.rstrip("/") + "/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    status, body = get_text(url, BASE_HEADERS, timeout=20)
    if status != 200:
        return []
    try:
        data = json.loads(body)
    except ValueError:
        return []
    return [
        {"url": item.get("url", ""), "title": item.get("title", ""), "snippet": item.get("content", "")}
        for item in (data.get("results") or [])[:limit]
    ]


# --------------------------------------------------------------------- tools


def web_search(args: dict, ctx: ToolContext) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return "ERROR: query مطلوب"
    try:
        limit = int(args.get("limit") or 5)
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(limit, 10))
    region = getattr(ctx.config, "search_region", "wt-wt") if ctx.config else "wt-wt"
    searx = getattr(ctx.config, "searxng_url", "") if ctx.config else ""

    engines = []
    if searx:
        engines.append(("SearXNG", lambda: _searxng_search(searx, query, limit)))
    engines.extend(
        [
            ("DuckDuckGo", lambda: _ddg_search(query, region, limit)),
            ("DuckDuckGo Lite", lambda: _ddg_lite_search(query, limit)),
            ("Bing", lambda: _bing_search(query, limit)),
        ]
    )

    results: list[dict] = []
    errors: list[str] = []
    for name, run in engines:
        try:
            results = run()
        except ProviderError as exc:
            errors.append(f"{name}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - scraping can fail in many ways
            errors.append(f"{name}: {type(exc).__name__}")
            continue
        if results:
            break
    if not results:
        detail = " | ".join(errors[-2:]) if errors else "مفيش نتايج"
        return f"مفيش نتايج لـ «{query}». ({detail})"

    lines = [f"نتايج البحث عن: {query}", ""]
    for index, item in enumerate(results, 1):
        lines.append(f"{index}. {item.get('title') or '(بدون عنوان)'}")
        lines.append(f"   {item.get('url')}")
        snippet = (item.get("snippet") or "").strip()
        if snippet:
            lines.append(f"   {snippet[:300]}")
    return "\n".join(lines)


def web_fetch(args: dict, ctx: ToolContext) -> str:
    url = str(args.get("url") or "").strip()
    if not url:
        return "ERROR: url مطلوب"
    if not re.match(r"^https?://", url):
        url = "https://" + url
    try:
        status, html = get_text(url, BASE_HEADERS, timeout=30)
    except ProviderError as exc:
        return f"ERROR: تعذر تحميل الصفحة: {exc}"
    if status >= 400:
        return f"ERROR: الصفحة ردت بحالة {status}"
    text = html_to_text(html)
    if not text:
        return "الصفحة ملهاش نص مقروء (يمكن محتاجة JavaScript)."
    if len(text) > 7000:
        text = text[:7000] + "\n…(تم اختصار الصفحة)"
    return f"محتوى {url}:\n\n{text}"


def build_tools() -> list[Tool]:
    return [
        Tool(
            name="web_search",
            description="بحث في الويب (DuckDuckGo/Bing). يرجع عناوين وروابط ومقتطفات.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "نص البحث"},
                    "limit": {"type": "integer", "description": "عدد النتايج من 1 لـ 10، الافتراضي 5"},
                },
                "required": ["query"],
            },
            handler=web_search,
        ),
        Tool(
            name="web_fetch",
            description="تحميل صفحة ويب وقراءة نصها كامل.",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string", "description": "رابط الصفحة"}},
                "required": ["url"],
            },
            handler=web_fetch,
        ),
    ]
