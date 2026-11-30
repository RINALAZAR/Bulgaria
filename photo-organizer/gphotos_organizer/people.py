"""ארגון לפי אנשים.

מקור 1 (ברירת מחדל): השמות שנתת לפנים ב-Google Photos — מופיעים ב-JSON של Takeout.
מקור 2 (אופציונלי, --faces): זיהוי פנים מקומי עם face_recognition ואשכול לקבוצות "אדם 1", "אדם 2"...
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .scan import Media


def group_by_named_people(items: list[Media]) -> dict[str, list[Media]]:
    groups: dict[str, dict[int, Media]] = defaultdict(dict)
    for m in items:
        for name in m.people:
            groups[name][id(m)] = m  # מפתח לפי אובייקט — אין אותה תמונה פעמיים אצל אותו אדם
    return {n: newest_first(list(g.values())) for n, g in groups.items()}


def newest_first(items: list[Media]) -> list[Media]:
    """סדר כרונולוגי הפוך: החדש ביותר ראשון."""
    return sorted(items, key=lambda m: (m.taken_ts, str(m.path)), reverse=True)


def cluster_faces(
    items: list[Media],
    tolerance: float = 0.5,
    min_photos: int = 5,
    names_file: Path | None = None,
    progress=None,
) -> dict[str, list[Media]]:
    """אשכול פנים לא מתויגות. names_file: JSON שממפה 'אדם 3' -> 'סבתא רחל' (נוצר בהרצה הראשונה)."""
    try:
        import face_recognition
        import numpy as np
    except ImportError as e:
        raise SystemExit("לזיהוי פנים צריך להתקין: pip install face_recognition numpy") from e

    centroids: list[np.ndarray] = []
    counts: list[int] = []
    members: list[dict[int, Media]] = []
    images = [m for m in items if m.kind == "image"]
    for i, m in enumerate(images):
        if progress:
            progress(i + 1, len(images), m.path)
        try:
            img = face_recognition.load_image_file(str(m.path))
            # הקטנה לזירוז
            scale = max(img.shape[:2]) / 1600
            if scale > 1:
                img = img[:: int(round(scale)), :: int(round(scale))]
            encs = face_recognition.face_encodings(img)
        except Exception:
            continue
        for enc in encs:
            if centroids:
                d = np.linalg.norm(np.array(centroids) - enc, axis=1)
                j = int(d.argmin())
                if d[j] <= tolerance:
                    counts[j] += 1
                    centroids[j] = centroids[j] + (enc - centroids[j]) / counts[j]
                    members[j][id(m)] = m
                    continue
            centroids.append(enc.copy())
            counts.append(1)
            members.append({id(m): m})

    clusters = sorted((list(g.values()) for g in members if len(g) >= min_photos), key=len, reverse=True)
    names = {}
    if names_file and names_file.exists():
        names = json.loads(names_file.read_text(encoding="utf-8"))
    result = {}
    template = {}
    for k, c in enumerate(clusters, 1):
        key = f"אדם {k}"
        template[key] = names.get(key, key)
        result.setdefault(template[key], {}).update({id(m): m for m in c})
    if names_file and not names_file.exists():
        names_file.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    return {n: newest_first(list(g.values())) for n, g in result.items()}


def merge_groups(*groups: dict[str, list[Media]]) -> dict[str, list[Media]]:
    out: dict[str, dict[int, Media]] = defaultdict(dict)
    for g in groups:
        for name, ms in g.items():
            for m in ms:
                out[name][id(m)] = m
    return {n: newest_first(list(v.values())) for n, v in out.items()}
