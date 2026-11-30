"""איתור כפילויות: זהות מלאה (SHA-256) + כמעט-זהות (dHash) — ובחירת העותק הטוב ביותר לשמירה."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .scan import Media


@dataclass
class DupGroup:
    keep: Media
    remove: list[Media]
    reason: str  # "identical" | "similar"


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def _aspect_close(a: Media, b: Media, tol=0.03) -> bool:
    if not (a.width and a.height and b.width and b.height):
        return False
    return abs(a.width / a.height - b.width / b.height) <= tol


def _quality(m: Media):
    """העותק הנשמר: הרזולוציה הגבוהה ביותר, אחר כך עם מיקום/אנשים, אחר כך הקובץ הגדול ביותר."""
    return (m.pixels, m.has_gps, bool(m.people), m.has_sidecar, m.size, -len(str(m.path)))


def find_duplicates(items: list[Media], threshold: int = 3) -> list[DupGroup]:
    n = len(items)
    uf = _UF(n)
    similar_edge = set()

    by_sha = defaultdict(list)
    for i, m in enumerate(items):
        by_sha[m.sha256].append(i)
    for idx in by_sha.values():
        for j in idx[1:]:
            uf.union(idx[0], j)

    if threshold > 0:
        # Multi-index hashing: לפי עקרון שובך היונים, שני hash-ים במרחק ≤ t
        # חולקים לפחות מקטע זהה אחד מתוך t+1 — כך נמנעים מהשוואת כל זוג (O(n²)).
        k = threshold + 1
        bounds = [round(64 * c / k) for c in range(k + 1)]
        buckets = defaultdict(list)
        imgs = [i for i, m in enumerate(items) if m.dhash is not None]
        for i in imgs:
            h = items[i].dhash
            for c in range(k):
                lo, hi = bounds[c], bounds[c + 1]
                buckets[(c, (h >> lo) & ((1 << (hi - lo)) - 1))].append(i)
        seen = set()
        for idx in buckets.values():
            if len(idx) > 500:  # תמונות כמעט אחידות (שחור מלא וכד') — לא מסתמכים על hash
                continue
            for a_pos, a in enumerate(idx):
                for b in idx[a_pos + 1:]:
                    pair = (a, b) if a < b else (b, a)
                    if pair in seen:
                        continue
                    seen.add(pair)
                    A, B = items[a], items[b]
                    if bin(A.dhash ^ B.dhash).count("1") <= threshold and _aspect_close(A, B):
                        if uf.find(a) != uf.find(b):
                            similar_edge.add(pair)
                        uf.union(a, b)

    groups = defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)

    result = []
    for idx in groups.values():
        if len(idx) < 2:
            continue
        members = [items[i] for i in idx]
        keep = max(members, key=_quality)
        remove = [m for m in members if m is not keep]
        _merge_metadata(keep, remove)
        reason = "identical" if len({m.sha256 for m in members}) == 1 else "similar"
        result.append(DupGroup(keep, remove, reason))
    result.sort(key=lambda g: g.keep.taken_ts, reverse=True)
    return result


def _merge_metadata(keep: Media, others: list[Media]) -> None:
    """לא מאבדים מידע: אנשים, מיקום ותאריך מקורי עוברים מהכפילויות לעותק הנשמר."""
    names = set(keep.people)
    for o in others:
        names.update(o.people)
        if not keep.has_gps and o.has_gps:
            keep.lat, keep.lon = o.lat, o.lon
        if o.has_sidecar and o.taken and (not keep.has_sidecar or (keep.taken and o.taken < keep.taken)):
            keep.taken = o.taken
        if not keep.url and o.url:
            keep.url = o.url
    keep.people = sorted(names)
