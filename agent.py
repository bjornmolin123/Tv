import gzip
import io
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

TMDB_API_KEY = os.environ["TMDB_API_KEY"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]

REGION = "SE"
PAGES_PER_GENRE = 2         # 2 sidor = topp 40 titlar per genre och streamingtjänst
MIN_TMDB_VOTES = 50         # Filtrerar bort okända 1-rösts-titlar men behåller svenska serier
MIN_IMDB_VOTES_DB = 500     # Minsta antal IMDb-röster för att sparas i katalogen
MAX_WORKERS = 8             # Parallella anrop (snabbar upp 6–8x utan att slå i TMDB:s tak)
MAX_NOTIFS_PER_RUN = 5      # Skydd så mobilen inte spammas

# Exakta tjänstenamn (gemener) som vi vill bevaka i Sverige
ALLOWED_PROVIDER_NAMES = {
    "netflix",
    "hbo max",
    "max",
    "apple tv+",
    "apple tv",
    "skyshowtime",
    "disney plus",
    "disney+",
    "svt play",
    "svt",
    "tv4 play",
    "tv4 play+",
}

supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
_thread_local = threading.local()


def get_http_session():
    if not hasattr(_thread_local, "session"):
        _thread_local.session = requests.Session()
    return _thread_local.session


def tmdb_get(url, params, retries=3):
    session = get_http_session()
    for attempt in range(retries):
        try:
            resp = session.get(url, params=params, timeout=20)
            if resp.status_code == 429:
                wait = float(resp.headers.get("Retry-After", 1.5))
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException:
            if attempt == retries - 1:
                return {}
            time.sleep(0.8 * (attempt + 1))
    return {}


def get_settings():
    res = supabase.table("settings").select("*").eq("id", 1).limit(1).execute()
    rows = res.data or []
    return rows[0] if rows else {}


def get_already_notified():
    """Hämtar alla redan notifierade ID:n (paginerat förbi Supabase 1000-gräns)."""
    already = set()
    offset = 0
    step = 1000
    while True:
        res = (
            supabase.table("media_items")
            .select("id")
            .eq("notified", True)
            .range(offset, offset + step - 1)
            .execute()
        )
        rows = res.data or []
        for row in rows:
            already.add(row["id"])
        if len(rows) < step:
            break
        offset += step
    return already


def load_imdb_ratings(min_votes_filter=MIN_IMDB_VOTES_DB):
    print("Laddar ner IMDb:s betygsfil...")
    url = "https://datasets.imdbws.com/title.ratings.tsv.gz"
    resp = get_http_session().get(url, timeout=60)
    resp.raise_for_status()

    ratings = {}
    with gzip.open(io.BytesIO(resp.content), "rt", encoding="utf-8") as f:
        next(f)  # Hoppa över rubrikraden
        for line in f:
            tconst, avg_rating, num_votes = line.strip().split("\t")
            votes = int(num_votes)
            if votes >= min_votes_filter:
                ratings[tconst] = (float(avg_rating), votes)
    print(f"Laddade {len(ratings)} IMDb-betyg.")
    return ratings


def get_target_providers(media_type):
    """Hämtar TMDB:s aktuella ID:n för dina 7 tjänster i Sverige."""
    url = f"https://api.themoviedb.org/3/watch/providers/{media_type}"
    res = tmdb_get(url, {"api_key": TMDB_API_KEY, "watch_region": REGION})

    matched = {}
    for p in res.get("results", []):
        name = p.get("provider_name", "").strip()
        if name.lower() in ALLOWED_PROVIDER_NAMES:
            matched[p["provider_id"]] = name
    return matched


def get_genre_map(media_type):
    url = f"https://api.themoviedb.org/3/genre/{media_type}/list"
    res = tmdb_get(url, {"api_key": TMDB_API_KEY, "language": "sv-SE"})
    return {g["id"]: g["name"] for g in res.get("genres", [])}


def _fetch_discover_page(media_type, params):
    url = f"https://api.themoviedb.org/3/discover/{media_type}"
    data = tmdb_get(url, params)
    return data.get("results", [])


def fetch_discover_by_genre_and_provider(media_type, target_providers, genre_map):
    """
    Hämtar topp 40 (2 sidor) per genre och streamingtjänst sorterat på betyg,
    samt 1 sida populärast just nu per tjänst för att fånga helt nya släpp.
    """
    tasks = []

    for provider_id in target_providers:
        # 1. Topp 40 per genre för denna streamingtjänst
        for genre_id in genre_map:
            for page in range(1, PAGES_PER_GENRE + 1):
                tasks.append({
                    "api_key": TMDB_API_KEY,
                    "language": "sv-SE",
                    "watch_region": REGION,
                    "with_watch_providers": str(provider_id),
                    "with_watch_monetization_types": "flatrate|free|ads",
                    "with_genres": str(genre_id),
                    "sort_by": "vote_average.desc",
                    "vote_count.gte": MIN_TMDB_VOTES,
                    "page": page,
                })

        # 2. Aktuella/populära nyheter per tjänst (fångar nya släpp direkt)
        tasks.append({
            "api_key": TMDB_API_KEY,
            "language": "sv-SE",
            "watch_region": REGION,
            "with_watch_providers": str(provider_id),
            "with_watch_monetization_types": "flatrate|free|ads",
            "sort_by": "popularity.desc",
            "page": 1,
        })

    print(
        f"Skannar {len(target_providers)} tjänster x {len(genre_map)} genrer "
        f"({len(tasks)} sökningar för {media_type})..."
    )

    unique_items = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(_fetch_discover_page, media_type, p) for p in tasks]
        for done_count, future in enumerate(as_completed(futures), 1):
            for item in future.result():
                unique_items[item["id"]] = item
            if done_count % 80 == 0 or done_count == len(tasks):
                print(f"  ... {done_count}/{len(tasks)} sökningar klara ({len(unique_items)} unika titlar hittade)")

    return list(unique_items.values())


def fetch_details(media_type, tmdb_id):
    url = f"https://api.themoviedb.org/3/{media_type}/{tmdb_id}"
    params = {
        "api_key": TMDB_API_KEY,
        "language": "sv-SE",
        "append_to_response": "external_ids,watch/providers",
    }
    return tmdb_get(url, params)


def build_record(media_type, item, target_providers, genre_map, imdb_ratings, already_notified):
    tmdb_id = item["id"]
    item_id = f"{media_type}_{tmdb_id}"

    details = fetch_details(media_type, tmdb_id)
    if not details:
        return None

    imdb_id = details.get("external_ids", {}).get("imdb_id")
    if not imdb_id or imdb_id not in imdb_ratings:
        return None

    rating, votes = imdb_ratings[imdb_id]

    se_providers = details.get("watch/providers", {}).get("results", {}).get(REGION, {})
    available = (
        se_providers.get("flatrate", [])
        + se_providers.get("free", [])
        + se_providers.get("ads", [])
    )
    provider_names = sorted({
        p["provider_name"]
        for p in available
        if p["provider_id"] in target_providers
    })
    if not provider_names:
        return None

    genres = [genre_map[g_id] for g_id in item.get("genre_ids", []) if g_id in genre_map]
    title = item.get("title") or item.get("name") or "Okänd titel"
    release_date = item.get("release_date") or item.get("first_air_date") or ""

    return {
        "id": item_id,
        "tmdb_id": tmdb_id,
        "media_type": media_type,
        "imdb_id": imdb_id,
        "title": title,
        "overview": item.get("overview") or "",
        "poster_path": item.get("poster_path") or "",
        "release_date": release_date,
        "imdb_rating": rating,
        "imdb_votes": votes,
        "genres": genres,
        "providers": provider_names,
        "notified": item_id in already_notified,
    }


def send_notification(topic, item):
    if not topic:
        return
    providers_str = ", ".join(item["providers"]) if item["providers"] else "Streaming"
    typ = "Film" if item["media_type"] == "movie" else "Serie"
    payload = {
        "topic": topic,
        "title": f"Ny topp-{typ.lower()}: {item['title']} ({item['imdb_rating']} ★)",
        "message": f"Finns på: {providers_str}\nRöster: {item['imdb_votes']:,}\n\n{item['overview'][:180]}",
        "click": f"https://www.imdb.com/title/{item['imdb_id']}/",
        "tags": ["tv" if item["media_type"] == "tv" else "clapper"],
    }
    get_http_session().post("https://ntfy.sh", json=payload, timeout=10)


def main():
    start_time = time.time()
    settings = get_settings()
    min_rating = float(settings.get("min_imdb_rating") or 7.5)
    min_votes = int(settings.get("min_votes") or 1000)
    ntfy_topic = (settings.get("ntfy_topic") or "").strip()

    print(f"Inställningar: IMDb >= {min_rating}, Röster >= {min_votes}, ntfy='{ntfy_topic}'")

    already_notified = get_already_notified()
    imdb_ratings = load_imdb_ratings()
    notifs_sent = 0
    total_saved = 0

    for media_type in ["movie", "tv"]:
        target_providers = get_target_providers(media_type)
        print(f"\nBevakar för {media_type}: {list(target_providers.values())}")

        if not target_providers:
            continue

        genre_map = get_genre_map(media_type)
        discovered = fetch_discover_by_genre_and_provider(media_type, target_providers, genre_map)
        print(f"Hämtar detaljer & IMDb-betyg för {len(discovered)} unika titlar ({media_type})...")

        batch = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [
                executor.submit(
                    build_record,
                    media_type,
                    item,
                    target_providers,
                    genre_map,
                    imdb_ratings,
                    already_notified,
                )
                for item in discovered
            ]

            for idx, future in enumerate(as_completed(futures), 1):
                record = future.result()
                if record:
                    if (
                        not record["notified"]
                        and record["imdb_rating"] >= min_rating
                        and record["imdb_votes"] >= min_votes
                        and notifs_sent < MAX_NOTIFS_PER_RUN
                    ):
                        print(
                            f"  -> Skickar notis för {record['title']} ({record['imdb_rating']}) "
                            f"på {', '.join(record['providers'])}"
                        )
                        send_notification(ntfy_topic, record)
                        record["notified"] = True
                        notifs_sent += 1

                    batch.append(record)

                if len(batch) >= 50:
                    supabase.table("media_items").upsert(batch).execute()
                    total_saved += len(batch)
                    batch = []
                    print(f"  ... {idx}/{len(discovered)} genomgångna ({total_saved} sparade i Supabase)")

        if batch:
            supabase.table("media_items").upsert(batch).execute()
            total_saved += len(batch)
            print(f"  ... {len(discovered)}/{len(discovered)} genomgångna ({total_saved} sparade i Supabase)")

    elapsed = int(time.time() - start_time)
    print(f"\nKlar på {elapsed}s! Sparade {total_saved} titlar till Supabase och skickade {notifs_sent} nya notiser.")


if __name__ == "__main__":
    main()
