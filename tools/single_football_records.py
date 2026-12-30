"""Bounded single-player records; each uniqueness claim has a named source."""
from daily_challenge_bank import answers, question


LEGACY_EXPLANATION = "A source-linked historical record, bounded by the question's date and scope."

RECORDS = {
    "vasovic-losing-finals": {
        "topic": "european-cup-player-records",
        "prompt": ("Name the only player who, by 2020, had scored in European Cup finals "
                   "for two different losing teams."),
        "answer": "Velibor Vasović", "aliases": {"Velibor Vasović": "Vasović"},
        "explanation": ("Vasović put Partizan ahead in the 1966 final, but Real Madrid came back to win 2–1. "
                        "In 1969 he scored a penalty for Ajax, who lost 4–1 to AC Milan."),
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
        "explanation": ("Finnan started at Welling United in the fifth tier. He played in all three Football "
                        "League divisions on his way to the Premier League with Fulham. He played in the "
                        "Intertoto Cup and UEFA Cup for Fulham, the Champions League for Liverpool and La Liga "
                        "for Espanyol. He also played for Ireland at the 2002 World Cup."),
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
        "explanation": ("Giggs scored for Manchester United in every Premier League season from 1992–93 "
                        "to 2012–13. He played again in 2013–14 but went the whole season without a league goal."),
        "source": "https://www.premierleague.com/en/news/62694",
        "promptAnchors": ("scor", "first 21", "premier league"),
        "sourceAnchors": ("ryan giggs", "unique feat of scoring in each of the first 21 seasons of the premier league"),
    },
    "pele-three-world-cups": {
        "topic": "world-player-records",
        "prompt": ("Name the only player who had won the men's FIFA World Cup three times as of 2022."),
        "answer": "Pelé", "aliases": {},
        "explanation": ("Pelé won with Brazil in 1958, 1962 and 1970. He scored twice in the 1958 final "
                        "against Sweden and opened the scoring against Italy in the 1970 final. "
                        "An injury kept him out of the 1962 final."),
        "source": "https://inside.fifa.com/en/organisation/news/pele-immortal-forever-with-us",
        "promptAnchors": ("2022", "men's", "world cup", "three", "won"),
        "sourceAnchors": ("pele", "only player ever to have won three world cups"),
    },
    "ronaldo-three-finals": {
        "topic": "champions-player-records",
        "prompt": ("Name the only man who, as of 2024, had scored in three separate "
                   "men's UEFA Champions League finals."),
        "answer": "Cristiano Ronaldo", "aliases": {},
        "explanation": ("Ronaldo scored for Manchester United against Chelsea in 2008, then for Real Madrid "
                        "against Atlético Madrid in 2014 and Juventus in 2017. He scored twice in the last of those finals."),
        "source": "https://www.uefa.com/uefachampionsleague/news/0290-1bba8222dbee-c67bbff473ca-1000--cristiano-ronaldo-honoured-as-uefa-champions-league-all-/",
        "promptAnchors": ("2024", "only", "scor", "three", "champions league", "final", "men's"),
        "sourceAnchors": ("cristiano ronaldo", "only player to have scored in three separate champions league finals"),
    },
    "seedorf-three-clubs": {
        "topic": "champions-player-records",
        "prompt": ("Name the only man who, as of 2022, had won the men's UEFA Champions League "
                   "with three different clubs."),
        "answer": "Clarence Seedorf", "aliases": {},
        "explanation": ("Seedorf won with Ajax in 1995 and Real Madrid in 1998. He added two more titles "
                        "with AC Milan in 2003 and 2007, giving him four wins with three clubs."),
        "source": "https://www.uefa.com/uefachampionsleague/news/0250-0e886c882ffd-36cd0c025d66-1000--why-seedorf-is-one-of-a-kind/",
        "promptAnchors": ("2022", "only", "won", "three", "different", "champions league", "men's"),
        "sourceAnchors": ("clarence seedorf", "only player to have won the uefa champions league with three different teams"),
    },
}


def single_reference(key, level=3):
    record = RECORDS[key]
    item = question("pool-single-" + key, level, "football", record["topic"],
                    record["prompt"], answers([record["answer"]], record["aliases"]), record["source"])
    item.update(mode="pool", format="single", required=1, explanation=record["explanation"])
    evidence = [{"answer": record["answer"], "sources": [{"source_url": record["source"],
                "title": "Curated description of a source-linked record",
                "snippet": "The source must be checked independently before approval.",
                "excerpt": f"Curated record: {record['prompt']} Answer: {record['answer']}."}]}]
    return item, evidence, record["promptAnchors"]
