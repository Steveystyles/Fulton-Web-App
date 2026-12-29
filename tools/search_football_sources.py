"""Find football articles from a narrow publisher allowlist via public references."""
import hashlib
from urllib.parse import urlencode, urlsplit, urlunsplit
import json
import re

from safe_http import fetch_public_bytes
from quiz_evidence import USER_AGENT

from quiz_evidence import wikipedia_api_payload


TRUSTED_HOSTS = frozenset({"www.uefa.com", "inside.fifa.com", "www.premierleague.com",
                           "www.fifa.com", "www.scottishfa.co.uk", "www.thefa.com",
                           "www.bbc.co.uk", "www.bbc.com", "news.bbc.co.uk", "www.theguardian.com"})
QUERIES = (
    "football player unusual career records competitions",
    "world cup football player unusual records goals",
    "english premier league player career records goals",
    "Scotland footballer Scottish Cup career history",
)
QUERY_HINTS = (
    ("football", "soccer"),
    ("world cup",),
    ("premier league",),
    ("scotland", "scottish"),
)


def canonical_source(url):
    if not isinstance(url, str) or len(url) > 1200 or any(ord(char) < 32 for char in url):
        raise ValueError("Invalid football source URL.")
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname not in TRUSTED_HOSTS or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443) or not parsed.path.startswith("/")):
            raise ValueError("Football source is not an allowed official publisher.")
        path = parsed.path.casefold()
        if parsed.hostname in {"www.bbc.co.uk", "www.bbc.com"}:
            is_article = path.startswith("/sport/football/") and len(path) > len("/sport/football/")
        elif parsed.hostname == "news.bbc.co.uk":
            is_article = path.startswith("/sport1/hi/football/") and len(path) > len("/sport1/hi/football/")
        elif parsed.hostname == "www.theguardian.com":
            is_article = path.startswith("/football/") and len(path) > len("/football/")
        else:
            is_article = "/news/" in path or "/articles/" in path
        if not is_article:
            raise ValueError("Football source is not a news or records article.")
    except ValueError:
        raise ValueError("Football source is not an allowed official publisher.") from None
    return urlunsplit(("https", parsed.hostname, parsed.path, "", ""))


def searched_source_id(url):
    canonical = canonical_source(url)
    return "search-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]


def search_sources(query, *, offset=0, api=wikipedia_api_payload):
    if query not in QUERIES:
        raise ValueError("Unknown football discovery query.")
    if type(offset) is not int or not 0 <= offset <= 400:
        raise ValueError("Invalid football search offset.")
    payload = api({"action": "query", "list": "search", "srsearch": query, "srnamespace": 0,
                   "srlimit": 4, "sroffset": offset, "format": "json", "formatversion": 2}, timeout_sec=8)
    query_data = payload.get("query") if isinstance(payload, dict) else None
    entries = query_data.get("search", []) if isinstance(query_data, dict) else []
    if not isinstance(entries, list):
        return []
    results = []
    for entry in entries[:4]:
        title = entry.get("title") if isinstance(entry, dict) else None
        if not isinstance(title, str) or not title.strip() or len(title) > 220:
            continue
        description = entry.get("snippet", "")
        text = (title + " " + (description if isinstance(description, str) else "")).casefold()
        if not any(hint in text for hint in QUERY_HINTS[QUERIES.index(query)]):
            continue
        if "footballer" not in text and "football player" not in text and "soccer player" not in text:
            continue
        try:
            page = api({"action": "parse", "page": title, "prop": "externallinks",
                        "format": "json", "formatversion": 2}, timeout_sec=8)
        except (ValueError, RuntimeError, OSError):
            continue
        parsed = page.get("parse") if isinstance(page, dict) else None
        links = parsed.get("externallinks", []) if isinstance(parsed, dict) else []
        if not isinstance(links, list):
            continue
        for link in links:
            raw = link if isinstance(link, str) else link.get("*", "") if isinstance(link, dict) else ""
            try:
                source = canonical_source(raw)
            except ValueError:
                continue
            if source not in results:
                results.append(source)
            if len(results) >= 12:
                return results
    return results


LIST_QUERIES = (
    "football world cup records goalscorers",
    "football champions league final player records",
    "football premier league player records goals",
    "football international records players",
)


def search_list_sources(query, *, offset=0, api=wikipedia_api_payload):
    """Find independent football references linked from relevant record pages."""
    if query not in LIST_QUERIES or type(offset) is not int or not 0 <= offset <= 400:
        raise ValueError("Invalid football list search.")
    payload = api({"action": "query", "list": "search", "srsearch": query, "srnamespace": 0,
                   "srlimit": 4, "sroffset": offset, "format": "json", "formatversion": 2}, timeout_sec=8)
    query_data = payload.get("query") if isinstance(payload, dict) else None
    entries = query_data.get("search", []) if isinstance(query_data, dict) else []
    if not isinstance(entries, list):
        return []
    results = []
    for entry in entries[:4]:
        title = entry.get("title") if isinstance(entry, dict) else None
        if not isinstance(title, str) or not title.strip() or len(title) > 220:
            continue
        description = entry.get("snippet", "")
        text = (title + " " + (description if isinstance(description, str) else "")).casefold()
        if not any(term in text for term in ("football", "soccer", "world cup", "premier league", "champions league")):
            continue
        try:
            page = api({"action": "parse", "page": title, "prop": "externallinks",
                        "format": "json", "formatversion": 2}, timeout_sec=8)
        except (ValueError, RuntimeError, OSError):
            continue
        parsed = page.get("parse") if isinstance(page, dict) else None
        links = parsed.get("externallinks", []) if isinstance(parsed, dict) else []
        if not isinstance(links, list):
            continue
        for link in links:
            raw = link if isinstance(link, str) else link.get("*", "") if isinstance(link, dict) else ""
            try:
                source = canonical_source(raw)
            except ValueError:
                continue
            if source not in results:
                results.append(source)
            if len(results) >= 12:
                return results
    return results


def canonical_list_source(url):
    """Allow the existing trusted publishers plus a narrow editorial article host."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme == 'https' and parsed.hostname == 'thefootballfaithful.com'
                and parsed.username is None and parsed.password is None and parsed.port in (None, 443)
                and re.fullmatch(r'/[a-z0-9][a-z0-9-]{2,180}/?', parsed.path, re.I)):
            return urlunsplit(('https', parsed.hostname, parsed.path, '', ''))
    except (TypeError, ValueError):
        raise ValueError('Invalid football list source.') from None
    return canonical_source(url)


def search_publisher_lists(query, *, offset=0, fetch=fetch_public_bytes):
    """Search a bounded public editorial index for potential player record articles."""
    if query not in LIST_QUERIES or type(offset) is not int or not 0 <= offset <= 400:
        raise ValueError('Invalid publisher list search.')
    targeted_queries = ('players to score world cup', 'players win champions league',
                        'players score premier league', 'only players international football')
    params = urlencode({'search': targeted_queries[LIST_QUERIES.index(query)], 'per_page': 20,
                        'page': offset // 4 + 1, 'type': 'post', 'subtype': 'post'})
    url = 'https://thefootballfaithful.com/wp-json/wp/v2/search?' + params
    body, charset = fetch(url, timeout=8, max_bytes=300000,
                          headers={'User-Agent': USER_AGENT}, allowed_hosts=['thefootballfaithful.com'])
    try:
        payload = json.loads(body.decode(charset))
    except (ValueError, UnicodeError, LookupError):
        raise ValueError('Unreadable publisher search response.') from None
    if not isinstance(payload, list):
        raise ValueError('Invalid publisher search response.')
    results = []
    for entry in payload[:20]:
        if not isinstance(entry, dict) or entry.get('type') != 'post' or entry.get('subtype') != 'post':
            continue
        title = entry.get('title')
        if (not isinstance(title, str) or not re.search(r'\bplayers?\b', title, re.I)
                or not re.search(r'\b(?:only|all|every|players? to|players? who|players? with|players? (?:in|from))\b', title, re.I)
                or re.search(r'\b(?:best|worst|favourite|favorite|ranking|ranked|power rankings|top|watch|forgot)\b', title, re.I)):
            continue
        try:
            source = canonical_list_source(entry.get('url'))
        except ValueError:
            continue
        if urlsplit(source).hostname == 'thefootballfaithful.com' and source not in results:
            results.append(source)
    return results[:12]


def search_combined_lists(query, *, offset=0):
    """Prefer targeted editorial search, then add allowed public reference links."""
    try:
        targeted = search_publisher_lists(query, offset=offset)
    except (ValueError, RuntimeError, OSError):
        targeted = []
    try:
        referenced = search_list_sources(query, offset=offset)
    except (ValueError, RuntimeError, OSError):
        referenced = []
    return list(dict.fromkeys([*targeted, *referenced]))[:20]
