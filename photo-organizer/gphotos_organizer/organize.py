"""בניית תיקיית הפלט: אלבומי טיולים, אלבומי אנשים, טיפול בכפילויות, דוח HTML ומניפסט להעלאה."""
from __future__ import annotations

import html
import json
import os
import re
import shutil
from pathlib import Path

from .dedupe import DupGroup
from .scan import Media
from .trips import Trip

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(s: str) -> str:
    return _BAD.sub("_", s).strip(" .") or "ללא שם"


def _place(src: Path, dst: Path, mode: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return
    if mode == "link":
        try:
            os.link(src, dst)  # קישור קשיח — אפס מקום נוסף בדיסק
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def handle_duplicates(groups: list[DupGroup], out: Path, action: str, src: Path) -> int:
    """action: 'report' (רק דוח), 'move' (העברה ל-_duplicates להסגר), 'delete' (מחיקה)."""
    n = 0
    qdir = out / "_duplicates"
    for g in groups:
        for m in g.remove:
            if not m.path.exists():
                continue
            if action == "move":
                try:
                    rel = m.path.relative_to(src)
                except ValueError:
                    rel = Path(m.path.name)
                rel = safe_name("__".join(rel.parts))
                qdir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(m.path), qdir / rel)
            elif action == "delete":
                m.path.unlink()
            n += 1
    return n


def write_album(name: str, items: list[Media], root: Path, mode: str) -> Path:
    """הקבצים ממוספרים לפי הסדר שהתקבל — 00001 הוא הראשון שיוצג."""
    d = root / safe_name(name)
    width = max(5, len(str(len(items))))
    for i, m in enumerate(items, 1):
        _place(m.path, d / f"{i:0{width}d}_{m.taken:%Y-%m-%d_%H%M%S}_{m.path.name}", mode)
    return d


def build(
    out: Path,
    survivors: list[Media],
    trips: list[Trip],
    people: dict[str, list[Media]],
    dups: list[DupGroup],
    mode: str = "link",
) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"albums": [], "people": []}
    for t in sorted(trips, key=lambda t: t.start, reverse=True):
        items = sorted(t.items, key=lambda m: m.taken)  # בתוך טיול: לפי סדר הטיול
        write_album(t.name, items, out / "טיולים", mode)
        manifest["albums"].append({"title": t.name, "files": [str(m.path) for m in items]})
    for name, items in sorted(people.items(), key=lambda kv: -len(kv[1])):
        write_album(name, items, out / "אנשים", mode)  # כבר ממוין: החדש ביותר ראשון
        manifest["people"].append({"title": name, "files": [str(m.path) for m in items]})
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(out / "report.html", survivors, trips, people, dups)
    return manifest


# ---------------------------------------------------------------- report
def _link(m: Media) -> str:
    label = html.escape(m.path.name)
    if m.url:
        return f'<a href="{html.escape(m.url)}" target="_blank">{label}</a>'
    return label


def write_report(path: Path, survivors, trips, people, dups) -> None:
    removed = sum(len(g.remove) for g in dups)
    saved = sum(m.size for g in dups for m in g.remove)
    rows = []
    for g in dups:
        why = "זהה לחלוטין" if g.reason == "identical" else "כמעט זהה (גודל/דחיסה שונים)"
        rem = "<br>".join(
            f'<label><input type="checkbox" class="done"> {_link(m)}</label> <small>{m.width}×{m.height}, {m.size // 1024}KB</small>'
            for m in g.remove
        )
        rows.append(
            f"<tr><td>{g.keep.taken:%d.%m.%Y}</td><td>{_link(g.keep)}<br><small>{g.keep.width}×{g.keep.height}, "
            f"{g.keep.size // 1024}KB</small></td><td>{rem}</td><td>{why}</td></tr>"
        )
    trip_rows = "".join(
        f"<tr><td>{html.escape(t.name)}</td><td>{len(t.items)}</td></tr>"
        for t in sorted(trips, key=lambda t: t.start, reverse=True)
    )
    people_rows = "".join(
        f"<tr><td>{html.escape(n)}</td><td>{len(ms)}</td><td>{ms[0].taken:%d.%m.%Y}</td><td>{ms[-1].taken:%d.%m.%Y}</td></tr>"
        for n, ms in sorted(people.items(), key=lambda kv: -len(kv[1]))
    )
    doc = f"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>דוח ארגון תמונות</title>
<style>
:root{{--bg:#fff;--fg:#1d1d1f;--mut:#6e6e73;--line:#e5e5ea;--acc:#1a73e8}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151517;--fg:#f2f2f7;--mut:#a1a1a6;--line:#2c2c2e;--acc:#8ab4f8}}}}
body{{font-family:system-ui,"Segoe UI",Arial,sans-serif;background:var(--bg);color:var(--fg);max-width:1100px;margin:auto;padding:16px;line-height:1.5}}
h1,h2{{font-weight:600}} .stats{{display:flex;gap:12px;flex-wrap:wrap}}
.stat{{border:1px solid var(--line);border-radius:10px;padding:10px 16px}} .stat b{{display:block;font-size:1.6em}}
table{{border-collapse:collapse;width:100%;margin:8px 0 24px}} td,th{{border-bottom:1px solid var(--line);padding:6px;text-align:right;vertical-align:top}}
small{{color:var(--mut)}} a{{color:var(--acc)}} .wrap{{overflow-x:auto}}
.note{{border-inline-start:3px solid var(--acc);padding:4px 12px;color:var(--mut)}}
</style></head><body>
<h1>דוח ארגון תמונות</h1>
<div class="stats">
<div class="stat"><b>{len(survivors)}</b>תמונות וסרטונים ייחודיים</div>
<div class="stat"><b>{removed}</b>כפילויות</div>
<div class="stat"><b>{saved / 1e6:.1f} MB</b>מקום שמתפנה</div>
<div class="stat"><b>{len(trips)}</b>טיולים</div>
<div class="stat"><b>{len(people)}</b>אנשים</div></div>
<h2>כפילויות</h2>
<p class="note">Google לא מאפשרת לאפליקציות חיצוניות למחוק מ-Google Photos. לחצו על כל קישור בעמודה "למחיקה",
מחקו ב-Google Photos (סמל הפח) וסמנו ✓. העותק בעמודה "נשמר" הוא האיכותי ביותר.</p>
<div class="wrap"><table><tr><th>תאריך</th><th>נשמר</th><th>למחיקה</th><th>סוג</th></tr>{"".join(rows)}</table></div>
<h2>טיולים</h2><div class="wrap"><table><tr><th>אלבום</th><th>פריטים</th></tr>{trip_rows}</table></div>
<h2>אנשים</h2><div class="wrap"><table><tr><th>שם</th><th>תמונות</th><th>החדשה ביותר</th><th>הישנה ביותר</th></tr>{people_rows}</table></div>
<script>
document.querySelectorAll('.done').forEach((c,i)=>{{const k='dup'+i;try{{c.checked=localStorage.getItem(k)==='1'}}catch(e){{}}
c.onchange=()=>{{try{{localStorage.setItem(k,c.checked?'1':'0')}}catch(e){{}}}}}});
</script></body></html>"""
    path.write_text(doc, encoding="utf-8")
