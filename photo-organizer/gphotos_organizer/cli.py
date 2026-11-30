"""ממשק שורת פקודה.

  python -m gphotos_organizer organize <תיקיית Takeout> <תיקיית פלט> [אפשרויות]
  python -m gphotos_organizer upload <פלט>/manifest.json --client-secrets client_secret.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import dedupe, organize, people, scan, trips


def _progress(label):
    def f(i, n, path):
        if i == n or i % 50 == 0:
            print(f"\r{label}: {i}/{n}", end="" if i < n else "\n", file=sys.stderr, flush=True)

    return f


def cmd_organize(a) -> None:
    src, out = Path(a.takeout), Path(a.output)
    print("סורק קבצים...")
    items = scan.scan(src, _progress("סריקה"), skip_dirs=(str(out),))
    print(f"נמצאו {len(items)} תמונות וסרטונים")

    dups = dedupe.find_duplicates(items, threshold=a.similar)
    removed_ids = {id(m) for g in dups for m in g.remove}
    survivors = [m for m in items if id(m) not in removed_ids]
    print(f"כפילויות: {len(removed_ids)} קבצים ב-{len(dups)} קבוצות; נשארים {len(survivors)}")

    home = tuple(map(float, a.home.split(","))) if a.home else None
    out.mkdir(parents=True, exist_ok=True)
    geo = trips.Geocoder(out / "geocache.json", online=a.online_geocode)
    trip_list = trips.find_trips(survivors, home=home, home_radius_km=a.home_radius,
                                 max_gap_hours=a.gap_hours, min_photos=a.min_trip, geocoder=geo)
    print(f"טיולים: {len(trip_list)}")
    for t in sorted(trip_list, key=lambda t: t.start, reverse=True):
        print(f"  • {t.name}  ({len(t.items)})")

    groups = people.group_by_named_people(survivors)
    if a.faces:
        groups = people.merge_groups(groups, people.cluster_faces(
            survivors, names_file=out / "face_names.json", progress=_progress("זיהוי פנים")))
    print(f"אנשים: {len(groups)}")

    organize.build(out, survivors, trip_list, groups, dups, mode="copy" if a.copy else "link")
    n = organize.handle_duplicates(dups, out, a.duplicates, src)
    verb = {"report": "דווחו", "move": "הועברו ל-_duplicates", "delete": "נמחקו"}[a.duplicates]
    print(f"{n} כפילויות {verb}. הדוח: {out / 'report.html'}")


def cmd_upload(a) -> None:
    from .upload import upload_manifest

    upload_manifest(Path(a.manifest), Path(a.client_secrets), a.only, a.dry_run)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="gphotos_organizer", description="ניקוי כפילויות וארגון תמונות מ-Google Photos")
    sub = p.add_subparsers(dest="cmd", required=True)

    o = sub.add_parser("organize", help="סריקה, ניקוי כפילויות, אלבומי טיולים ואנשים")
    o.add_argument("takeout", help="תיקיית ה-Takeout המחולצת (Google Photos)")
    o.add_argument("output", help="תיקיית פלט")
    o.add_argument("--duplicates", choices=["report", "move", "delete"], default="move",
                   help="מה לעשות בכפילויות בתיקיית ה-Takeout: report/move (ברירת מחדל, להסגר)/delete")
    o.add_argument("--similar", type=int, default=3,
                   help="רגישות לכמעט-כפילויות (מרחק dHash, 0=רק זהות מלאה, ברירת מחדל 3)")
    o.add_argument("--home", help='קואורדינטות הבית "lat,lon" (ברירת מחדל: זיהוי אוטומטי)')
    o.add_argument("--home-radius", type=float, default=60, help='רדיוס "בית" בק"מ (60)')
    o.add_argument("--gap-hours", type=float, default=48, help="פער מקסימלי בשעות בין תמונות באותו טיול (48)")
    o.add_argument("--min-trip", type=int, default=5, help="מינימום תמונות לטיול (5)")
    o.add_argument("--online-geocode", action="store_true", help="שמות מקומות דרך OpenStreetMap אם אין reverse_geocode")
    o.add_argument("--faces", action="store_true", help="גם זיהוי פנים מקומי לאנשים שלא תויגו ב-Google Photos")
    o.add_argument("--copy", action="store_true", help="העתקה במקום קישורים קשיחים")
    o.set_defaults(func=cmd_organize)

    u = sub.add_parser("upload", help="העלאת האלבומים ל-Google Photos")
    u.add_argument("manifest")
    u.add_argument("--client-secrets", required=True, help="קובץ OAuth (Desktop app) מ-Google Cloud Console")
    u.add_argument("--only", choices=["all", "trips", "people"], default="all")
    u.add_argument("--dry-run", action="store_true")
    u.set_defaults(func=cmd_upload)

    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
