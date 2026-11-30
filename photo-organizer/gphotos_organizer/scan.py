"""סריקת ייצוא Google Takeout: קבצי מדיה + קובצי ה-JSON הנלווים (תאריך, מיקום, אנשים, קישור)."""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

try:  # תמיכה בתמונות HEIC של אייפון, אם הותקנה הספרייה
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".3gp", ".mkv", ".webm", ".mts", ".mpg"}


@dataclass
class Media:
    path: Path
    kind: str  # "image" | "video"
    size: int
    sha256: str = ""
    dhash: int | None = None
    width: int = 0
    height: int = 0
    taken: datetime | None = None
    lat: float | None = None
    lon: float | None = None
    people: list[str] = field(default_factory=list)
    url: str = ""  # קישור לתמונה ב-Google Photos (מתוך ה-JSON של Takeout)
    has_sidecar: bool = False

    @property
    def pixels(self) -> int:
        return self.width * self.height

    @property
    def has_gps(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def taken_ts(self) -> float:
        return self.taken.timestamp() if self.taken else 0.0


# ---------------------------------------------------------------- sidecars
_DUP_RE = re.compile(r"^(?P<stem>.*?)(?P<n>\(\d+\))$")


def _sidecar_candidates(media: Path, jsons: dict[str, Path]) -> Path | None:
    """מוצא את קובץ ה-JSON של Takeout שמתאים לקובץ מדיה (כולל כל צורות השמות המוזרות)."""
    name = media.name
    stem, ext = media.stem, media.suffix
    names = [name]
    m = _DUP_RE.match(stem)  # IMG_1(1).jpg  ->  IMG_1.jpg(1).json
    dup = ""
    if m:
        dup = m.group("n")
        names.append(m.group("stem") + ext)
    for suffix in ("-edited", "-עריכה", "-bearbeitet", "-modifié", "-editado"):
        if stem.endswith(suffix):
            names.append(stem[: -len(suffix)] + ext)
    for base in names:
        for jname, jpath in jsons.items():
            if dup and base != name:
                if jname.startswith(base) and jname.endswith(dup + ".json"):
                    return jpath
            elif jname.startswith(base + ".") and not re.search(r"\(\d+\)\.json$", jname):
                return jpath
    # Takeout חותך שמות ארוכים ל-51 תווים
    if len(name) > 40:
        for jname, jpath in jsons.items():
            if jname.startswith(name[:40]):
                return jpath
    return None


def _apply_sidecar(m: Media, data: dict) -> None:
    m.has_sidecar = True
    ts = (data.get("photoTakenTime") or {}).get("timestamp")
    if ts:
        m.taken = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    for key in ("geoData", "geoDataExif"):
        g = data.get(key) or {}
        lat, lon = g.get("latitude"), g.get("longitude")
        if lat and lon:  # Takeout כותב 0.0 כשאין מיקום
            m.lat, m.lon = float(lat), float(lon)
            break
    m.people = sorted({p["name"].strip() for p in data.get("people", []) if p.get("name", "").strip()})
    m.url = data.get("url", "")


# ---------------------------------------------------------------- EXIF
def _exif_info(img: Image.Image, m: Media) -> None:
    try:
        exif = img.getexif()
    except Exception:
        return
    if m.taken is None:
        raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal / DateTime
        if raw:
            try:
                m.taken = datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S").replace(tzinfo=timezone.utc)
            except ValueError:
                pass
    if not m.has_gps:
        gps = exif.get_ifd(0x8825)
        try:
            def deg(v):
                d, mi, s = (float(x) for x in v)
                return d + mi / 60 + s / 3600

            lat, lon = deg(gps[2]), deg(gps[4])
            if gps.get(1) == "S":
                lat = -lat
            if gps.get(3) == "W":
                lon = -lon
            if lat or lon:
                m.lat, m.lon = lat, lon
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            pass


def dhash(img: Image.Image, size: int = 8) -> int:
    """Difference hash של 64 ביט — עמיד לשינוי גודל, דחיסה ושינוי מטא-דאטה."""
    g = ImageOps.exif_transpose(img).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(g.get_flattened_data() if hasattr(g, "get_flattened_data") else g.getdata())
    bits = 0
    for row in range(size):
        for col in range(size):
            i = row * (size + 1) + col
            bits = (bits << 1) | (px[i] > px[i + 1])
    return bits


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(root: Path, progress=None, skip_dirs: tuple[str, ...] = ()) -> list[Media]:
    root = Path(root)
    items: list[Media] = []
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not any(Path(dirpath, d).resolve() == Path(s).resolve() for s in skip_dirs)]
        jsons = {f: Path(dirpath, f) for f in filenames if f.lower().endswith(".json")}
        for f in filenames:
            ext = Path(f).suffix.lower()
            if ext in IMAGE_EXT or ext in VIDEO_EXT:
                files.append((Path(dirpath, f), ext, jsons))
    for i, (p, ext, jsons) in enumerate(sorted(files, key=lambda t: str(t[0]))):
        if progress:
            progress(i + 1, len(files), p)
        m = Media(path=p, kind="image" if ext in IMAGE_EXT else "video", size=p.stat().st_size)
        m.sha256 = _sha256(p)
        side = _sidecar_candidates(p, jsons)
        if side:
            try:
                _apply_sidecar(m, json.loads(side.read_text(encoding="utf-8")))
            except (OSError, ValueError, KeyError):
                pass
        if m.kind == "image":
            try:
                with Image.open(p) as img:
                    img = ImageOps.exif_transpose(img)
                    m.width, m.height = img.size
                    _exif_info(img, m)
                    m.dhash = dhash(img)
            except Exception:
                pass  # קובץ פגום/לא נתמך — עדיין נבדק כפילות מדויקת
        if m.taken is None:
            m.taken = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        items.append(m)
    return items
