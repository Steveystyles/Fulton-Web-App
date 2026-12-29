"""Recheck reviewed list discoveries against their two published sources."""
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit

from daily_challenge import validate_bank
from tools.discovery_evidence import contains_player_name, published_source_date, valid_reviewed_surname
from tools.discover_football_lists import source_lists, validate_question


class VisibleText(HTMLParser):
    """Collect page text outside head, scripts and explicitly hidden elements."""
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
            'param', 'source', 'track', 'wbr'}
    HIDDEN = {'head', 'script', 'style', 'noscript', 'template'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        attrs = dict(attrs)
        style = attrs.get('style') or ''
        is_hidden = (tag in self.HIDDEN or 'hidden' in attrs or (attrs.get('aria-hidden') or '').casefold() == 'true'
                     or re.search(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)', style, re.I))
        if self.hidden or is_hidden:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag not in self.VOID and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def checked_source(source):
    # Individually reviewed articles outside the discovery publisher list.
    if source in {
        'https://www.footballtransfers.com/us/transfer-news/uk-premier-league/2021/03/'
        'aguero-shearer-and-the-most-hat-tricks-in-premier-league-history-us',
        'https://punditfeed.com/lists/journeymen-scored-for-six-or-more-premier-league-clubs/',
        'https://utddistrict.co.uk/sir-alex-ferguson-believes-fantastic-manchester-united-'
        'stars-country-are-favourites-to-win-2026-world-cup/19/12/2025/',
        'https://www.flashscore.co.uk/news/football-champions-league-bellingham-joins-exclusive-list-'
        'after-champions-league-victory/jTzFN0LE/',
    }:
        return source
    from tools.maintain_list_research import source_allowed
    return source_allowed(source)


def validate_metadata(question):
    if not isinstance(question, dict):
        raise ValueError('Invalid reviewed list question.')
    digest = question.get('researchDigest')
    source = checked_source(question.get('source'))
    corroboration = checked_source(question.get('corroborationSource'))
    def publisher(url):
        host = urlsplit(url).hostname
        if host in {'www.bbc.co.uk', 'www.bbc.com', 'news.bbc.co.uk'}:
            return 'bbc'
        if host in {'www.fifa.com', 'inside.fifa.com'}:
            return 'fifa'
        return host
    if publisher(source) == publisher(corroboration):
        raise ValueError('The corroborating source must use a different publisher host.')
    if (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)
            or question.get('id') != 'ai-list-' + digest[:24]
            or question.get('topic') != 'football-list-discovery' or question.get('category') != 'football'
            or question.get('mode') != 'pool' or question.get('format') == 'single'):
        raise ValueError('The reviewed list identity changed.')
    validate_bank([question])
    group = question.get('sourceList')
    if (not isinstance(group, dict) or not isinstance(group.get('heading'), str)
            or not isinstance(group.get('items'), list) or not 2 <= len(group['items']) <= 20
            or any(not isinstance(item, str) or not 4 <= len(item) <= 300 for item in group['items'])):
        raise ValueError('The recorded source list is invalid.')
    answers = question['answers']
    raw = {'listIndex': 0, 'prompt': question['prompt'], 'scopeNote': question.get('scopeNote', ''),
           'answers': [{'itemIndex': i, 'name': a['name']} for i, a in enumerate(answers)]}
    reconstructed = validate_question(raw, [group], question.get('sourceDate'))
    if [a['name'] for a in reconstructed['answers']] != [a['name'] for a in answers]:
        raise ValueError('The reviewed answer pool changed.')
    for answer in answers:
        aliases = answer['aliases']
        if len(aliases) > 1:
            raise ValueError('Only one reviewed surname may be used for each player.')
        if aliases:
            surname = aliases[0]
            matches = [other['name'] for other in answers if valid_reviewed_surname(other['name'], surname)]
            if not valid_reviewed_surname(answer['name'], surname) or matches != [answer['name']]:
                raise ValueError('A surname is ambiguous or is not a complete name ending.')
    return source, corroboration


def verify_question(question, primary_page, corroboration_page):
    source, corroboration = validate_metadata(question)
    if (published_source_date(primary_page) != question['sourceDate']
            or question['sourceList'] not in source_lists(primary_page)):
        raise ValueError('The reviewed primary source list or its date changed.')
    parser = VisibleText()
    parser.feed(corroboration_page)
    text = ' '.join(parser.parts)
    if any(not contains_player_name(text, answer['name']) for answer in question['answers']):
        raise ValueError('The independent source text does not mention every player.')
    return {'passed': True, 'kind': 'human-reviewed-source-list', 'source': source,
            'corroborationSource': corroboration, 'checkedAnswers': len(question['answers'])}
