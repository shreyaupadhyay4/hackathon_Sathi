"""Nearby hospitals / clinics / pharmacies / police from OpenStreetMap (Overpass API), plus Nominatim."""
import asyncio
import logging
import math
import re
import time

from .config import settings

TYPE_FILTERS = {
    "hospital": ['["amenity"="hospital"]', '["healthcare"="hospital"]'],
    "clinic": ['["amenity"~"^(clinic|doctors)$"]', '["healthcare"~"^(clinic|doctor|centre)$"]'],
    "pharmacy": ['["amenity"="pharmacy"]', '["healthcare"="pharmacy"]'],
    "police": ['["amenity"="police"]'],
}
NOMINATIM_TYPE_MATCHES = {
    "hospital": {"hospital"},
    "clinic": {"clinic", "doctors", "doctor"},
    "pharmacy": {"pharmacy"},
    "police": {"police"},
}
ALL_TYPES = list(TYPE_FILTERS)
RADII = [3000, 8000, 20000]  # metres; widen only if too few results
FAST_TIMEOUT = 3.0
FAST_PATH_DEADLINE = 2.2
FAST_NOMINATIM_DEADLINE = 0.55
NOMINATIM_NEARBY_RADIUS = 20000
NEARBY_QUERY_DEADLINE = 30
NEARBY_OVERPASS_DEADLINE = 12
NEARBY_NOMINATIM_DEADLINE = 20
NOMINATIM_TOTAL_DEADLINE = 20
NOMINATIM_TIMEOUT = 15
HEALTH_TTL = 60

_cache: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 600
_health_cache: tuple[float, dict] | None = None
_nominatim_lock = asyncio.Lock()
_geo_cache: dict[str, tuple[float, object]] = {}
_nominatim_last_request = 0.0


def haversine(lat1, lon1, lat2, lon2) -> float:
    """Distance in metres."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    a = min(1.0, max(0.0, a))
    return 2 * r * math.asin(math.sqrt(a))


def build_query(lat: float, lon: float, radius: int, types: list[str], timeout: int = 20) -> str:
    parts = []
    for t in types:
        for flt in TYPE_FILTERS[t]:
            parts.append(f"nwr{flt}(around:{radius},{lat:.5f},{lon:.5f});")
    return f"[out:json][timeout:{timeout}];(" + "".join(parts) + ");out center tags 150;"


def classify(tags: dict) -> str | None:
    if not isinstance(tags, dict):
        return None
    am, hc = tags.get("amenity", ""), tags.get("healthcare", "")
    if am == "hospital" or hc == "hospital":
        return "hospital"
    if am == "police":
        return "police"
    if am == "pharmacy" or hc == "pharmacy":
        return "pharmacy"
    if am in ("clinic", "doctors") or hc in ("clinic", "doctor", "centre"):
        return "clinic"
    return None


def clean_phone(raw: str | None) -> str | None:
    if not isinstance(raw, str) or not raw:
        return None
    first = re.split(r"[;,/]", raw)[0].strip()
    digits = re.sub(r"[^\d+]", "", first)
    return digits if len(re.sub(r"\D", "", digits)) >= 5 else None


def gmaps_dir(lat, lon) -> str:
    return f"https://www.google.com/maps/dir/?api=1&destination={lat},{lon}&travelmode=driving"


def osm_dir(lat, lon, to_lat, to_lon) -> str:
    return f"https://www.openstreetmap.org/directions?from={lat},{lon}&to={to_lat},{to_lon}"


def parse_elements(elements: list[dict], lat: float, lon: float, per_type: int = 10) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {t: [] for t in ALL_TYPES}
    for el in elements:
        if not isinstance(el, dict):
            continue
        tags = el.get("tags") or {}
        kind = classify(tags)
        if not kind:
            continue
        center = el.get("center")
        center = center if isinstance(center, dict) else {}
        la = el.get("lat") if el.get("lat") is not None else center.get("lat")
        lo = el.get("lon") if el.get("lon") is not None else center.get("lon")
        if la is None or lo is None:
            continue
        try:
            la, lo = float(la), float(lo)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(la) or not -90 <= la <= 90 or not math.isfinite(lo) or not -180 <= lo <= 180:
            continue
        name = tags.get("name:hi") or tags.get("name") or tags.get("name:en") or ""
        addr = ", ".join(x for x in [tags.get("addr:housename"), tags.get("addr:street"),
                                     tags.get("addr:suburb") or tags.get("addr:city")] if x)
        out[kind].append({
            "id": f'{el.get("type", "n")[0]}{el.get("id")}',
            "type": kind,
            "name": name,
            "name_en": tags.get("name:en") or tags.get("name") or "",
            "lat": la, "lon": lo,
            "distance_m": round(haversine(lat, lon, la, lo)),
            "phone": clean_phone(tags.get("phone") or tags.get("contact:phone")),
            "hours": tags.get("opening_hours"),
            "emergency": tags.get("emergency") == "yes",
            "address": addr,
            "directions_google": gmaps_dir(la, lo),
            "directions_osm": osm_dir(lat, lon, la, lo),
        })
    for kind, items in out.items():
        items.sort(key=lambda x: x["distance_m"])
        # drop near-duplicates (same name within 150 m: a hospital mapped as node + building)
        dedup: list[dict] = []
        for it in items:
            if it["name"] and any(d["name"] == it["name"] and haversine(d["lat"], d["lon"], it["lat"], it["lon"]) < 150
                                  for d in dedup):
                continue
            dedup.append(it)
        out[kind] = dedup[:per_type]
    return out


async def _overpass(query: str, timeout: float = 8, backoff_base: float = 0.25) -> dict:
    import httpx  # imported lazily so pure functions stay testable without it

    last_error = "no Overpass server configured"
    headers = {"User-Agent": settings.user_agent}
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as c:
        for index, url in enumerate(settings.overpass_urls):
            try:
                r = await c.post(url, data={"data": query})
                if r.status_code == 200:
                    try:
                        payload = r.json()
                        if isinstance(payload, dict) and isinstance(payload.get("elements"), list):
                            return payload
                        last_error = "Overpass returned an invalid response"
                    except ValueError:
                        last_error = "Overpass returned invalid JSON"
                else:
                    last_error = f"Overpass returned HTTP {r.status_code}"
                    if r.status_code == 400:
                        break
            except httpx.RequestError as e:
                last_error = f"Overpass request failed ({type(e).__name__})"
            if index + 1 < len(settings.overpass_urls):
                await asyncio.sleep(backoff_base * (2 ** index))
    raise RuntimeError(last_error)


def _cached(key: str) -> tuple[float, dict] | None:
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit
    return None


def _save_cache(key: str, payload: dict) -> None:
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (time.time(), payload)


async def nearby_nominatim(
    lat: float, lon: float, types: list[str], radius_m: int = NOMINATIM_NEARBY_RADIUS
) -> dict:
    """Use bounded Nominatim POI search when Overpass mirrors are unavailable."""
    center_lat, center_lon = round(lat, 3), round(lon, 3)
    lat_delta = radius_m / 111_320
    lon_delta = lat_delta / max(math.cos(math.radians(center_lat)), 0.01)
    south, north = max(-90, center_lat - lat_delta), min(90, center_lat + lat_delta)
    west, east = max(-180, center_lon - lon_delta), min(180, center_lon + lon_delta)
    viewbox = f"{west:.5f},{north:.5f},{east:.5f},{south:.5f}"
    elements = []
    # Keep a useful fallback for every filter shown in the Nearby screen.
    for kind in ("hospital", "pharmacy", "clinic", "police"):
        if kind not in types:
            continue
        data = await _nominatim("/search", {
            "q": kind,
            "countrycodes": "in",
            "viewbox": viewbox,
            "bounded": 1,
            "limit": 50,
            "addressdetails": 1,
            "extratags": 1,
        })
        if not isinstance(data, list):
            raise RuntimeError("Nominatim nearby search returned an invalid response")
        for place in data:
            if not isinstance(place, dict):
                continue
            category = place.get("category") or place.get("class")
            place_type = place.get("type")
            if category not in ("amenity", "healthcare") or place_type not in NOMINATIM_TYPE_MATCHES[kind]:
                continue
            try:
                place_lat, place_lon = float(place["lat"]), float(place["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if haversine(lat, lon, place_lat, place_lon) > radius_m:
                continue
            address = place.get("address") or {}
            extra = place.get("extratags") or {}
            if not isinstance(address, dict):
                address = {}
            if not isinstance(extra, dict):
                extra = {}
            tags = {
                category: place_type,
                "name": place.get("name") or str(place.get("display_name", "")).split(",")[0],
                "phone": extra.get("phone") or extra.get("contact:phone"),
                "opening_hours": extra.get("opening_hours"),
                "emergency": extra.get("emergency"),
                "addr:street": address.get("road"),
                "addr:suburb": address.get("suburb") or address.get("neighbourhood"),
                "addr:city": address.get("city") or address.get("town") or address.get("village"),
            }
            # Preserve explicit OSM tags when Nominatim supplies them; they help
            # keep clinic and healthcare=doctor results classified correctly.
            for tag in ("amenity", "healthcare"):
                if extra.get(tag):
                    tags[tag] = extra[tag]
            elements.append({
                "type": place.get("osm_type", "node"),
                "id": place.get("osm_id"),
                "lat": place_lat,
                "lon": place_lon,
                "tags": {key: value for key, value in tags.items() if value},
            })
    parsed = parse_elements(elements, lat, lon)
    return {
        "center": {"lat": lat, "lon": lon},
        "radius_m": radius_m,
        "results": {kind: parsed[kind] if kind in types else [] for kind in types},
        "source": "OpenStreetMap contributors via Nominatim",
        "fetched_at": time.time(),
        "cached": False,
    }


async def nearby_fast(lat: float, lon: float) -> dict:
    """Fetch only hospitals within 3 km, with a short deadline for the SOS path."""
    key = f"{lat:.3f},{lon:.3f},hospital@3000"
    hit = _cached(key)
    if hit:
        return {**hit[1], "cached": True}
    try:
        data = await asyncio.wait_for(
            _overpass(
                build_query(lat, lon, 3000, ["hospital"], timeout=3),
                timeout=FAST_TIMEOUT,
                backoff_base=0.05,
            ),
            timeout=FAST_PATH_DEADLINE,
        )
    except (RuntimeError, asyncio.TimeoutError):
        stale = _cache.get(key)
        if stale:
            return {**stale[1], "cached": True, "stale": True}
        try:
            # Keep Nominatim as a quick fallback, but never let it hold up SOS.
            return await asyncio.wait_for(
                nearby_nominatim(lat, lon, ["hospital"], radius_m=3000),
                timeout=FAST_NOMINATIM_DEADLINE,
            )
        except Exception as error:
            logging.getLogger("overpass").warning(
                "Nominatim fast fallback failed (%s)", type(error).__name__
            )
            return {
                "center": {"lat": lat, "lon": lon},
                "radius_m": 3000,
                "results": {"hospital": []},
                "source": "OpenStreetMap services temporarily unavailable",
                "fetched_at": time.time(),
                "cached": False,
                "stale": True,
            }
    result = parse_elements(data.get("elements", []), lat, lon)
    payload = {
        "center": {"lat": lat, "lon": lon},
        "radius_m": 3000,
        "results": {"hospital": result["hospital"]},
        "source": "OpenStreetMap contributors (ODbL) via Overpass API",
        "fetched_at": time.time(),
        "cached": False,
    }
    _save_cache(key, payload)
    return payload


async def nearby(lat: float, lon: float, types: list[str]) -> dict:
    types = [t for t in types if t in TYPE_FILTERS] or ALL_TYPES
    key = f"{lat:.3f},{lon:.3f},{','.join(sorted(types))}"
    hit = _cache.get(key)
    fresh_hit = _cached(key)
    if fresh_hit:
        return {**fresh_hit[1], "cached": True}

    need = "hospital" if "hospital" in types else types[0]
    result, used = {t: [] for t in ALL_TYPES}, RADII[0]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + NEARBY_QUERY_DEADLINE
    overpass_deadline = min(deadline, loop.time() + NEARBY_OVERPASS_DEADLINE)
    try:
        for radius in RADII:
            used = radius
            remaining = min(deadline, overpass_deadline) - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError
            data = await asyncio.wait_for(
                _overpass(build_query(lat, lon, radius, types)),
                timeout=remaining,
            )
            result = parse_elements(data.get("elements", []), lat, lon)
            if len(result[need]) >= 3:
                break
    except (RuntimeError, asyncio.TimeoutError):
        if hit:
            return {**hit[1], "cached": True, "stale": True}
        fallback_timeout = min(NEARBY_NOMINATIM_DEADLINE, deadline - loop.time())
        if fallback_timeout <= 0:
            raise asyncio.TimeoutError
        return await asyncio.wait_for(
            nearby_nominatim(lat, lon, types),
            timeout=fallback_timeout,
        )
    payload = {
        "center": {"lat": lat, "lon": lon},
        "radius_m": used,
        "results": {t: result[t] for t in types},
        "source": "OpenStreetMap contributors (ODbL) via Overpass API",
        "fetched_at": time.time(),
        "cached": False,
    }
    _save_cache(key, payload)
    return payload


async def health() -> dict:
    """Probe Overpass at most once per minute so health checks do not add load."""
    global _health_cache
    now = time.time()
    if _health_cache and now - _health_cache[0] < HEALTH_TTL:
        return dict(_health_cache[1])
    try:
        await asyncio.wait_for(
            _overpass("[out:json][timeout:2];node(0);out;", timeout=3.0, backoff_base=0.05),
            timeout=2.5,
        )
        status = {"reachable": True, "checked_at": time.time()}
    except (RuntimeError, asyncio.TimeoutError):
        status = {"reachable": False, "checked_at": time.time()}
    _health_cache = (time.time(), status)
    return dict(status)


async def _nominatim(path: str, params: dict):
    global _nominatim_last_request
    import httpx

    key = path + repr(sorted(params.items()))
    hit = _geo_cache.get(key)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    async with _nominatim_lock:  # policy: max 1 request per second
        hit = _geo_cache.get(key)
        if hit and time.time() - hit[0] < 86400:
            return hit[1]
        for attempt in range(2):
            wait = 1.1 - (time.monotonic() - _nominatim_last_request)
            if wait > 0:
                await asyncio.sleep(wait)
            _nominatim_last_request = time.monotonic()
            try:
                async with httpx.AsyncClient(
                    timeout=NOMINATIM_TIMEOUT,
                    headers={"User-Agent": settings.user_agent},
                ) as c:
                    r = await c.get(
                        f"{settings.nominatim_url.rstrip('/')}{path}",
                        params={**params, "format": "jsonv2"},
                    )
                if r.status_code in {408, 429, 500, 502, 503, 504} and attempt == 0:
                    try:
                        requested_wait = float(r.headers.get("Retry-After", "1.1"))
                        retry_after = min(5.0, max(1.1, requested_wait)) if math.isfinite(requested_wait) else 1.1
                    except ValueError:
                        retry_after = 1.1
                    await asyncio.sleep(retry_after)
                    continue
                r.raise_for_status()
                data = r.json()
                break
            except httpx.HTTPStatusError:
                raise
            except httpx.RequestError:
                if attempt:
                    raise
                await asyncio.sleep(0.2)
    if not isinstance(data, (dict, list)):
        raise RuntimeError("Nominatim returned an invalid response")
    if len(_geo_cache) >= 2000:
        _geo_cache.clear()
    _geo_cache[key] = (time.time(), data)
    return data


async def geocode(q: str) -> list[dict]:
    data = await asyncio.wait_for(
        _nominatim("/search", {"q": q, "countrycodes": "in", "limit": 5}),
        timeout=NOMINATIM_TOTAL_DEADLINE,
    )
    if not isinstance(data, list):
        raise RuntimeError("Nominatim geocoding returned an invalid response")
    results = []
    for place in data:
        if not isinstance(place, dict):
            continue
        try:
            lat, lon = float(place["lat"]), float(place["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(lat) or not -90 <= lat <= 90 or not math.isfinite(lon) or not -180 <= lon <= 180:
            continue
        results.append({"name": str(place.get("display_name", "")), "lat": lat, "lon": lon})
    return results


async def reverse(lat: float, lon: float) -> str:
    d = await asyncio.wait_for(
        _nominatim("/reverse", {"lat": f"{lat:.4f}", "lon": f"{lon:.4f}", "zoom": 16}),
        timeout=NOMINATIM_TOTAL_DEADLINE,
    )
    return str(d.get("display_name", "")) if isinstance(d, dict) else ""


def health_cache_status() -> str:
    return "cached" if _health_cache is not None else "uncached"
