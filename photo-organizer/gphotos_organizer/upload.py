"""העלאת האלבומים המאורגנים ל-Google Photos דרך Photos Library API.

ה-API מאפשר ליצור אלבומים ולהעלות אליהם קבצים, אבל לא להוסיף לאלבום תמונות שכבר בספרייה
ולא למחוק. לכן ההעלאה יוצרת פריטים חדשים — ראו README לפני שמשתמשים בזה.
"""
from __future__ import annotations

import json
import mimetypes
from pathlib import Path

API = "https://photoslibrary.googleapis.com/v1"
SCOPES = ["https://www.googleapis.com/auth/photoslibrary.appendonly"]


def _session(client_secrets: Path, token_file: Path):
    try:
        from google.auth.transport.requests import AuthorizedSession, Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as e:
        raise SystemExit("להעלאה צריך להתקין: pip install google-auth google-auth-oauthlib requests") from e
    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = InstalledAppFlow.from_client_secrets_file(str(client_secrets), SCOPES).run_local_server(port=0)
        token_file.write_text(creds.to_json())
    return AuthorizedSession(creds)


def upload_manifest(manifest_path: Path, client_secrets: Path, which: str = "all", dry_run: bool = False) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    albums = []
    if which in ("all", "trips"):
        albums += manifest["albums"]
    if which in ("all", "people"):
        albums += manifest["people"]
    if dry_run:
        for a in albums:
            print(f"[dry-run] אלבום '{a['title']}': {len(a['files'])} פריטים")
        return
    s = _session(client_secrets, manifest_path.with_name("token.json"))
    state_file = manifest_path.with_name("upload_state.json")
    state = json.loads(state_file.read_text()) if state_file.exists() else {}  # המשך אחרי הפסקה
    for a in albums:
        st = state.setdefault(a["title"], {"album_id": None, "done": []})
        if not st["album_id"]:
            r = s.post(f"{API}/albums", json={"album": {"title": a["title"][:500]}})
            r.raise_for_status()
            st["album_id"] = r.json()["id"]
        todo = [f for f in a["files"] if f not in st["done"]]
        print(f"אלבום '{a['title']}': {len(todo)} להעלאה")
        # ההעלאה בסדר הקבצים במניפסט: באלבומי אנשים — החדש ביותר ראשון
        for i in range(0, len(todo), 50):
            batch, items = todo[i:i + 50], []
            for f in batch:
                p = Path(f)
                r = s.post(
                    f"{API}/uploads",
                    data=p.read_bytes(),
                    headers={
                        "Content-type": "application/octet-stream",
                        "X-Goog-Upload-Content-Type": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                        "X-Goog-Upload-Protocol": "raw",
                    },
                )
                r.raise_for_status()
                items.append({"simpleMediaItem": {"uploadToken": r.text, "fileName": p.name}})
            r = s.post(f"{API}/mediaItems:batchCreate", json={"albumId": st["album_id"], "newMediaItems": items})
            r.raise_for_status()
            st["done"] += batch
            state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1))
