"""Bounded single-player records; each uniqueness claim has a named source."""
from daily_challenge_bank import answers, question


RECORDS = {
    "vasovic-losing-finals": {
        "topic": "european-cup-player-records",
        "prompt": ("Name the only player who, by 2020, had scored in European Cup finals "
                   "for two different losing teams."),
        "answer": "Velibor Vasović", "aliases": {"Velibor Vasović": "Vasović"},
        "source": "https://www.uefa.com/uefachampionsleague/news/0250-0c511bb99d95-5e1624f9caa1-1000--records-ronaldo-and-messi-have-not-broken-yet/",
        "promptAnchors": ("2020", "scor", "european cup", "finals", "two", "different", "losing"),
        "sourceAnchors": ("velibor vasović", "only player to strike in European Cup finals in two different losing causes",
                          "partizan in 1966", "ajax in 1969"),
    },
    "finnan-career": {
        "topic": "football-player-career",
        "prompt": ("Name the only player who, as of 2018, had played in the World Cup, "
                   "Champions League, UEFA Cup, Intertoto Cup, La Liga and the top five tiers of English league football."),
        "answer": "Steve Finnan", "aliases": {},
        "source": "https://www.thefootballhistorian.com/post/steve-finnan",
        "promptAnchors": ("2018", "five", "english", "la liga", "intertoto", "uefa cup", "champions league", "world cup"),
        "sourceAnchors": ("steve finnan", "only player to have played in the world cup", "champions league",
                          "uefa cup", "intertoto cup", "top five tiers", "la liga"),
    },
    "giggs-first-21": {
        "topic": "premier-player-records",
        "prompt": ("Name the only player to have scored in each of the first 21 Premier League seasons, from 1992–93 "
                   "through 2012–13."),
        "answer": "Ryan Giggs", "aliases": {},
        "source": "https://www.premierleague.com/en/news/62694",
        "promptAnchors": ("scor", "first 21", "premier league"),
        "sourceAnchors": ("ryan giggs", "unique feat of scoring in each of the first 21 seasons of the premier league"),
    },
    "pele-three-world-cups": {
        "topic": "world-player-records",
        "prompt": ("Name the only player who had won the men's FIFA World Cup three times as of 2022."),
        "answer": "Pelé", "aliases": {},
        "source": "https://inside.fifa.com/en/organisation/news/pele-immortal-forever-with-us",
        "promptAnchors": ("2022", "men's", "world cup", "three", "won"),
        "sourceAnchors": ("pele", "only player ever to have won three world cups"),
    },
    "ronaldo-three-finals": {
        "topic": "champions-player-records",
        "prompt": ("Name the only man who, as of 2024, had scored in three separate "
                   "men's UEFA Champions League finals."),
        "answer": "Cristiano Ronaldo", "aliases": {},
        "source": "https://www.uefa.com/uefachampionsleague/news/0290-1bba8222dbee-c67bbff473ca-1000--cristiano-ronaldo-honoured-as-uefa-champions-league-all-/",
        "promptAnchors": ("2024", "only", "scor", "three", "champions league", "final", "men's"),
        "sourceAnchors": ("cristiano ronaldo", "only player to have scored in three separate champions league finals"),
    },
    "seedorf-three-clubs": {
        "topic": "champions-player-records",
        "prompt": ("Name the only man who, as of 2022, had won the men's UEFA Champions League "
                   "with three different clubs."),
        "answer": "Clarence Seedorf", "aliases": {},
        "source": "https://www.uefa.com/uefachampionsleague/news/0250-0e886c882ffd-36cd0c025d66-1000--why-seedorf-is-one-of-a-kind/",
        "promptAnchors": ("2022", "only", "won", "three", "different", "champions league", "men's"),
        "sourceAnchors": ("clarence seedorf", "only player to have won the uefa champions league with three different teams"),
    },
}


def single_reference(key, level=3):
    record = RECORDS[key]
    item = question("pool-single-" + key, level, "football", record["topic"],
                    record["prompt"], answers([record["answer"]], record["aliases"]), record["source"])
    item.update(mode="pool", format="single", required=1,
                explanation="A source-linked historical record, bounded by the question's date and scope.")
    evidence = [{"answer": record["answer"], "sources": [{"source_url": record["source"],
                "title": "Curated description of a source-linked record",
                "snippet": "The source must be checked independently before approval.",
                "excerpt": f"Curated record: {record['prompt']} Answer: {record['answer']}."}]}]
    return item, evidence, record["promptAnchors"]
