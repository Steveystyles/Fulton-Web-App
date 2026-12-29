"""Bounded source evidence shared by discovery and review, independent of AI."""
import hashlib
import json
from datetime import date, datetime
from html import unescape
from html.parser import HTMLParser
import re
import unicodedata

from daily_challenge import normalize
from tools.search_football_sources import canonical_source, searched_source_id


SOURCES = {
    "uefa-oldest": "https://www.uefa.com/uefachampionsleague/news/025f-0ffe52e4d3c1-efe9ce36a2ce-1000--oldest-players-and-scorers/",
    "uefa-scorers": "https://www.uefa.com/uefachampionsleague/news/029d-1ec921147533-ccd82ce1a232-1000--oldest-champions-league-scorers-pepe-david-luiz-francesco/",
    "fifa-youngest": "https://inside.fifa.com/en/tournaments/mens/worldcup/1958sweden/news/behind-the-world-cup-record-pele",
    "premier-milner": "https://www.premierleague.com/en/news/4592633/the-stats-behind-james-milners-incredible-premier-league-career",
    "fifa-chilavert": "https://inside.fifa.com/tournaments/mens/worldcup/2002korea-japan/news/chilavert-goes-for-goal-in-jeju-2925877",
}


class SourceDateParser(HTMLParser):
    """Read publisher date metadata, ignoring unrelated JSON-LD and page text."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta":
            key = (values.get("property") or "").casefold()
            if key in {"article:published_time", "article:modified_time"}:
                self.values.setdefault(key, values.get("content", ""))
            if values.get("id") == "elastic-search":
                try:
                    payload = json.loads(values.get("content", ""))
                    self.values.setdefault("fifa:contentDate", payload.get("contentDate", ""))
                except (TypeError, ValueError, AttributeError):
                    pass
        elif tag == "time" and "date" in (values.get("class") or "").split():
            self.values.setdefault("time:date", values.get("datetime", ""))


def published_source_date(page):
    """Return a publisher-provided date, or None when metadata is unavailable."""
    parser = SourceDateParser()
    parser.feed(page)
    for key in ("article:modified_time", "article:published_time", "fifa:contentDate", "time:date"):
        raw = parser.values.get(key, "")
        try:
            if re.match(r"^\d{4}-\d{2}-\d{2}", raw):
                return date.fromisoformat(raw[:10]).isoformat()
            if raw:
                return datetime.strptime(raw.strip(), "%d %b %Y").date().isoformat()
        except (TypeError, ValueError):
            continue
    return None


def validate_as_of_source_date(prompt, source_date):
    """An as-of claim cannot be later than the publisher's available date."""
    match = re.search(r"\b(?:as of|through|up to|by|until)\s+(?:(\d{1,2})\s+)?(?:([A-Za-z]+)\s+)?((?:18|19|20|21)\d{2})\b", prompt, re.I)
    if not match:
        return
    if not source_date:
        raise ValueError("An as-of question needs a dated publisher source.")
    try:
        dated = date.fromisoformat(source_date)
        year = int(match.group(3))
        month = datetime.strptime(match.group(2)[:3], "%b").month if match.group(2) else 1
        if match.group(1) and not match.group(2):
            raise ValueError("A day requires a month.")
        claimed_date = date(year, month, int(match.group(1) or 1))
    except (TypeError, ValueError):
        raise ValueError("Invalid source date or as-of date.") from None
    if claimed_date > dated:
        raise ValueError("The as-of date is later than the publisher's source date.")


def contains_player_name(text, name):
    """Match complete consecutive name tokens, not a substring of another name."""
    if not isinstance(text, str) or not isinstance(name, str):
        return False
    def tokens(value):
        normalized = unicodedata.normalize("NFKD", value.casefold())
        ascii_text = "".join(char for char in normalized if not unicodedata.combining(char))
        return re.findall(r"[a-z0-9]+", ascii_text)
    haystack, needle = tokens(text), tokens(name)
    return bool(needle) and any(haystack[i:i + len(needle)] == needle
                                for i in range(len(haystack) - len(needle) + 1))


def valid_reviewed_surname(name, surname):
    """Only an entire trailing name component may be proposed as a surname."""
    if not isinstance(name, str) or not isinstance(surname, str):
        return False
    parts = name.split()
    suffix = surname.split()
    return (len(parts) > len(suffix) >= 1 and len(normalize(surname)) >= 2
            and all(normalize(a) == normalize(b) for a, b in zip(parts[-len(suffix):], suffix)))


def resolve_source(source_id, source_url=None):
    """Resolve fixed or searched sources without trusting a model-supplied host."""
    if not isinstance(source_id, str):
        raise ValueError("Unknown discovery source.")
    if source_id in SOURCES:
        source = SOURCES[source_id]
        if source_url is not None and source_url != source:
            raise ValueError("Discovery source does not match its registered key.")
        return source
    if not source_id.startswith("search-"):
        raise ValueError("Unknown discovery source.")
    canonical = canonical_source(source_url)
    if canonical != source_url or searched_source_id(canonical) != source_id:
        raise ValueError("Searched source does not match its registered key.")
    return canonical


def source_passages(page):
    paragraphs = re.findall(r"<p\b[^>]*>(.*?)</p\s*>", page, re.I | re.S)
    matches = []
    for raw in paragraphs:
        text = " ".join(unescape(re.sub(r"<[^>]+>", " ", raw)).split())
        if 35 <= len(text) <= 1000 and re.search(
                r"\b(record|oldest|youngest|only|first|scored|final|career|debut|played|won|captain|goals)\b",
                text, re.I):
            if text not in matches:
                matches.append(text)
    return matches[:24]


def validate_discovery_metadata(item):
    """Check approved source identity and the bounded question structure."""
    source_id = item.get("sourceId")
    quote, prompt = item.get("sourceQuote"), item.get("prompt")
    answers = item.get("answers")
    source = resolve_source(source_id, item.get("source"))
    if (item.get("format") != "single" or item.get("mode") != "pool"
            or item.get("category") != "football" or item.get("topic") != "football-records"
            or item.get("required") != 1 or not isinstance(answers, list) or len(answers) != 1
            or not isinstance(answers[0], dict) or not isinstance(answers[0].get("aliases"), list)
            or not isinstance(answers[0].get("name"), str) or not 2 <= len(answers[0]["name"].strip()) <= 100
            or len(answers[0]["aliases"]) > 1
            or any(not valid_reviewed_surname(answers[0]["name"], alias) for alias in answers[0]["aliases"])
            or not isinstance(prompt, str) or not 12 <= len(prompt.strip()) <= 300
            or not re.match(r"^(who|which)\b", prompt.strip(), re.I) or not prompt.endswith("?")
            or not isinstance(quote, str) or not 8 <= len(quote.split()) <= 24):
        raise ValueError("Invalid reviewed discovery question.")
    expected = "ai-discovery-" + hashlib.sha256((source + prompt).encode("utf-8")).hexdigest()[:20]
    if item.get("id") != expected or contains_player_name(prompt, answers[0]["name"]):
        raise ValueError("The discovery question identity or answer changed.")
    if not contains_player_name(quote, answers[0]["name"]):
        raise ValueError("The quoted source does not name the answer.")
    if re.search(r"\b(only|sole|unique)\b", prompt, re.I) and not re.search(r"\b(only|sole|unique)\b", quote, re.I):
        raise ValueError("The quotation does not support a uniqueness claim.")
    return source_id


def validate_discovery_question(item, page):
    """Check the metadata and exact quotation against the approved source."""
    source_id = validate_discovery_metadata(item)
    quote = item["sourceQuote"]
    current_date = published_source_date(page)
    if item.get("sourceDate") and item["sourceDate"] != current_date:
        raise ValueError("The publisher's source date has changed.")
    validate_as_of_source_date(item["prompt"], current_date)
    if not any(quote.casefold() in " ".join(p.split()).casefold() for p in source_passages(page)):
        raise ValueError("The quoted passage is no longer present in the published source.")
    return {"passed": True, "source": resolve_source(source_id, item["source"]), "checkedAnswers": 1,
            "kind": "human-reviewed-source-quotation"}
