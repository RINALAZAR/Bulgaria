"""זיהוי טיולים: רצפים של תמונות שצולמו רחוק מהבית, וקביעת שם לפי מקום וזמן."""
from __future__ import annotations

import json
import math
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from .scan import Media

COUNTRY_HE = {
    "IL": "ישראל", "BG": "בולגריה", "IT": "איטליה", "GR": "יוון", "CY": "קפריסין", "TR": "טורקיה",
    "FR": "צרפת", "ES": "ספרד", "PT": "פורטוגל", "DE": "גרמניה", "AT": "אוסטריה", "CH": "שווייץ",
    "NL": "הולנד", "BE": "בלגיה", "GB": "אנגליה", "IE": "אירלנד", "CZ": "צ'כיה", "HU": "הונגריה",
    "PL": "פולין", "RO": "רומניה", "HR": "קרואטיה", "SI": "סלובניה", "ME": "מונטנגרו", "AL": "אלבניה",
    "RS": "סרביה", "GE": "גאורגיה", "AM": "ארמניה", "US": "ארצות הברית", "CA": "קנדה", "MX": "מקסיקו",
    "TH": "תאילנד", "VN": "וייטנאם", "IN": "הודו", "JP": "יפן", "CN": "סין", "AE": "איחוד האמירויות",
    "EG": "מצרים", "JO": "ירדן", "MA": "מרוקו", "IS": "איסלנד", "NO": "נורווגיה", "SE": "שוודיה",
    "DK": "דנמרק", "FI": "פינלנד", "SK": "סלובקיה", "MT": "מלטה", "LT": "ליטא", "LV": "לטביה",
    "EE": "אסטוניה", "UA": "אוקראינה", "MD": "מולדובה", "BA": "בוסניה", "MK": "צפון מקדוניה",
    "AU": "אוסטרליה", "NZ": "ניו זילנד", "BR": "ברזיל", "AR": "ארגנטינה", "PE": "פרו", "CL": "צ'ילה",
    "ZA": "דרום אפריקה", "TZ": "טנזניה", "KE": "קניה", "LK": "סרי לנקה", "NP": "נפאל", "SC": "סיישל",
}


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def guess_home(items: list[Media]) -> tuple[float, float] | None:
    """הבית = האזור (~10 ק"מ) עם הכי הרבה תמונות מתויגות-מיקום."""
    cells = Counter((round(m.lat, 1), round(m.lon, 1)) for m in items if m.has_gps)
    return cells.most_common(1)[0][0] if cells else None


# ---------------------------------------------------------------- geocoding
class Geocoder:
    """שם מקום מקואורדינטות. ברירת מחדל: reverse_geocode (אופליין). אופציונלי: Nominatim אונליין."""

    def __init__(self, cache_file: Path | None = None, online: bool = False):
        self.cache_file = cache_file
        self.cache: dict[str, list] = {}
        if cache_file and cache_file.exists():
            self.cache = json.loads(cache_file.read_text(encoding="utf-8"))
        self.online = online
        self._rg = None
        try:
            import reverse_geocode

            self._rg = reverse_geocode
        except ImportError:
            pass
        self._last = 0.0

    def lookup_many(self, coords: list[tuple[float, float]]) -> list[tuple[str, str]]:
        """מחזיר (קוד מדינה, עיר) לכל נקודה."""
        keys = [f"{round(a, 2)},{round(b, 2)}" for a, b in coords]
        missing = sorted({k for k in keys if k not in self.cache})
        if missing and self._rg:
            pts = [tuple(map(float, k.split(","))) for k in missing]
            for k, r in zip(missing, self._rg.search(pts)):
                self.cache[k] = [r.get("country_code", ""), r.get("city", "")]
        elif missing and self.online:
            import requests

            for k in missing:
                wait = 1.1 - (time.time() - self._last)  # מדיניות Nominatim: בקשה אחת לשנייה
                if wait > 0:
                    time.sleep(wait)
                self._last = time.time()
                lat, lon = k.split(",")
                try:
                    r = requests.get(
                        "https://nominatim.openstreetmap.org/reverse",
                        params={"lat": lat, "lon": lon, "format": "json", "zoom": 10, "accept-language": "he"},
                        headers={"User-Agent": "gphotos-organizer/1.0"},
                        timeout=20,
                    ).json()
                    a = r.get("address", {})
                    city = a.get("city") or a.get("town") or a.get("village") or a.get("county") or a.get("state", "")
                    self.cache[k] = [a.get("country_code", "").upper(), city]
                except Exception:
                    self.cache[k] = ["", ""]
        if self.cache_file and missing:
            self.cache_file.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        return [tuple(self.cache.get(k, ["", ""])) for k in keys]


# ---------------------------------------------------------------- trips
@dataclass
class Trip:
    items: list[Media] = field(default_factory=list)
    name: str = ""

    @property
    def start(self):
        return min(m.taken for m in self.items)

    @property
    def end(self):
        return max(m.taken for m in self.items)


def _date_range(a, b) -> str:
    if a.date() == b.date():
        return a.strftime("%d.%m.%Y")
    if (a.year, a.month) == (b.year, b.month):
        return f"{a:%d}-{b:%d.%m.%Y}"
    if a.year == b.year:
        return f"{a:%d.%m}-{b:%d.%m.%Y}"
    return f"{a:%d.%m.%Y}-{b:%d.%m.%Y}"


def find_trips(
    items: list[Media],
    home: tuple[float, float] | None = None,
    home_radius_km: float = 60,
    max_gap_hours: float = 48,
    min_photos: int = 5,
    geocoder: Geocoder | None = None,
) -> list[Trip]:
    home = home or guess_home(items)
    if home is None:
        return []
    dated = sorted((m for m in items if m.taken), key=lambda m: m.taken)
    geo = [m for m in dated if m.has_gps]

    trips: list[Trip] = []
    cur: Trip | None = None
    for m in geo:
        away = haversine_km(home[0], home[1], m.lat, m.lon) > home_radius_km
        if away:
            if cur and (m.taken - cur.items[-1].taken) <= timedelta(hours=max_gap_hours):
                cur.items.append(m)
            else:
                cur = Trip([m])
                trips.append(cur)
        else:
            cur = None  # חזרה הביתה סוגרת את הטיול
    trips = [t for t in trips if len(t.items) >= min_photos]

    # תמונות בלי מיקום (וואטסאפ, צילומי מסך, מצלמה ישנה) שצולמו בזמן הטיול — מצטרפות אליו
    for t in trips:
        s, e = t.start - timedelta(hours=2), t.end + timedelta(hours=2)
        members = {id(m) for m in t.items}
        t.items.extend(m for m in dated if not m.has_gps and s <= m.taken <= e and id(m) not in members)
        t.items.sort(key=lambda m: m.taken)

    geocoder = geocoder or Geocoder()
    for t in trips:
        t.name = _trip_name(t, geocoder)
    _unique_names(trips)
    return trips


def _trip_name(t: Trip, geocoder: Geocoder) -> str:
    pts = [(m.lat, m.lon) for m in t.items if m.has_gps]
    places = geocoder.lookup_many(pts)
    countries = Counter(cc for cc, _ in places if cc)
    cities = Counter(city for _, city in places if city)
    dates = _date_range(t.start, t.end)
    if not countries:
        return f"טיול {dates}"
    top_cc = [cc for cc, _ in countries.most_common(2)]
    country = " ו".join(COUNTRY_HE.get(cc, cc) for cc in top_cc)
    top_cities = [c for c, _ in cities.most_common(3)]
    where = f"{country} - {', '.join(top_cities)}" if top_cities else country
    return f"{where} · {dates}"


def _unique_names(trips: list[Trip]) -> None:
    seen = Counter()
    for t in trips:
        seen[t.name] += 1
        if seen[t.name] > 1:
            t.name = f"{t.name} ({seen[t.name]})"
