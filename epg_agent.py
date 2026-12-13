import gzip
import html as html_lib
import io
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

# Gratis dagligen uppdaterad svensk XMLTV-tablå
EPG_URL = os.environ.get(
    "EPG_URL",
    "https://epgshare01.online/epgshare01/epg_ripper_SE1.xml.gz",
)

DAYS_AHEAD = 5  # Hur många dagar framåt som sparas i Supabase
try:
    SE_TZ = ZoneInfo("Europe/Stockholm")
except Exception:
    # Reserv om tzdata saknas på Windows
    SE_TZ = timezone(timedelta(hours=1))

# Svenska huvudkanaler & sportkanaler (inkl. TV4 Sport Live & alla V Sport / Viaplay-kanaler)
SWEDISH_CHANNEL_KEYWORDS = (
    "svt1", "svt 1", "svt2", "svt 2", "svt24", "svt 24", "svt barn", "kunskapskanalen",
    "tv3", "tv4", "sjuan", "tv6", "tv8", "tv10", "tv12",
    "kanal 5", "kanal 9", "kanal 11",
    "v sport", "vsport", "viasat", "viaplay",
    "eurosport", "sportkanalen",
    "tv4 sport", "tv4 live", "tv4 hockey", "tv4 fotboll", "tv4 tennis", "tv4 motor", "tv4 film",
    "c more", "discovery", "hbo", "max sport", "sf-kanalen",
)

# Kanalnyckelord som alltid räknas som rena sportkanaler
SPORT_CHANNEL_KEYWORDS = (
    "sport", "hockey", "fotboll", "tennis", "motor", "golf", "vinter",
    "eurosport", "viaplay", "viasat", "v sport", "vsport",
)

LA_LIGA_CLUB_PATTERN = (
    r"\b(barcelona|fc\s+barcelona|real\s+madrid|atl[eé]tico(?:\s+de)?\s+madrid|"
    r"sevilla|real\s+sociedad|athletic\s+(?:club|bilbao)|villarreal|"
    r"real\s+betis|valencia|celta\s+(?:de\s+)?vigo|mallorca|osasuna|"
    r"getafe|girona|espanyol|rayo\s+vallecano|alav[eé]s|las\s+palmas|"
    r"legan[eé]s|valladolid|real\s+valladolid|elche|levante|oviedo|real\s+oviedo)\b"
)

# Regler för huvudligor (visas i snabbfiltren & markeras i guld)
LEAGUE_PATTERNS = {
    "Premier League": [
        r"\bpremier\s+league\b",
        r"\bpl-studion\b",
        r"\bengelsk\s+fotboll\b",
    ],
    "Champions League": [
        r"\bchampions\s+league\b",
        r"\buefa\s+champions\b",
        r"\bcl-studion\b",
        r"\bucl\b",
    ],
    "La Liga": [
        r"\bla\s*liga\b",
        r"\bspansk(?:a)?\s+la\s*liga\b",
        r"\bspansk\s+fotboll\b",
        r"\bprimera\s+divisi[oó]n\b",
        r"\bcopa\s+del\s+rey\b",
        r"\bsupercopa\s+de\s+espa[nñ]a\b",
    ],
    "SHL": [
        r"\bshl\b",
        r"\bsvenska\s+hockeyligan\b",
        r"\bshl-studion\b",
    ],
    "HockeyAllsvenskan": [
        r"\bhockeyallsvenskan\b",
        r"\bhockey\s+allsvenskan\b",
        r"\ballsvenskan\b.*\b(ishockey|hockey)\b",
        r"\b(ishockey|hockey)\b.*\ballsvenskan\b",
        r"\bha-studion\b",
    ],
}

# Utökade ligaregler för matchkoppling (hemma – borta) oavsett liga/land
EXTRA_FOOTBALL_LEAGUES = {
    "Serie A": [
        r"\bserie\s+a\b",
        r"\bitaliensk(?:a)?\s+serie\s+a\b",
        r"\bitaliensk\s+fotboll\b",
    ],
    "La Liga": [
        r"\bla\s*liga\b",
        r"\bspansk(?:a)?\s+la\s*liga\b",
        r"\bspansk\s+fotboll\b",
        r"\bprimera\s+divisi[oó]n\b",
        r"\bcopa\s+del\s+rey\b",
        r"\bsupercopa\s+de\s+espa[nñ]a\b",
        LA_LIGA_CLUB_PATTERN,
    ],
    "Allsvenskan": [
        r"\bfotbollsallsvenskan\b",
        r"\ballsvenskan\b(?!.*\b(ishockey|hockey)\b)",
        r"\bsvensk\s+fotboll\b",
    ],
    "Bundesliga": [
        r"\bbundesliga\b",
        r"\btysk(?:a)?\s+bundesliga\b",
    ],
    "Ligue 1": [
        r"\bligue\s+1\b",
        r"\bfransk(?:a)?\s+ligue\s+1\b",
    ],
    "Primeira Liga": [
        r"\bprimeira\s+liga\b",
        r"\bportugisisk(?:a)?\s+primeira\s+liga\b",
        r"\bliga\s+portugal\b",
    ],
    "Europa League": [
        r"\beuropa\s+league\b",
        r"\buefa\s+europa\s+league\b",
    ],
    "Conference League": [
        r"\bconference\s+league\b",
        r"\buefa\s+conference\b",
    ],
    "Championship": [
        r"\bchampionship\b",
        r"\befl\s+championship\b",
    ],
    "Eredivisie": [
        r"\beredivisie\b",
        r"\bnederländsk(?:a)?\s+fotboll\b",
    ],
    "NHL": [
        r"\bnhl\b",
        r"\bnational\s+hockey\s+league\b",
        r"\bnhl-studion\b",
    ],
}

GENERAL_SPORT_KEYWORDS = (
    "sport", "fotboll", "ishockey", "hockey", "football", "soccer",
    "tennis", "skidor", "skidskytte", "alpint", "handboll", "innebandy",
    "motorsport", "formel 1", "f1", "golf", "friidrott", "bandy",
    "basket", "nfl", "nhl", "nba", "allsvenskan", "superettan",
    "europa league", "conference league", "la liga", "spansk fotboll",
    "serie a", "bundesliga", "ligue 1", "primeira liga", "eredivisie", "championship",
)

# Öppna ESPN-flöden (komplement/reserv för fotboll i Europa & Sverige)
ESPN_LEAGUES = {
    "Premier League": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard",
    ],
    "Champions League": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.champions/scoreboard",
        "https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.wchampions/scoreboard",
    ],
    "Serie A": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/ita.1/scoreboard",
    ],
    "La Liga": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/esp.1/scoreboard",
    ],
    "Allsvenskan": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/swe.1/scoreboard",
    ],
    "Bundesliga": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/ger.1/scoreboard",
    ],
    "Ligue 1": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/fra.1/scoreboard",
    ],
    "Primeira Liga": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/por.1/scoreboard",
    ],
    "Europa League": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.europa/scoreboard",
    ],
    "Conference League": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.europa.conf/scoreboard",
    ],
    "Championship": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.2/scoreboard",
    ],
    "Eredivisie": [
        "https://site.api.espn.com/apis/site/v2/sports/soccer/ned.1/scoreboard",
    ],
}

# Officiella svenska hockey-API:er (Sportality sports-v2, kräver ingen API-nyckel)
HOCKEY_SITES = {
    "SHL": {
        "api_base": "https://www.shl.se/api/sports-v2",
        "fallback_html": "https://www.hockeytabeller.se/shl/schema",
    },
    "HockeyAllsvenskan": {
        "api_base": "https://www.hockeyallsvenskan.se/api/sports-v2",
        "fallback_html": "https://www.hockeytabeller.se/hockeyallsvenskan/schema",
    },
}

SV_MONTHS = {
    "januari": 1, "februari": 2, "mars": 3, "april": 4,
    "maj": 5, "juni": 6, "juli": 7, "augusti": 8,
    "september": 9, "oktober": 10, "november": 11, "december": 12,
}

# Arenatabell: Arena -> Lag (används både för matchkoppling mot spelschema och som reserv)
VENUE_TO_TEAM = {
    # Premier League & Championship
    "tottenham hotspur stadium": "Tottenham Hotspur",
    "emirates stadium": "Arsenal",
    "anfield": "Liverpool",
    "old trafford": "Manchester United",
    "etihad stadium": "Manchester City",
    "stamford bridge": "Chelsea",
    "st james' park": "Newcastle United",
    "st. james' park": "Newcastle United",
    "st james park": "Newcastle United",
    "villa park": "Aston Villa",
    "london stadium": "West Ham United",
    "goodison park": "Everton",
    "bramley-moore dock": "Everton",
    "hill dickinson stadium": "Everton",
    "selhurst park": "Crystal Palace",
    "craven cottage": "Fulham",
    "american express stadium": "Brighton & Hove Albion",
    "amex stadium": "Brighton & Hove Albion",
    "falmer stadium": "Brighton & Hove Albion",
    "vitality stadium": "Bournemouth",
    "gtech community stadium": "Brentford",
    "molineux": "Wolverhampton Wanderers",
    "city ground": "Nottingham Forest",
    "king power stadium": "Leicester City",
    "portman road": "Ipswich Town",
    "st mary's stadium": "Southampton",
    "st. mary's stadium": "Southampton",
    "elland road": "Leeds United",
    "turf moor": "Burnley",
    "stadium of light": "Sunderland",
    "coventry building society arena": "Coventry City",
    "bramall lane": "Sheffield United",
    "riverside stadium": "Middlesbrough",
    "carrow road": "Norwich City",
    "the hawthorns": "West Bromwich Albion",
    # Serie A (Italien)
    "san siro": "AC Milan / Inter",
    "giuseppe meazza": "Inter / AC Milan",
    "stadio giuseppe meazza": "Inter / AC Milan",
    "allianz stadium": "Juventus",
    "stadio olimpico": "AS Roma / Lazio",
    "stadio diego armando maradona": "Napoli",
    "diego armando maradona": "Napoli",
    "gewiss stadium": "Atalanta",
    "stadio artemio franchi": "Fiorentina",
    "artemio franchi": "Fiorentina",
    "stadio renato dall'ara": "Bologna",
    "renato dall'ara": "Bologna",
    "stadio olimpico grande torino": "Torino",
    "bluenergy stadium": "Udinese",
    "stadio friuli": "Udinese",
    "stadio luigi ferraris": "Genoa",
    "luigi ferraris": "Genoa",
    "stadio marcantonio bentegodi": "Hellas Verona",
    "bentegodi": "Hellas Verona",
    "unipol domus": "Cagliari",
    "stadio via del mare": "Lecce",
    "via del mare": "Lecce",
    "stadio ennio tardini": "Parma",
    "ennio tardini": "Parma",
    "stadio giuseppe sinigaglia": "Como",
    "sinigaglia": "Como",
    "stadio carlo castellani": "Empoli",
    "u-power stadium": "Monza",
    "stadio pier luigi penzo": "Venezia",
    "mapei stadium": "Sassuolo",
    "stadio giovanni zini": "Cremonese",
    "arena garibaldi": "Pisa",
    # La Liga (Spanien)
    "santiago bernabeu": "Real Madrid",
    "santiago bernabéu": "Real Madrid",
    "camp nou": "FC Barcelona",
    "spotify camp nou": "FC Barcelona",
    "estadi olimpic": "FC Barcelona",
    "estadi olímpic": "FC Barcelona",
    "metropolitano": "Atlético Madrid",
    "riyadh air metropolitano": "Atlético Madrid",
    "san mames": "Athletic Club",
    "san mamés": "Athletic Club",
    "reale arena": "Real Sociedad",
    "anoeta": "Real Sociedad",
    "estadio de la ceramica": "Villarreal",
    "estadio de la cerámica": "Villarreal",
    "benito villamarin": "Real Betis",
    "benito villamarín": "Real Betis",
    "ramon sanchez pizjuan": "Sevilla",
    "ramón sánchez pizjuán": "Sevilla",
    "mestalla": "Valencia",
    "balaidos": "Celta Vigo",
    "balaídos": "Celta Vigo",
    "el sadar": "Osasuna",
    "montilivi": "Girona",
    "estadi montilivi": "Girona",
    "son moix": "Mallorca",
    "rcde stadium": "Espanyol",
    "coliseum": "Getafe",
    "vallecas": "Rayo Vallecano",
    "mendizorrotza": "Alavés",
    "mendizorroza": "Alavés",
    "estadio de gran canaria": "Las Palmas",
    "butarque": "Leganés",
    "jose zorrilla": "Real Valladolid",
    "josé zorrilla": "Real Valladolid",
    "el martinez valero": "Elche",
    "martínez valero": "Elche",
    "ciutat de valencia": "Levante",
    "carlos tartiere": "Real Oviedo",
    # Allsvenskan (Sverige)
    "strawberry arena": "AIK",
    "friends arena": "AIK",
    "3arena": "Djurgården / Hammarby",
    "tele2 arena": "Djurgården / Hammarby",
    "eleda stadion": "Malmö FF",
    "gamla ullevi": "IFK Göteborg / GAIS",
    "borås arena": "IF Elfsborg",
    "boras arena": "IF Elfsborg",
    "bravida arena": "BK Häcken",
    "platinumcars arena": "IFK Norrköping",
    "studenternas": "IK Sirius",
    "strandvallen": "Mjällby AIF",
    "guldfågeln arena": "Kalmar FF",
    "örjans vall": "Halmstads BK",
    "orjans vall": "Halmstads BK",
    "grimsta ip": "IF Brommapojkarna",
    "finnvedsvallen": "IFK Värnamo",
    "stora valla": "Degerfors IF",
    "visma arena": "Östers IF",
    "hitachi energy arena": "Västerås SK",
    # Bundesliga (Tyskland)
    "allianz arena": "Bayern München",
    "signal iduna park": "Borussia Dortmund",
    "bayarena": "Bayer Leverkusen",
    "red bull arena": "RB Leipzig",
    "deutsche bank park": "Eintracht Frankfurt",
    "mhparena": "VfB Stuttgart",
    "borussia-park": "Borussia Mönchengladbach",
    "volkswagen arena": "VfL Wolfsburg",
    "europa-park stadion": "SC Freiburg",
    "weserstadion": "Werder Bremen",
    "prezero arena": "TSG Hoffenheim",
    "mewa arena": "Mainz 05",
    "wwk arena": "FC Augsburg",
    "an der alten försterei": "Union Berlin",
    "millerntor": "FC St. Pauli",
    "voith-arena": "1. FC Heidenheim",
    "volksparkstadion": "Hamburger SV",
    "rheinenergiestadion": "1. FC Köln",
    # Ligue 1 (Frankrike)
    "parc des princes": "Paris Saint-Germain",
    "stade velodrome": "Olympique de Marseille",
    "stade vélodrome": "Olympique de Marseille",
    "parc olympique lyonnais": "Olympique Lyonnais",
    "groupama stadium": "Olympique Lyonnais",
    "stade louis ii": "AS Monaco",
    "stade pierre-mauroy": "Lille",
    "allianz riviera": "Nice",
    "roazhon park": "Rennes",
    "stade bollaert-delelis": "Lens",
    "stade de la beaujoire": "Nantes",
    "stade de la meinau": "Strasbourg",
    "stadium de toulouse": "Toulouse",
    "stade francis-le ble": "Brest",
    "stade abbé-deschamps": "Auxerre",
    "stade oceane": "Le Havre",
    "stade raymond kopa": "Angers",
    # Primeira Liga & Övriga Europa
    "estadio da luz": "Benfica",
    "estádio da luz": "Benfica",
    "estadio jose alvalade": "Sporting CP",
    "estádio josé alvalade": "Sporting CP",
    "estadio do dragao": "FC Porto",
    "estádio do dragão": "FC Porto",
    "estadio municipal de braga": "SC Braga",
    "johan cruijff arena": "Ajax",
    "philips stadion": "PSV Eindhoven",
    "de kuip": "Feyenoord",
    "celtic park": "Celtic",
    "ibrox": "Rangers",
    # SHL & HockeyAllsvenskan
    "scandinavium": "Frölunda HC",
    "löfbergs arena": "Färjestad BK",
    "lofbergs arena": "Färjestad BK",
    "coop norrbotten arena": "Luleå HF",
    "skellefteå kraft arena": "Skellefteå AIK",
    "tegera arena": "Leksands IF",
    "monitor erp arena": "Brynäs IF",
    "saab arena": "Linköping HC",
    "vida arena": "Växjö Lakers HC",
    "catena arena": "Rögle BK",
    "malmö arena": "IF Malmö Redhawks",
    "husqvarna garden": "HV71",
    "behrn arena": "Örebro HK",
    "sca arena": "Timrå IK",
    "nhc arena": "Timrå IK",
    "hägglunds arena": "MoDo Hockey",
    "hagglunds arena": "MoDo Hockey",
    "hovet": "Djurgården / AIK",
    "avicii arena": "Djurgården / AIK",
    "winpos arena": "IF Björklöven",
    "visionite arena": "IF Björklöven",
    "be-ge hockey center": "IK Oskarshamn",
    "scaniarinken": "Södertälje SK",
    "nobelhallen": "BIK Karlskoga",
    "smidjegrav arena": "Mora IK",
    "liljas arena": "Nybro Vikings IF",
    "hatstore arena": "Kalmar HC",
    "nelson garden arena": "Tingsryds AIF",
    "dackehallen": "Tingsryds AIF",
    "abb arena": "Västerås IK",
    "abb arena nord": "Västerås IK",
    "östersund arena": "Östersunds IK",
    "ostersund arena": "Östersunds IK",
    "upplands bilforum arena": "Almtuna IS",
    "gränby ishall": "Almtuna IS",
    "granby ishall": "Almtuna IS",
    "vbo arena": "Vimmerby HC",
    "visby ishall": "Visby/Roma HK",
    "ljungby arena": "IF Troja-Ljungby",
    # NHL (32 arenor)
    "honda center": "Anaheim Ducks",
    "td garden": "Boston Bruins",
    "keybank center": "Buffalo Sabres",
    "scotiabank saddledome": "Calgary Flames",
    "saddledome": "Calgary Flames",
    "lenovo center": "Carolina Hurricanes",
    "pnc arena": "Carolina Hurricanes",
    "united center": "Chicago Blackhawks",
    "ball arena": "Colorado Avalanche",
    "nationwide arena": "Columbus Blue Jackets",
    "american airlines center": "Dallas Stars",
    "little caesars arena": "Detroit Red Wings",
    "rogers place": "Edmonton Oilers",
    "amerant bank arena": "Florida Panthers",
    "crypto.com arena": "Los Angeles Kings",
    "crypto com arena": "Los Angeles Kings",
    "xcel energy center": "Minnesota Wild",
    "grand casino arena": "Minnesota Wild",
    "bell centre": "Montreal Canadiens",
    "centre bell": "Montreal Canadiens",
    "bridgestone arena": "Nashville Predators",
    "prudential center": "New Jersey Devils",
    "ubs arena": "New York Islanders",
    "madison square garden": "New York Rangers",
    "canadian tire centre": "Ottawa Senators",
    "wells fargo center": "Philadelphia Flyers",
    "xfinity mobile arena": "Philadelphia Flyers",
    "ppg paints arena": "Pittsburgh Penguins",
    "sap center": "San Jose Sharks",
    "climate pledge arena": "Seattle Kraken",
    "enterprise center": "St. Louis Blues",
    "amalie arena": "Tampa Bay Lightning",
    "benchmark international arena": "Tampa Bay Lightning",
    "scotiabank arena": "Toronto Maple Leafs",
    "delta center": "Utah Mammoth",
    "rogers arena": "Vancouver Canucks",
    "t-mobile arena": "Vegas Golden Knights",
    "capital one arena": "Washington Capitals",
    "canada life centre": "Winnipeg Jets",
}

# Kortare lagnamn så både hemma- och bortalag ryms snyggt i Gantt-blocken
SHORT_TEAM_NAMES = {
    # England
    "tottenham hotspur": "Tottenham",
    "spurs": "Tottenham",
    "manchester united": "Man Utd",
    "man utd": "Man Utd",
    "manchester city": "Man City",
    "man city": "Man City",
    "newcastle united": "Newcastle",
    "west ham united": "West Ham",
    "brighton & hove albion": "Brighton",
    "brighton and hove albion": "Brighton",
    "wolverhampton wanderers": "Wolves",
    "nottingham forest": "Nottm Forest",
    "afc bournemouth": "Bournemouth",
    "leicester city": "Leicester",
    "ipswich town": "Ipswich",
    "leeds united": "Leeds",
    "coventry city": "Coventry",
    # Italien / Spanien / Tyskland / Frankrike / Portugal
    "internazionale": "Inter",
    "inter milan": "Inter",
    "fc internazionale milano": "Inter",
    "hellas verona": "Verona",
    "atlético de madrid": "Atlético",
    "atletico madrid": "Atlético",
    "atlético madrid": "Atlético",
    "fc barcelona": "Barcelona",
    "athletic club": "Athletic",
    "athletic bilbao": "Athletic",
    "real sociedad": "Sociedad",
    "rayo vallecano": "Rayo",
    "paris saint-germain": "PSG",
    "olympique de marseille": "Marseille",
    "olympique lyonnais": "Lyon",
    "borussia dortmund": "Dortmund",
    "borussia mönchengladbach": "M'gladbach",
    "borussia monchengladbach": "M'gladbach",
    "bayer 04 leverkusen": "Leverkusen",
    "bayer leverkusen": "Leverkusen",
    "bayern munich": "Bayern",
    "bayern münchen": "Bayern",
    "fc bayern münchen": "Bayern",
    "eintracht frankfurt": "Frankfurt",
    "vfb stuttgart": "Stuttgart",
    "tsg hoffenheim": "Hoffenheim",
    "vfl wolfsburg": "Wolfsburg",
    "werder bremen": "Bremen",
    "sporting cp": "Sporting",
    "sporting lisbon": "Sporting",
    # Allsvenskan
    "ifk göteborg": "IFK Göteborg",
    "if elfsborg": "Elfsborg",
    "ifk norrköping": "Norrköping",
    "djurgårdens if": "Djurgården",
    "hammarby if": "Hammarby",
    "if brommapojkarna": "BP",
    "halmstads bk": "Halmstad",
    "mjällby aif": "Mjällby",
    "ik sirius": "Sirius",
    "ifk värnamo": "Värnamo",
    # SHL & HockeyAllsvenskan
    "frölunda hc": "Frölunda",
    "färjestad bk": "Färjestad",
    "luleå hf": "Luleå",
    "luleå hockey": "Luleå",
    "skellefteå aik": "Skellefteå",
    "leksands if": "Leksand",
    "brynäs if": "Brynäs",
    "linköping hc": "Linköping",
    "växjö lakers": "Växjö",
    "växjö lakers hc": "Växjö",
    "rögle bk": "Rögle",
    "if malmö redhawks": "Malmö",
    "malmö redhawks": "Malmö",
    "hv 71": "HV71",
    "örebro hk": "Örebro",
    "örebro hockey": "Örebro",
    "timrå ik": "Timrå",
    "djurgården hockey": "Djurgården",
    "if björklöven": "Björklöven",
    "modo hockey": "MoDo",
    "ik oskarshamn": "Oskarshamn",
    "södertälje sk": "Södertälje",
    "bik karlskoga": "BIK Karlskoga",
    "mora ik": "Mora",
    "nybro vikings": "Nybro",
    "nybro vikings if": "Nybro",
    "kalmar hc": "Kalmar",
    "västerås ik": "Västerås",
    "östersunds ik": "Östersund",
    "almtuna is": "Almtuna",
    "vimmerby hc": "Vimmerby",
    "visby/roma hk": "Visby/Roma",
    "tingsryds aif": "Tingsryd",
    "if troja-ljungby": "Troja-Ljungby",
    # NHL
    "anaheim ducks": "Anaheim",
    "boston bruins": "Boston",
    "buffalo sabres": "Buffalo",
    "calgary flames": "Calgary",
    "carolina hurricanes": "Carolina",
    "chicago blackhawks": "Chicago",
    "colorado avalanche": "Colorado",
    "columbus blue jackets": "Columbus",
    "dallas stars": "Dallas",
    "detroit red wings": "Detroit",
    "edmonton oilers": "Edmonton",
    "florida panthers": "Florida",
    "los angeles kings": "LA Kings",
    "minnesota wild": "Minnesota",
    "montreal canadiens": "Montreal",
    "montréal canadiens": "Montreal",
    "nashville predators": "Nashville",
    "new jersey devils": "New Jersey",
    "new york islanders": "NY Islanders",
    "new york rangers": "NY Rangers",
    "ottawa senators": "Ottawa",
    "philadelphia flyers": "Philadelphia",
    "pittsburgh penguins": "Pittsburgh",
    "san jose sharks": "San Jose",
    "seattle kraken": "Seattle",
    "st. louis blues": "St. Louis",
    "st louis blues": "St. Louis",
    "tampa bay lightning": "Tampa Bay",
    "toronto maple leafs": "Toronto",
    "utah hockey club": "Utah",
    "utah mammoth": "Utah",
    "vancouver canucks": "Vancouver",
    "vegas golden knights": "Vegas",
    "washington capitals": "Washington",
    "winnipeg jets": "Winnipeg",
}

# Alias för säker jämförelse mellan olika datakällor
TEAM_ALIASES = {
    "spurs": "tottenham",
    "tottenham hotspur": "tottenham",
    "man utd": "manchester united",
    "man united": "manchester united",
    "man city": "manchester city",
    "wolves": "wolverhampton",
    "wolverhampton wanderers": "wolverhampton",
    "nottm forest": "nottingham forest",
    "nott m forest": "nottingham forest",
    "brighton hove albion": "brighton",
    "brighton and hove albion": "brighton",
    "newcastle united": "newcastle",
    "west ham united": "west ham",
    "leicester city": "leicester",
    "ipswich town": "ipswich",
    "leeds united": "leeds",
    "afc bournemouth": "bournemouth",
    "coventry city": "coventry",
    # Italien / Spanien / Tyskland / Frankrike / Portugal
    "internazionale": "inter",
    "inter milan": "inter",
    "fc internazionale milano": "inter",
    "ac milan": "milan",
    "as roma": "roma",
    "ss lazio": "lazio",
    "ssc napoli": "napoli",
    "hellas verona": "verona",
    "atletico madrid": "atletico madrid",
    "atlético madrid": "atletico madrid",
    "atlético de madrid": "atletico madrid",
    "atletico de madrid": "atletico madrid",
    "barca": "barcelona",
    "fc barcelona": "barcelona",
    "athletic bilbao": "athletic club",
    "rc celta": "celta vigo",
    "celta de vigo": "celta vigo",
    "psg": "paris saint germain",
    "olympique de marseille": "marseille",
    "olympique marseille": "marseille",
    "olympique lyonnais": "lyon",
    "olympique lyon": "lyon",
    "fc bayern münchen": "bayern",
    "bayern münchen": "bayern",
    "bayern munich": "bayern",
    "bayer 04 leverkusen": "leverkusen",
    "bayer leverkusen": "leverkusen",
    "borussia dortmund": "dortmund",
    "borussia mönchengladbach": "monchengladbach",
    "borussia monchengladbach": "monchengladbach",
    "eintracht frankfurt": "frankfurt",
    "vfb stuttgart": "stuttgart",
    "sv werder bremen": "werder bremen",
    "sl benfica": "benfica",
    "fc porto": "porto",
    "sporting cp": "sporting",
    "sporting lisbon": "sporting",
    # Svensk fotboll & hockey
    "hv 71": "hv71",
    "luleå hockey": "luleå",
    "luleå hf": "luleå",
    "örebro hockey": "örebro",
    "örebro hk": "örebro",
    "if malmö redhawks": "malmö",
    "malmö redhawks": "malmö",
    "växjö lakers hc": "växjö",
    "växjö lakers": "växjö",
    "nybro vikings if": "nybro",
    "nybro vikings": "nybro",
    "djurgårdens if": "djurgården",
    "djurgården hockey": "djurgården",
    "hammarby if": "hammarby",
    "if elfsborg": "elfsborg",
    "ifk norrköping": "norrköping",
    "bk häcken": "häcken",
    "mjällby aif": "mjällby",
    "ik sirius": "sirius",
    "if brommapojkarna": "brommapojkarna",
    "if björklöven": "björklöven",
    "modo hockey": "modo",
    "frölunda hc": "frölunda",
    "färjestad bk": "färjestad",
    "skellefteå aik": "skellefteå",
    "leksands if": "leksand",
    "brynäs if": "brynäs",
    "linköping hc": "linköping",
    "rögle bk": "rögle",
    "timrå ik": "timrå",
    "ik oskarshamn": "oskarshamn",
    "södertälje sk": "södertälje",
    "mora ik": "mora",
    "kalmar hc": "kalmar",
    "västerås ik": "västerås",
    "östersunds ik": "östersund",
    "almtuna is": "almtuna",
    "vimmerby hc": "vimmerby",
    "visby roma hk": "visby roma",
    "visby roma": "visby roma",
    "aik hockey": "aik",
    # NHL
    "anaheim ducks": "anaheim",
    "boston bruins": "boston",
    "buffalo sabres": "buffalo",
    "calgary flames": "calgary",
    "carolina hurricanes": "carolina",
    "chicago blackhawks": "chicago",
    "colorado avalanche": "colorado",
    "columbus blue jackets": "columbus",
    "dallas stars": "dallas",
    "detroit red wings": "detroit",
    "edmonton oilers": "edmonton",
    "florida panthers": "florida",
    "los angeles kings": "los angeles",
    "la kings": "los angeles",
    "minnesota wild": "minnesota",
    "montreal canadiens": "montreal",
    "montréal canadiens": "montreal",
    "nashville predators": "nashville",
    "new jersey devils": "new jersey",
    "new york islanders": "ny islanders",
    "ny islanders": "ny islanders",
    "new york rangers": "ny rangers",
    "ny rangers": "ny rangers",
    "ottawa senators": "ottawa",
    "philadelphia flyers": "philadelphia",
    "pittsburgh penguins": "pittsburgh",
    "san jose sharks": "san jose",
    "seattle kraken": "seattle",
    "st louis blues": "st louis",
    "tampa bay lightning": "tampa bay",
    "toronto maple leafs": "toronto",
    "utah hockey club": "utah",
    "utah mammoth": "utah",
    "vancouver canucks": "vancouver",
    "vegas golden knights": "vegas",
    "washington capitals": "washington",
    "winnipeg jets": "winnipeg",
}

supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
http = requests.Session()
http.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "sv-SE,sv;q=0.9,en;q=0.8",
})


def normalize_text(s: str) -> str:
    txt = re.sub(r"[^a-z0-9åäöéáíóúüñ]+", " ", (s or "").lower()).strip()
    txt = re.sub(r"\bstadion\b", "stadium", txt)
    return txt


def canonical_team(name: str) -> str:
    n = normalize_text(name)
    n = re.sub(r"\s+herr$", "", n).strip()
    return TEAM_ALIASES.get(n, n)


def teams_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if "/" in a:
        return any(teams_match(part.strip(), b) for part in a.split("/"))
    if "/" in b:
        return any(teams_match(a, part.strip()) for part in b.split("/"))
    ca, cb = canonical_team(a), canonical_team(b)
    if not ca or not cb:
        return False
    return ca == cb or (len(ca) >= 4 and ca in cb) or (len(cb) >= 4 and cb in ca)


def short_team_name(name: str) -> str:
    cleaned = re.sub(r"\s+Herr$", "", (name or "").strip(), flags=re.IGNORECASE)
    low = cleaned.lower()
    return SHORT_TEAM_NAMES.get(low, cleaned)


def parse_xmltv_time(ts: str):
    """Konverterar XMLTV-tidsstämpel (t.ex. 20261213190000 +0100) till UTC datetime."""
    if not ts:
        return None
    ts = ts.strip()
    for fmt in ("%Y%m%d%H%M%S %z", "%Y%m%d%H%M%S%z", "%Y%m%d%H%M%S"):
        try:
            dt = datetime.strptime(ts, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def parse_iso_local_or_utc(ts: str):
    """Tolkar ISO-tid från Sportality (lokal svensk tid eller UTC) till UTC datetime."""
    if not ts:
        return None
    s = ts.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=SE_TZ)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def clean_channel_name(name: str) -> str:
    """Städar bort t.ex. '[TV4SPL1]', '(SE)' eller 'SE:' för snyggare visning."""
    name = re.sub(r"^\[[^\]]+\]\s*", "", name or "")
    name = re.sub(r"\s*\(SE\)\s*$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"^SE:\s*", "", name, flags=re.IGNORECASE)
    return name.strip()


def is_wanted_channel(channel_name: str) -> bool:
    low = channel_name.lower()
    return any(k in low for k in SWEDISH_CHANNEL_KEYWORDS)


def detect_sport_and_leagues(title: str, desc: str, categories: list, channel_name: str):
    """
    Returnerar:
    - is_sport: True om programmet är sport
    - sport_tags: matchade huvudligor (Premier League, Champions League, La Liga, SHL, HockeyAllsvenskan)
    - match_leagues: alla identifierade ligor (inkl. Serie A, La Liga, Allsvenskan, Bundesliga m.fl.) för lagkoppling
    """
    text = f"{title} {desc} {' '.join(categories)}".lower()
    sport_tags = []
    match_leagues = []

    for league, patterns in LEAGUE_PATTERNS.items():
        if any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns):
            sport_tags.append(league)
            match_leagues.append(league)

    for league, patterns in EXTRA_FOOTBALL_LEAGUES.items():
        if any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns):
            if league not in match_leagues:
                match_leagues.append(league)

    if "La Liga" in match_leagues and "La Liga" not in sport_tags:
        sport_tags.append("La Liga")

    is_sport = bool(match_leagues)
    if not is_sport:
        cat_text = " ".join(categories).lower()
        ch_low = channel_name.lower()
        if (
            any(k in cat_text for k in GENERAL_SPORT_KEYWORDS)
            or any(k in ch_low for k in SPORT_CHANNEL_KEYWORDS)
            or any(
                re.search(rf"\b{re.escape(k)}\b", text)
                for k in (
                    "fotboll", "ishockey", "hockey", "premier league", "champions league",
                    "shl", "nhl", "serie a", "la liga", "spansk fotboll", "bundesliga", "ligue 1"
                )
            )
        ):
            is_sport = True

    return is_sport, sport_tags, match_leagues


def fetch_fixturedownload_fixtures(window_start: datetime, window_end: datetime) -> list:
    """
    Hämtar matcher för samtliga europeiska & svenska fotbollsligor från fixturedownload.com (öppen JSON).
    Behåller matcher från 21 dagar bakåt (för repriser) till window_end + 1 dag.
    """
    season_year = window_start.year if window_start.month >= 7 else window_start.year - 1
    cal_year = window_start.year

    feeds = {
        "Premier League": [
            f"https://fixturedownload.com/feed/json/epl-{season_year}",
        ],
        "Champions League": [
            f"https://fixturedownload.com/feed/json/champions-league-{season_year}",
        ],
        "Serie A": [
            f"https://fixturedownload.com/feed/json/serie-a-{season_year}",
        ],
        "La Liga": [
            f"https://fixturedownload.com/feed/json/la-liga-{season_year}",
            f"https://fixturedownload.com/feed/json/la-liga-{season_year}-{season_year + 1}",
        ],
        "Allsvenskan": [
            f"https://fixturedownload.com/feed/json/allsvenskan-{cal_year}",
        ],
        "Bundesliga": [
            f"https://fixturedownload.com/feed/json/bundesliga-{season_year}",
        ],
        "Ligue 1": [
            f"https://fixturedownload.com/feed/json/ligue-1-{season_year}",
        ],
        "Primeira Liga": [
            f"https://fixturedownload.com/feed/json/primeira-liga-{season_year}",
        ],
        "Europa League": [
            f"https://fixturedownload.com/feed/json/europa-league-{season_year}",
        ],
        "Championship": [
            f"https://fixturedownload.com/feed/json/championship-{season_year}",
        ],
        "Eredivisie": [
            f"https://fixturedownload.com/feed/json/eredivisie-{season_year}",
        ],
        "NHL": [
            f"https://fixturedownload.com/feed/json/nhl-{season_year}",
        ],
    }

    min_dt = window_start - timedelta(days=21)
    max_dt = window_end + timedelta(days=1)
    fixtures = []

    for league_name, urls in feeds.items():
        rows = None
        for url in urls:
            try:
                resp = http.get(url, timeout=12)
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
                parsed = resp.json()
                if isinstance(parsed, list) and parsed:
                    rows = parsed
                    break
            except Exception as exc:
                print(f"  [Info] FixtureDownload ej tillgänglig för {league_name} ({url}): {exc}")

        if not rows:
            continue

        added = 0
        for row in rows:
            date_str = (row.get("DateUtc") or "").strip()
            if not date_str:
                continue
            kickoff = None
            for fmt in ("%Y-%m-%d %H:%M:%SZ", "%Y-%m-%dT%H:%M:%SZ"):
                try:
                    kickoff = datetime.strptime(date_str, fmt).replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue
            if not kickoff or not (min_dt <= kickoff <= max_dt):
                continue

            home = (row.get("HomeTeam") or "").strip()
            away = (row.get("AwayTeam") or "").strip()
            venue = (row.get("Location") or "").strip()
            if home and away and home.lower() != "tbd" and away.lower() != "tbd":
                fixtures.append({
                    "league": league_name,
                    "home": home,
                    "away": away,
                    "home_short": short_team_name(home),
                    "away_short": short_team_name(away),
                    "venue": venue,
                    "kickoff": kickoff,
                })
                added += 1

        if added > 0:
            print(f"  -> FixtureDownload ({league_name}): {added} matcher i fönstret.")

    return fixtures


def fetch_espn_fixtures(window_start: datetime, window_end: datetime) -> list:
    """Komplement/reserv: hämtar fotbollsmatcher från ESPN:s öppna JSON-flöde."""
    fixtures = []
    date_from = (window_start - timedelta(days=14)).strftime("%Y%m%d")
    date_to = (window_end + timedelta(days=1)).strftime("%Y%m%d")
    date_range = f"{date_from}-{date_to}"
    espn_blocked = False

    for league_name, urls in ESPN_LEAGUES.items():
        if espn_blocked:
            break
        for url in urls:
            try:
                resp = http.get(url, params={"dates": date_range, "limit": 200}, timeout=12)
                if resp.status_code == 403:
                    print("  [Info] ESPN returnerade 403 (använder FixtureDownload + arenatabell istället).")
                    espn_blocked = True
                    break
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                continue

            for ev in data.get("events", []):
                ev_date = ev.get("date")
                if not ev_date:
                    continue
                try:
                    kickoff = datetime.fromisoformat(ev_date.replace("Z", "+00:00")).astimezone(timezone.utc)
                except ValueError:
                    continue

                comps = ev.get("competitions") or []
                if not comps:
                    continue
                comp = comps[0]
                competitors = comp.get("competitors") or []

                home_obj = next((c for c in competitors if c.get("homeAway") == "home"), None)
                away_obj = next((c for c in competitors if c.get("homeAway") == "away"), None)
                if not home_obj or not away_obj:
                    continue

                home_team = home_obj.get("team", {})
                away_team = away_obj.get("team", {})
                home_name = home_team.get("displayName") or home_team.get("shortDisplayName") or ""
                away_name = away_team.get("displayName") or away_team.get("shortDisplayName") or ""
                home_short = short_team_name(home_team.get("shortDisplayName") or home_name)
                away_short = short_team_name(away_team.get("shortDisplayName") or away_name)
                venue = (comp.get("venue") or {}).get("fullName") or ""

                if home_name and away_name:
                    fixtures.append({
                        "league": league_name,
                        "home": home_name,
                        "away": away_name,
                        "home_short": home_short,
                        "away_short": away_short,
                        "venue": venue,
                        "kickoff": kickoff,
                    })

    return fixtures


def _extract_sportality_games(payload, league_name: str, min_dt: datetime, max_dt: datetime) -> list:
    """Plockar ut matcher ur Sportality sports-v2 JSON."""
    games_list = []
    if isinstance(payload, list):
        games_list = payload
    elif isinstance(payload, dict):
        for key in ("gameInfo", "games", "items", "data"):
            val = payload.get(key)
            if isinstance(val, list):
                games_list = val
                break

    fixtures = []
    for g in games_list:
        if not isinstance(g, dict):
            continue
        start_raw = g.get("startDateTime") or g.get("rawStartDateTime") or g.get("start_date_time")
        kickoff = parse_iso_local_or_utc(start_raw)
        if not kickoff or not (min_dt <= kickoff <= max_dt):
            continue

        h_info = g.get("homeTeamInfo") or g.get("homeTeam") or {}
        a_info = g.get("awayTeamInfo") or g.get("awayTeam") or {}
        h_names = h_info.get("names") or {}
        a_names = a_info.get("names") or {}

        home = (
            h_names.get("full")
            or h_names.get("long")
            or h_names.get("short")
            or h_info.get("name")
            or ""
        ).strip()
        away = (
            a_names.get("full")
            or a_names.get("long")
            or a_names.get("short")
            or a_info.get("name")
            or ""
        ).strip()

        venue = ""
        v_info = g.get("venueInfo")
        if isinstance(v_info, dict):
            venue = (v_info.get("name") or "").strip()
        elif isinstance(g.get("venue"), str):
            venue = g.get("venue").strip()

        if home and away:
            fixtures.append({
                "league": league_name,
                "home": re.sub(r"\s+Herr$", "", home, flags=re.IGNORECASE).strip(),
                "away": re.sub(r"\s+Herr$", "", away, flags=re.IGNORECASE).strip(),
                "home_short": short_team_name(h_names.get("short") or home),
                "away_short": short_team_name(a_names.get("short") or away),
                "venue": venue,
                "kickoff": kickoff,
            })

    return fixtures


def parse_hockeytabeller_html(html_text: str, league_name: str, min_dt: datetime, max_dt: datetime) -> list:
    """Reservparser för hockeytabeller.se/shl/schema och /hockeyallsvenskan/schema."""
    text = html_lib.unescape(re.sub(r"<[^>]+>", "\n", html_text))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]

    day_re = re.compile(
        r"^(?:måndag|tisdag|onsdag|torsdag|fredag|lördag|söndag)\s+(\d{1,2})\s+([a-zåäö]+)$",
        re.IGNORECASE,
    )
    time_re = re.compile(r"^(\d{2}):(\d{2})$")

    ref_year = min_dt.astimezone(SE_TZ).year
    ref_month = min_dt.astimezone(SE_TZ).month
    current_date = None
    fixtures = []

    i = 0
    while i < len(lines):
        m_day = day_re.match(lines[i])
        if m_day:
            day_num = int(m_day.group(1))
            month_num = SV_MONTHS.get(m_day.group(2).lower())
            if month_num:
                year = ref_year
                if ref_month >= 10 and month_num <= 4:
                    year = ref_year + 1
                elif ref_month <= 3 and month_num >= 10:
                    year = ref_year - 1
                try:
                    current_date = datetime(year, month_num, day_num, tzinfo=SE_TZ)
                except ValueError:
                    current_date = None
            i += 1
            continue

        if current_date and i >= 1 and i + 1 < len(lines):
            m_time = time_re.match(lines[i])
            if m_time:
                home = lines[i - 1]
                away = lines[i + 1]
                if (
                    2 <= len(home) <= 40
                    and 2 <= len(away) <= 40
                    and not day_re.match(home)
                    and not day_re.match(away)
                    and "uppdaterad" not in home.lower()
                    and "matcher" not in home.lower()
                ):
                    kickoff = current_date.replace(
                        hour=int(m_time.group(1)),
                        minute=int(m_time.group(2)),
                    ).astimezone(timezone.utc)
                    if min_dt <= kickoff <= max_dt:
                        fixtures.append({
                            "league": league_name,
                            "home": home,
                            "away": away,
                            "home_short": short_team_name(home),
                            "away_short": short_team_name(away),
                            "venue": "",
                            "kickoff": kickoff,
                        })
                    i += 2
                    continue
        i += 1

    return fixtures


def fetch_swedish_hockey_fixtures(window_start: datetime, window_end: datetime) -> list:
    """Hämtar spelscheman för SHL & HockeyAllsvenskan (Sportality API + hockeytabeller.se som reserv)."""
    min_dt = window_start - timedelta(days=14)
    max_dt = window_end + timedelta(days=1)
    fixtures = []

    for league_name, cfg in HOCKEY_SITES.items():
        league_fixtures = []
        api_base = cfg["api_base"]

        try:
            layout_resp = http.get(f"{api_base}/layout-info", timeout=15)
            layout_resp.raise_for_status()
            layout = layout_resp.json()

            ssgts = (
                layout.get("seasonSeriesGameTypeTeams")
                or layout.get("originalSeasonSeriesGameTypeTeams")
                or []
            )
            seen_params = set()
            for entry in ssgts:
                if not isinstance(entry, dict):
                    continue
                s_uuid = entry.get("seasonUuid") or (entry.get("season") or {}).get("uuid")
                ser_uuid = entry.get("seriesUuid") or (entry.get("series") or {}).get("uuid")
                gt_uuid = entry.get("gameTypeUuid") or (entry.get("gameType") or {}).get("uuid")
                if not (s_uuid and ser_uuid and gt_uuid):
                    continue
                key = (s_uuid, ser_uuid, gt_uuid)
                if key in seen_params:
                    continue
                seen_params.add(key)

                sched_resp = http.get(
                    f"{api_base}/game-schedule",
                    params={
                        "seasonUuid": s_uuid,
                        "seriesUuid": ser_uuid,
                        "gameTypeUuid": gt_uuid,
                    },
                    timeout=15,
                )
                if sched_resp.ok:
                    league_fixtures.extend(
                        _extract_sportality_games(sched_resp.json(), league_name, min_dt, max_dt)
                    )
                if len(seen_params) >= 3:
                    break
        except Exception as exc:
            print(f"  [Info] Sportality game-schedule ej tillgänglig för {league_name}: {exc}")

        if not league_fixtures:
            for ep in ("next-game-day", "last-game-day"):
                try:
                    r = http.get(f"{api_base}/{ep}", timeout=12)
                    if r.ok:
                        league_fixtures.extend(
                            _extract_sportality_games(r.json(), league_name, min_dt, max_dt)
                        )
                except Exception:
                    pass

        if not league_fixtures:
            try:
                r = http.get(cfg["fallback_html"], timeout=15)
                r.raise_for_status()
                league_fixtures.extend(
                    parse_hockeytabeller_html(r.text, league_name, min_dt, max_dt)
                )
            except Exception as exc:
                print(f"  [Info] Hockeytabeller ej tillgänglig för {league_name}: {exc}")

        print(f"  -> {league_name}: {len(league_fixtures)} matcher i fönstret.")
        fixtures.extend(league_fixtures)

    return fixtures


def _extract_nhl_api_games(data: dict, min_dt: datetime, max_dt: datetime) -> list:
    """Plockar ut NHL-matcher ur api-web.nhle.com/v1/schedule JSON."""
    fixtures = []
    for day_block in data.get("gameWeek", []):
        for g in day_block.get("games", []):
            start_raw = g.get("startTimeUTC") or ""
            if not start_raw:
                continue
            try:
                kickoff = datetime.fromisoformat(start_raw.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                continue
            if not (min_dt <= kickoff <= max_dt):
                continue

            h_obj = g.get("homeTeam") or {}
            a_obj = g.get("awayTeam") or {}

            h_place = (h_obj.get("placeName") or {}).get("default") or ""
            h_common = (h_obj.get("commonName") or {}).get("default") or ""
            a_place = (a_obj.get("placeName") or {}).get("default") or ""
            a_common = (a_obj.get("commonName") or {}).get("default") or ""

            home = (
                f"{h_place} {h_common}".strip()
                if (h_place and h_common and h_place.lower() not in h_common.lower())
                else (h_common or h_place)
            )
            away = (
                f"{a_place} {a_common}".strip()
                if (a_place and a_common and a_place.lower() not in a_common.lower())
                else (a_common or a_place)
            )
            venue = (g.get("venue") or {}).get("default") or ""

            if home and away:
                fixtures.append({
                    "league": "NHL",
                    "home": home,
                    "away": away,
                    "home_short": short_team_name(home),
                    "away_short": short_team_name(away),
                    "venue": venue,
                    "kickoff": kickoff,
                })
    return fixtures


def fetch_nhl_fixtures(window_start: datetime, window_end: datetime) -> list:
    """Hämtar NHL-matcher (2 veckor bakåt för repriser + kommande vecka) från NHL:s öppna Web API."""
    min_dt = window_start - timedelta(days=14)
    max_dt = window_end + timedelta(days=1)
    fixtures = []

    cur = min_dt
    while cur <= max_dt:
        date_str = cur.strftime("%Y-%m-%d")
        url = f"https://api-web.nhle.com/v1/schedule/{date_str}"
        try:
            resp = http.get(url, timeout=12)
            resp.raise_for_status()
            fixtures.extend(_extract_nhl_api_games(resp.json(), min_dt, max_dt))
        except Exception as exc:
            print(f"  [Info] NHL API ej tillgänglig ({date_str}): {exc}")
            break
        cur += timedelta(days=7)

    if fixtures:
        print(f"  -> NHL API: {len(fixtures)} matcher i fönstret.")
    return fixtures


def load_all_fixtures(window_start: datetime, window_end: datetime) -> list:
    """Slår ihop matcher från alla fotbolls- & hockeyligor utan dubbletter."""
    print("Hämtar spelscheman (PL, CL, Serie A, La Liga, Allsvenskan, Bundesliga, Ligue 1, SHL, HA, NHL m.fl.)...")
    combined = (
        fetch_fixturedownload_fixtures(window_start, window_end)
        + fetch_espn_fixtures(window_start, window_end)
        + fetch_swedish_hockey_fixtures(window_start, window_end)
        + fetch_nhl_fixtures(window_start, window_end)
    )

    dedup = {}
    for fx in combined:
        key = (
            fx["league"],
            fx["kickoff"].strftime("%Y%m%d"),
            canonical_team(fx["home"]),
            canonical_team(fx["away"]),
        )
        if key not in dedup:
            dedup[key] = fx
        elif not dedup[key]["venue"] and fx["venue"]:
            dedup[key]["venue"] = fx["venue"]

    result = list(dedup.values())
    print(f"Totalt {len(result)} matcher laddade för matchkoppling.")
    return result


def detect_team_from_venue(text: str) -> str:
    """Slår upp arenanamn i texten och returnerar motsvarande lagnamn om träff finns."""
    low = (text or "").lower()
    norm = normalize_text(text)
    for venue_key, team_name in VENUE_TO_TEAM.items():
        if venue_key in low or normalize_text(venue_key) in norm:
            return team_name
    return ""


def format_enriched_title(orig_title: str, suffix: str) -> str:
    """Kortar ner långa standardtitlar så både hemma- och bortalag syns i Gantt-schemat."""
    t = orig_title.strip()
    is_live = bool(re.match(r"^live\s*:", t, flags=re.IGNORECASE))
    t = re.sub(r"^live\s*:\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"^(fotboll|damfotboll|ishockey)\s*:\s*", "", t, flags=re.IGNORECASE)
    replacements = [
        (r"^engelska\s+premier\s+league$", "Premier League"),
        (r"^uefa\s+champions\s+league$", "Champions League"),
        (r"^italienska\s+serie\s+a$", "Serie A"),
        (r"^spanska\s+la\s*liga$", "La Liga"),
        (r"^spansk\s+fotboll$", "La Liga"),
        (r"^tyska\s+bundesliga$", "Bundesliga"),
        (r"^franska\s+ligue\s+1$", "Ligue 1"),
        (r"^portugisiska\s+primeira\s+liga$", "Primeira Liga"),
        (r"^uefa\s+europa\s+league$", "Europa League"),
        (r"^uefa\s+conference\s+league$", "Conference League"),
        (r"^engelska\s+championship$", "Championship"),
        (r"^nederländska\s+eredivisie$", "Eredivisie"),
        (r"^nhl(?:[-\s]+ishockey|\s+hockey)?$", "NHL"),
    ]
    for pat, repl in replacements:
        t = re.sub(pat, repl, t, flags=re.IGNORECASE)
    prefix = "Live: " if is_live else ""
    return f"{prefix}{t}: {suffix}"


def match_fixture(title: str, desc: str, start_dt: datetime, end_dt: datetime, match_leagues: list, fixtures: list):
    """
    Kopplar en TV-sändning till rätt match oavsett liga/land:
    1) Live-sändning: matchar liga + avsparkstid/nedsläpp inom sändningen + arena/lagnamn.
    2) Repris/eftersändning: matchar liga + arena (hemmalag) -> senaste spelade hemmamatch inom 21 dagar.
    """
    if not fixtures:
        return None, False

    low_all = f"{title} {desc}".lower()
    if any(w in low_all for w in ("höjdpunkter", "highlights", "magasin", "sammandrag", "review", "preview")):
        return None, False

    norm_all = normalize_text(f"{title} {desc}")
    venue_team_hint = detect_team_from_venue(f"{title} {desc}")

    # 1. Försök först hitta en live-match i sändningens tidsfönster
    live_candidates = []
    for fx in fixtures:
        if match_leagues and fx["league"] not in match_leagues:
            continue

        if not (start_dt - timedelta(minutes=60) <= fx["kickoff"] <= end_dt - timedelta(minutes=10)):
            continue

        score = 0
        venue_norm = normalize_text(fx["venue"])
        if venue_norm and venue_norm in norm_all:
            score += 12
        elif venue_norm:
            venue_core = re.sub(r"\b(stadium|arena|park|ground|field|estadio|stadio|stade)\b", "", venue_norm).strip()
            if len(venue_core) >= 5 and venue_core in norm_all:
                score += 10

        if venue_team_hint and teams_match(venue_team_hint, fx["home"]):
            score += 12

        home_s = normalize_text(fx["home_short"])
        away_s = normalize_text(fx["away_short"])
        if home_s and len(home_s) >= 3 and re.search(rf"\b{re.escape(home_s)}\b", norm_all):
            score += 8
        if away_s and len(away_s) >= 3 and re.search(rf"\b{re.escape(away_s)}\b", norm_all):
            score += 8

        live_candidates.append((score, fx))

    if live_candidates:
        live_candidates.sort(key=lambda x: x[0], reverse=True)
        best_score, best_fx = live_candidates[0]
        if best_score >= 8 or (len(live_candidates) == 1 and best_fx["league"] in match_leagues):
            return best_fx, False

    # 2. Repris / eftersändning: om vi vet arenan (hemmalaget), hitta senaste hemmamatchen före sändningen
    if venue_team_hint and "live" not in title.lower():
        replay_candidates = []
        for fx in fixtures:
            if match_leagues and fx["league"] not in match_leagues:
                continue
            if not teams_match(venue_team_hint, fx["home"]):
                continue
            if start_dt - timedelta(days=21) <= fx["kickoff"] <= start_dt - timedelta(minutes=60):
                replay_candidates.append(fx)

        if replay_candidates:
            replay_candidates.sort(key=lambda x: x["kickoff"], reverse=True)
            return replay_candidates[0], True

    return None, False


def enrich_sport_program(title: str, desc: str, start_dt: datetime, end_dt: datetime, match_leagues: list, fixtures: list):
    """Berikar titel och beskrivning med både hemma- och bortalag, starttid och arena."""
    low_all = f"{title} {desc}".lower()
    if any(w in low_all for w in ("höjdpunkter", "highlights", "magasin", "sammandrag", "review", "preview")):
        return title, desc, False

    fx, is_replay = match_fixture(title, desc, start_dt, end_dt, match_leagues, fixtures)

    if fx:
        short_match = f"{fx['home_short']} – {fx['away_short']}"
        full_match = f"{fx['home']} – {fx['away']}"
        kickoff_dt_local = fx["kickoff"].astimezone(SE_TZ)
        kickoff_str = (
            kickoff_dt_local.strftime("%d/%m %H:%M")
            if is_replay
            else kickoff_dt_local.strftime("%H:%M")
        )

        title_low = title.lower()
        if fx["home_short"].lower() not in title_low or fx["away_short"].lower() not in title_low:
            title = format_enriched_title(title, short_match)

        venue_part = f" | Arena: {fx['venue']}" if fx["venue"] else ""
        start_word = "Nedsläpp" if fx["league"] in ("SHL", "HockeyAllsvenskan", "NHL") else "Avspark"
        label_prefix = "Repris" if is_replay else "Match"
        info_prefix = f"{label_prefix}: {full_match} ({start_word} {kickoff_str}{venue_part})."
        if full_match.lower() not in desc.lower():
            desc = f"{info_prefix} {desc}".strip()

        return title, desc, True

    # Reserv: matcha arenanamn -> hemmalag om inget spelschema matchade
    team_name = detect_team_from_venue(f"{title} {desc}")
    if team_name:
        short_name = short_team_name(team_name)
        title_low = title.lower()
        if short_name.lower() not in title_low and (match_leagues or "fotboll" in title_low or "hockey" in title_low):
            title = format_enriched_title(title, short_name)
        if team_name.lower() not in desc.lower():
            desc = f"Lag/Hemmalag: {team_name}. {desc}".strip()
        return title, desc, True

    return title, desc, False


def parse_episode_num(elem) -> str:
    """Läser ut säsong/avsnitt från XMLTV (onscreen eller xmltv_ns)."""
    for ep in elem.findall("episode-num"):
        system = (ep.attrib.get("system") or "").lower()
        val = (ep.text or "").strip()
        if not val:
            continue
        if system == "onscreen":
            return val
        if system == "xmltv_ns":
            parts = val.split(".")
            try:
                s_raw = parts[0].split("/")[0].strip() if len(parts) > 0 else ""
                e_raw = parts[1].split("/")[0].strip() if len(parts) > 1 else ""
                s_num = int(s_raw) + 1 if s_raw else None
                e_num = int(e_raw) + 1 if e_raw else None
                if s_num and e_num:
                    return f"S{s_num:02d}E{e_num:02d}"
                if e_num:
                    return f"Avsnitt {e_num}"
            except ValueError:
                continue
    return ""


def extract_rich_description(elem, title: str) -> str:
    """Samlar undertitel, alla desc-taggar, årtal, avsnitt och medverkande från XMLTV."""
    parts = []

    sub_title = (elem.findtext("sub-title") or "").strip()
    if sub_title and sub_title.lower() not in title.lower():
        parts.append(sub_title)

    seen_desc = set()
    for d in elem.findall("desc"):
        txt = (d.text or "").strip()
        if txt and txt.lower() not in seen_desc:
            seen_desc.add(txt.lower())
            parts.append(txt)

    meta_bits = []
    year = (elem.findtext("date") or "").strip()[:4]
    if year.isdigit():
        meta_bits.append(year)

    ep = parse_episode_num(elem)
    if ep:
        meta_bits.append(ep)

    credits_el = elem.find("credits")
    if credits_el is not None:
        directors = [(el.text or "").strip() for el in credits_el.findall("director") if el.text and el.text.strip()]
        actors = [(el.text or "").strip() for el in credits_el.findall("actor") if el.text and el.text.strip()]
        presenters = [(el.text or "").strip() for el in credits_el.findall("presenter") if el.text and el.text.strip()]

        if directors:
            meta_bits.append(f"Regi: {', '.join(directors[:2])}")
        if actors:
            meta_bits.append(f"Med: {', '.join(actors[:4])}")
        elif presenters:
            meta_bits.append(f"Programledare: {', '.join(presenters[:2])}")

    full_desc = " ".join(parts).strip()
    if meta_bits:
        meta_str = " • ".join(meta_bits)
        full_desc = f"{full_desc} [{meta_str}]".strip() if full_desc else meta_str

    return full_desc[:900]


def main():
    now_utc = datetime.now(timezone.utc)
    window_start = now_utc - timedelta(hours=2)
    window_end = now_utc + timedelta(days=DAYS_AHEAD)

    # 1. Hämta matchscheman för alla fotbolls- och hockeyligor
    fixtures = load_all_fixtures(window_start, window_end)

    # 2. Ladda ner svensk XMLTV-tablå
    print(f"Laddar ner svensk TV-tablå från {EPG_URL}...")
    resp = http.get(EPG_URL, timeout=60)
    resp.raise_for_status()

    raw_bytes = resp.content
    if EPG_URL.endswith(".gz") or raw_bytes[:2] == b"\x1f\x8b":
        xml_stream = gzip.GzipFile(fileobj=io.BytesIO(raw_bytes))
    else:
        xml_stream = io.BytesIO(raw_bytes)

    # 3. Rensa gamla program som redan slutat
    cutoff_iso = (now_utc - timedelta(hours=3)).isoformat()
    supabase.table("tv_schedule").delete().lt("end_time", cutoff_iso).execute()

    channels = {}
    records = {}
    league_counts = {k: 0 for k in LEAGUE_PATTERNS}
    enriched_count = 0
    unmatched_samples = []
    matched_sport_channels = set()

    print("Läser kanaler, program och berikar med matchdata...")
    for event, elem in ET.iterparse(xml_stream, events=("end",)):
        tag = elem.tag

        if tag == "channel":
            ch_id = elem.attrib.get("id", "").strip()
            disp = elem.findtext("display-name") or ch_id
            if ch_id:
                channels[ch_id] = clean_channel_name(disp)
            elem.clear()

        elif tag == "programme":
            ch_id = elem.attrib.get("channel", "").strip()
            ch_name = channels.get(ch_id, clean_channel_name(ch_id))

            start_dt = parse_xmltv_time(elem.attrib.get("start", ""))
            end_dt = parse_xmltv_time(elem.attrib.get("stop", ""))

            if start_dt and end_dt and end_dt >= window_start and start_dt <= window_end:
                title = (elem.findtext("title") or "").strip()
                desc = extract_rich_description(elem, title)
                categories = [
                    c.text.strip()
                    for c in elem.findall("category")
                    if c.text and c.text.strip()
                ]

                is_sport, sport_tags, match_leagues = detect_sport_and_leagues(
                    title, desc, categories, ch_name
                )

                if title and (is_wanted_channel(ch_name) or sport_tags):
                    if is_sport:
                        matched_sport_channels.add(ch_name)
                        title, desc, was_enriched = enrich_sport_program(
                            title, desc, start_dt, end_dt, match_leagues, fixtures
                        )
                        if was_enriched:
                            enriched_count += 1
                        elif (
                            match_leagues
                            and "live" in title.lower()
                            and "studio" not in title.lower()
                        ):
                            if len(unmatched_samples) < 8:
                                unmatched_samples.append(
                                    f"{ch_name} {start_dt.astimezone(SE_TZ).strftime('%d/%m %H:%M')} | {title} | {desc[:120]}"
                                )

                    rec_id = f"{ch_id}__{int(start_dt.timestamp())}"
                    records[rec_id] = {
                        "id": rec_id,
                        "channel_id": ch_id,
                        "channel_name": ch_name,
                        "title": title,
                        "description": desc[:900],
                        "start_time": start_dt.isoformat(),
                        "end_time": end_dt.isoformat(),
                        "categories": categories[:5],
                        "is_sport": is_sport,
                        "sport_tags": sport_tags,
                    }
                    for lg in sport_tags:
                        league_counts[lg] += 1

            elem.clear()

    all_rows = list(records.values())
    print(f"Hittade {len(all_rows)} program för kommande {DAYS_AHEAD} dagar ({enriched_count} sportprogram berikade med lag/matchdata).")
    print("Matchade huvudligor:", league_counts)
    tv4_viaplay = sorted(c for c in matched_sport_channels if any(k in c.lower() for k in ("tv4", "v sport", "viaplay", "viasat")))
    print(f"TV4/V Sport/Viaplay-kanaler i EPG ({len(tv4_viaplay)}): {', '.join(tv4_viaplay)}")
    if unmatched_samples:
        print("Exempel på live-sändningar som saknade lag/arena i EPG-texten:")
        for s in unmatched_samples:
            print("  -", s)

    # Spara i buntar om 200
    saved = 0
    for i in range(0, len(all_rows), 200):
        batch = all_rows[i : i + 200]
        supabase.table("tv_schedule").upsert(batch).execute()
        saved += len(batch)
        if saved % 1000 == 0 or saved == len(all_rows):
            print(f"  ... {saved}/{len(all_rows)} program sparade i Supabase")

    print("Klar med TV-tablån!")


if __name__ == "__main__":
    main()
