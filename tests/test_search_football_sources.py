import unittest
import json
from unittest.mock import patch

from tools.search_football_sources import (LIST_QUERIES, QUERIES, canonical_list_source, canonical_source,
                                           searched_source_id, search_combined_lists, search_publisher_lists, search_sources)


class FootballSourceSearchTests(unittest.TestCase):
    def test_targeted_publisher_search_keeps_only_plausible_player_lists(self):
        entries = [
            {'type': 'post', 'subtype': 'post', 'title': 'The five players to score in two finals',
             'url': 'https://thefootballfaithful.com/five-final-scorers/?tracking=yes'},
            {'type': 'post', 'subtype': 'post', 'title': 'Five top players to watch',
             'url': 'https://thefootballfaithful.com/players-to-watch/'},
            {'type': 'post', 'subtype': 'post', 'title': 'The only players to score',
             'url': 'https://evil.example/private'},
        ]
        def fetch(url, **kwargs):
            self.assertIn('players+to+score+world+cup', url)
            self.assertEqual(kwargs['allowed_hosts'], ['thefootballfaithful.com'])
            return json.dumps(entries).encode(), 'utf-8'
        self.assertEqual(search_publisher_lists(LIST_QUERIES[0], fetch=fetch),
                         ['https://thefootballfaithful.com/five-final-scorers/'])
        for source in ('https://thefootballfaithful.com/wp-json/wp/v2/users',
                       'https://thefootballfaithful.com.evil.example/article/',
                       'https://thefootballfaithful.com:444/article/'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                canonical_list_source(source)

    def test_combined_search_prioritises_targeted_articles_and_handles_unavailable_search(self):
        first = 'https://thefootballfaithful.com/a-valid-list/'
        second = 'https://www.bbc.com/sport/football/example'
        with patch('tools.search_football_sources.search_publisher_lists', return_value=[first]), \
             patch('tools.search_football_sources.search_list_sources', return_value=[first, second]):
            self.assertEqual(search_combined_lists(LIST_QUERIES[0]), [first, second])
        with patch('tools.search_football_sources.search_publisher_lists', side_effect=OSError('unavailable')), \
             patch('tools.search_football_sources.search_list_sources', return_value=[second]):
            self.assertEqual(search_combined_lists(LIST_QUERIES[0]), [second])

    def test_only_official_https_results_are_returned_without_tracking_parameters(self):
        def api(params, *, timeout_sec):
            if params["action"] == "query":
                self.assertEqual(params["sroffset"], 4)
                return {"query": {"search": [{"title": "Football player"}]}}
            return {"parse": {"externallinks": ["https://www.uefa.com/news/a?tracking=1&x=2",
                    "https://www.uefa.com/news/a", {"*": "https://www.premierleague.com/en/news/123"},
                    "https://www.uefa.com.evil.example/news", "http://inside.fifa.com/news"]}}
        result = search_sources(QUERIES[0], offset=4, api=api)
        self.assertEqual(result, ["https://www.uefa.com/news/a", "https://www.premierleague.com/en/news/123"])
        self.assertEqual(searched_source_id(result[0]), searched_source_id(result[0] + "?tracking=1"))

    def test_userinfo_private_addresses_and_nonstandard_ports_are_rejected(self):
        for url in ("https://www.uefa.com@evil.example/a", "https://127.0.0.1/a",
                    "https://www.uefa.com:444/a", "https://inside.fifa.com\n.evil.example/a",
                    "https://inside.fifa.com/fifa-rankings/world-ranking/men"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_source(url)

    def test_news_sources_are_limited_to_football_article_paths(self):
        self.assertEqual(canonical_source("https://www.bbc.co.uk/sport/football/articles/example?x=1"),
                         "https://www.bbc.co.uk/sport/football/articles/example")
        self.assertEqual(canonical_source("https://www.theguardian.com/football/2020/example"),
                         "https://www.theguardian.com/football/2020/example")
        for url in ("https://www.bbc.co.uk/news/article", "https://www.bbc.co.uk/sport/football/",
                    "https://www.theguardian.com/world/2020/example"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_source(url)

    def test_unapproved_queries_do_not_fetch(self):
        with self.assertRaises(ValueError):
            search_sources("private user query", api=self.fail)

    def test_topic_search_skips_unrelated_wikipedia_results(self):
        parsed = []
        def api(params, *, timeout_sec):
            if params["action"] == "query":
                return {"query": {"search": [{"title": "Unrelated player", "snippet": "Brazilian footballer"},
                                             {"title": "Scotland football", "snippet": "Scottish footballer"}]}}
            parsed.append(params["page"])
            return {"parse": {"externallinks": ["https://www.scottishfa.co.uk/news/example"]}}
        result = search_sources(QUERIES[3], api=api)
        self.assertEqual(parsed, ["Scotland football"])
        self.assertEqual(result, ["https://www.scottishfa.co.uk/news/example"])
