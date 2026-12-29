"""Small, complete general-knowledge lists checked against named public records.

The model writes wording only. Source lists and answer counts stay in this file.
"""
from daily_challenge_bank import answers, question


CANADA = "https://our-languages.canada.ca/en/writing-tips-plus/abbreviations-canadian-provinces-and-territories"
GREAT_LAKES = "https://www.canada.ca/en/canada-water-agency/freshwater-ecosystem-initiatives/great-lakes/great-lakes-protection/maps/drainage-basin.html"
GALILEAN = "https://www.nasa.gov/wp-content/uploads/2009/12/moons_of_jupiter_lithograph.pdf#page=2"
PLANETS = "https://science.nasa.gov/solar-system/planets/"
GERMANY = "https://www.deutschland.de/en/germany-facts-information-figures-worth-knowing"
AUSTRALIA = "https://www.abs.gov.au/statistics/standards/australian-statistical-geography-standard-asgs/edition-4-july-2026-june-2031/main-structure-and-greater-capital-city-statistical-areas/australia-and-stateterritory"
NOBLE_GASES = "https://edu.rsc.org/infographics/looking-at-groups-1-7-and-0-on-the-periodic-table/4020691.article"
COLONIES = "https://www.archives.gov/research/land/land-records"
SOUTH_AMERICA = "https://digitallibrary.un.org/record/4025087/files/1386802EN.pdf#page=277"
ZODIAC = "https://www.si.edu/es/node/677077"
UK_PARKS = "https://www.newforestnpa.gov.uk/document/uk-national-parks-map/"
MOON_PHASES = "https://science.nasa.gov/moon/moon-phases/"
SI_UNITS = "https://www.bipm.org/en/measurement-units/si-base-units"
PLANETS_WITHOUT_MOONS = "https://science.nasa.gov/solar-system/solar-system-facts/"
GREAT_LAKES_STATES = "https://www.epa.gov/gliclearinghouse/about-great-lakes-initiative"
ENGLISH_REGIONS = "https://www.ons.gov.uk/businessindustryandtrade/internationaltrade/bulletins/internationaltradeinuknationsregionsandcities/latest"

PROVINCES = ("Alberta", "British Columbia", "Manitoba", "New Brunswick",
             "Newfoundland and Labrador", "Nova Scotia", "Ontario", "Prince Edward Island",
             "Quebec", "Saskatchewan")
TERRITORIES = ("Northwest Territories", "Nunavut", "Yukon")

# key, level, topic, reference prompt, complete answers, source, scope anchors
RECORDS = (
    ("canadian-provinces-territories", 0, "canadian-regions",
     "Name as many provinces and territories of Canada as you can.",
     (*PROVINCES, *TERRITORIES), CANADA, ("canad", "province", "territor")),
    ("german-states", 0, "german-states",
     "Name as many federal states of Germany as you can.",
     ("Baden-Württemberg", "Bavaria", "Berlin", "Brandenburg", "Bremen", "Hamburg",
      "Hesse", "Mecklenburg-Western Pomerania", "Lower Saxony", "North Rhine-Westphalia",
      "Rhineland-Palatinate", "Saarland", "Saxony", "Saxony-Anhalt", "Schleswig-Holstein",
      "Thuringia"), GERMANY, ("german", "state")),
    ("original-us-colonies", 0, "original-us-colonies",
     "Name as many of the original thirteen American colonies as you can, using their present-day state names.",
     ("Delaware", "Pennsylvania", "New Jersey", "Georgia", "Connecticut", "Massachusetts",
      "Maryland", "South Carolina", "New Hampshire", "Virginia", "New York",
      "North Carolina", "Rhode Island"), COLONIES, ("original", "thirteen", "colon", "state")),
    ("south-american-countries", 0, "south-america",
     "Name as many sovereign countries in South America as you can.",
     ("Argentina", "Bolivia", "Brazil", "Chile", "Colombia", "Ecuador", "Guyana",
      "Paraguay", "Peru", "Suriname", "Uruguay", "Venezuela"),
     SOUTH_AMERICA, ("sovereign", "south america")),
    ("chinese-zodiac-animals", 0, "chinese-zodiac",
     "Name as many animals of the Chinese zodiac as you can.",
     ("Rat", "Ox", "Tiger", "Rabbit", "Dragon", "Snake", "Horse", "Goat",
      "Monkey", "Rooster", "Dog", "Pig"), ZODIAC, ("chinese", "zodiac", "animal")),
    ("uk-national-parks", 0, "uk-national-parks",
     "Name as many UK National Parks as you can.",
     ("Cairngorms", "Loch Lomond and the Trossachs", "Northumberland", "Lake District",
      "North York Moors", "Yorkshire Dales", "Peak District", "The Broads", "Snowdonia",
      "Pembrokeshire Coast", "Brecon Beacons", "Exmoor", "Dartmoor",
      "New Forest", "South Downs"), UK_PARKS, ("uk", "national park")),
    ("canadian-provinces", 1, "canadian-provinces",
     "Name as many Canadian provinces as you can.",
     PROVINCES, CANADA, ("canad", "province")),
    ("australian-mainland-regions", 1, "australian-regions",
     "Name as many Australian states and self-governing mainland territories as you can.",
     ("New South Wales", "Victoria", "Queensland", "South Australia", "Western Australia",
      "Tasmania", "Northern Territory", "Australian Capital Territory"),
     AUSTRALIA, ("austral", "state", "territor", "self-governing", "mainland")),
    ("solar-system-planets", 1, "solar-system-planets",
     "Name as many planets in our Solar System as you can.",
     ("Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune"),
     PLANETS, ("planet", "solar system")),
    ("moon-phases", 1, "moon-phases",
     "Name as many phases of Earth's Moon as you can.",
     ("New Moon", "Waxing Crescent", "First Quarter", "Waxing Gibbous", "Full Moon",
      "Waning Gibbous", "Third Quarter", "Waning Crescent"),
     MOON_PHASES, ("earth", "moon", "phase")),
    ("great-lakes-states", 1, "great-lakes-states",
     "Name as many US states in the Great Lakes watershed as you can.",
     ("Minnesota", "Wisconsin", "Illinois", "Indiana", "Michigan", "Ohio",
      "Pennsylvania", "New York"), GREAT_LAKES_STATES, ("us state", "great lakes", "watershed")),
    ("english-regions", 1, "english-regions",
     "Name as many statistical regions of England as you can.",
     ("East of England", "East Midlands", "London", "North East", "North West",
      "South East", "South West", "West Midlands", "Yorkshire and the Humber"),
     ENGLISH_REGIONS, ("statistical", "region", "england")),
    ("great-lakes", 2, "great-lakes",
     "Name as many of North America's Great Lakes as you can.",
     ("Lake Superior", "Lake Michigan", "Lake Huron", "Lake Erie", "Lake Ontario"),
     GREAT_LAKES, ("north america", "great lakes")),
    ("galilean-moons", 2, "galilean-moons",
     "Name as many Galilean moons of Jupiter as you can.",
     ("Io", "Europa", "Ganymede", "Callisto"), GALILEAN, ("galilean", "jupiter")),
    ("natural-noble-gases", 2, "noble-gases",
     "Name as many naturally occurring noble gases as you can.",
     ("Helium", "Neon", "Argon", "Krypton", "Xenon", "Radon"),
     NOBLE_GASES, ("natural", "noble gas")),
    ("terrestrial-planets", 2, "terrestrial-planets",
     "Name as many terrestrial planets in our Solar System as you can.",
     ("Mercury", "Venus", "Earth", "Mars"), PLANETS, ("terrestrial", "planet", "solar system")),
    ("si-base-units", 2, "si-base-units",
     "Name as many SI base units as you can.",
     ("Second", "Metre", "Kilogram", "Ampere", "Kelvin", "Mole", "Candela"),
     SI_UNITS, ("si", "base unit")),
    ("recognised-dwarf-planets", 2, "dwarf-planets",
     "Name as many officially recognised dwarf planets in our Solar System as you can.",
     ("Ceres", "Pluto", "Haumea", "Makemake", "Eris"),
     PLANETS, ("official", "dwarf planet", "solar system")),
    ("canadian-territories", 3, "canadian-territories",
     "Name as many Canadian territories as you can.",
     TERRITORIES, CANADA, ("canad", "territor")),
    ("gas-giants", 3, "gas-giants",
     "Name as many gas giants in our Solar System as you can.",
     ("Jupiter", "Saturn"), PLANETS, ("gas giant", "solar system")),
    ("ice-giants", 3, "ice-giants",
     "Name as many ice giants in our Solar System as you can.",
     ("Uranus", "Neptune"), PLANETS, ("ice giant", "solar system")),
    ("planets-without-moons", 3, "planets-without-moons",
     "Name as many planets in our Solar System with no natural moons as you can.",
     ("Mercury", "Venus"), PLANETS_WITHOUT_MOONS,
     ("planet", "solar system", "no natural moon")),
)

ALIASES = {"Prince Edward Island": "PEI", "Northwest Territories": "NWT",
           "Newfoundland and Labrador": "Newfoundland",
           "Massachusetts": "Massachusetts Bay", "Goat": "Sheep|Ram",
           "Snowdonia": "Eryri", "Brecon Beacons": "Bannau Brycheiniog",
           "The Broads": "Broads"}
ALIASES.update({"Third Quarter": "Last Quarter", "Metre": "Meter"})


def reference_questions(level):
    for key, record_level, topic, prompt, names, source, anchors in RECORDS:
        if record_level != level:
            continue
        accepted = answers(names, ALIASES)
        item = question("pool-general-" + key, level, "general", topic, prompt, accepted, source)
        item.update(mode="pool", required=len(accepted),
                    explanation="The answer list is curated; check the linked source for completeness.")
        listing = ", ".join(names)
        evidence = [{"answer": name, "sources": [{"source_url": source,
                     "title": "Curated answer list, not retrieved source text",
                     "snippet": "Check the linked source independently; this summary is not a quotation.",
                     "excerpt": f"Curated answers (not a source quotation): {listing}."}]} for name in names]
        yield item, evidence, anchors
