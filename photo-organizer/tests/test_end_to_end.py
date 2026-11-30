import json
import random
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from gphotos_organizer import cli
from gphotos_organizer.dedupe import find_duplicates
from gphotos_organizer.scan import scan

TLV = (32.08, 34.78)
SOFIA = (42.70, 23.32)
PLOVDIV = (42.15, 24.75)


def _img(path: Path, seed: int, size=(400, 300), quality=95):
    rnd = random.Random(seed)
    img = Image.new("RGB", (8, 6))
    img.putdata([tuple(rnd.randrange(256) for _ in range(3)) for _ in range(48)])
    img.resize(size, Image.BILINEAR).save(path, quality=quality)


def _sidecar(path: Path, when: datetime, loc=None, people=(), json_name=None):
    data = {
        "title": path.name,
        "photoTakenTime": {"timestamp": str(int(when.timestamp()))},
        "geoData": {"latitude": loc[0] if loc else 0.0, "longitude": loc[1] if loc else 0.0},
        "people": [{"name": p} for p in people],
        "url": f"https://photos.google.com/photo/{path.stem}",
    }
    (path.parent / (json_name or path.name + ".supplemental-metadata.json")).write_text(json.dumps(data))


def make_takeout(root: Path):
    d = root / "Takeout" / "Google Photos" / "Photos from 2025"
    d.mkdir(parents=True)
    dt = lambda day, h=12: datetime(2025, 8, day, h, tzinfo=timezone.utc)
    # בבית בתל אביב
    for i in range(6):
        p = d / f"home_{i}.jpg"
        _img(p, 100 + i)
        _sidecar(p, dt(1 + i), TLV, people=["רינה"] if i % 2 == 0 else ["מוטי"])
    # טיול בבולגריה 10-14.8
    for i in range(8):
        p = d / f"bg_{i}.jpg"
        _img(p, 200 + i)
        _sidecar(p, dt(10 + i // 2, 9 + i), SOFIA if i < 4 else PLOVDIV, people=["רינה", "מוטי"] if i == 3 else ["רינה"])
    # צילום מסך בלי מיקום באמצע הטיול
    p = d / "screenshot.png"
    _img(p, 300)
    _sidecar(p, dt(11, 20))
    # חזרה הביתה
    p = d / "back_home.jpg"
    _img(p, 400)
    _sidecar(p, dt(20), TLV)

    # כפילות זהה — Takeout נותן לה שם עם (1)
    (d / "bg_0(1).jpg").write_bytes((d / "bg_0.jpg").read_bytes())
    _sidecar(d / "bg_0(1).jpg", dt(10, 9), SOFIA, json_name="bg_0.jpg.supplemental-metadata(1).json")
    # כפילות כמעט זהה — גרסה מוקטנת ודחוסה (וואטסאפ) בלי מטא-דאטה, באלבום אחר
    other = root / "Takeout" / "Google Photos" / "WhatsApp"
    other.mkdir()
    _img(other / "IMG-WA0001.jpg", 202, size=(200, 150), quality=60)
    return root / "Takeout"


def test_dedupe_finds_identical_and_similar(tmp_path):
    items = scan(make_takeout(tmp_path))
    groups = find_duplicates(items)
    removed = sorted(m.path.name for g in groups for m in g.remove)
    assert removed == ["IMG-WA0001.jpg", "bg_0(1).jpg"] or removed == ["IMG-WA0001.jpg", "bg_0.jpg"]
    wa = next(g for g in groups if any(m.path.name == "IMG-WA0001.jpg" for m in g.remove))
    assert wa.keep.path.name == "bg_2.jpg" and wa.reason == "similar"


def test_full_pipeline(tmp_path):
    src = make_takeout(tmp_path)
    out = tmp_path / "out"
    cli.main(["organize", str(src), str(out), "--min-trip", "4"])

    trips = list((out / "טיולים").iterdir())
    assert len(trips) == 1
    name = trips[0].name
    assert "בולגריה" in name and "10-13.08.2025" in name
    files = sorted(f.name for f in trips[0].iterdir())
    assert len(files) == 9  # 8 תמונות + צילום המסך שצולם בזמן הטיול
    assert any("screenshot" in f for f in files)

    rina = sorted(f.name for f in (out / "אנשים" / "רינה").iterdir())
    # החדש ביותר ראשון
    assert rina[0].startswith("00001_2025-08-13")
    assert rina[-1].split("_")[1] == "2025-08-01"
    dates = [f.split("_")[1] for f in rina]
    assert dates == sorted(dates, reverse=True)
    assert len(rina) == len({f.split("_", 3)[-1] for f in rina})  # אין כפילות אצל אותו אדם
    moti = list((out / "אנשים" / "מוטי").iterdir())
    assert len(moti) == 4

    # כפילויות הועברו להסגר ולא נשארו במקור
    assert len(list((out / "_duplicates").iterdir())) == 2
    assert not (src / "Google Photos" / "WhatsApp" / "IMG-WA0001.jpg").exists()
    report = (out / "report.html").read_text(encoding="utf-8")
    assert "https://photos.google.com/photo/bg_0" in report


def test_people_no_duplicate_within_person(tmp_path):
    src = make_takeout(tmp_path)
    out = tmp_path / "out"
    cli.main(["organize", str(src), str(out), "--duplicates", "report"])
    names = [f.name.split("_", 3)[-1] for f in (out / "אנשים" / "רינה").iterdir()]
    assert "bg_0.jpg" in names or "bg_0(1).jpg" in names
    assert not ("bg_0.jpg" in names and "bg_0(1).jpg" in names)
    assert len(names) == len(set(names))
