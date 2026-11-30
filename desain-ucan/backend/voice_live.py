"""Server-side Voice Library snapshots for the owner's Vercel dashboard."""
import json
import os
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

VOICE_ID = "9xbpr4eAs6X2XRr5hfZ3"
PREFIX = "ucan:voice:" + VOICE_ID + ":"
INTERVAL = 300


def library_snapshot(key):
    for term in (VOICE_ID, "Ucan"):
        query = urlencode({"search": term, "page_size": 100})
        req = Request("https://api.elevenlabs.io/v1/shared-voices?" + query,
                      headers={"xi-api-key": key, "Accept": "application/json"})
        with urlopen(req, timeout=5) as response:
            voices = json.load(response)["voices"]
        for voice in voices:
            if voice["voice_id"] == VOICE_ID:
                return {field: voice.get(field) for field in
                        ("name", "cloned_by_count", "usage_character_count_1y", "language")}
    return None


def voice_report(redis):
    cached, notice, owner = redis([["GET", PREFIX + field] for field in
                                   ("latest", "notice", "reports")], pipeline=True)
    latest = json.loads(cached) if cached else None
    result = {"latest": latest, "notice": notice, "reports": json.loads(owner) if owner else []}
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        result["notice"] = "Menunggu API key ElevenLabs di Vercel."
        return result
    if latest and time.time() - latest["checked"] < INTERVAL or notice:
        return result
    if not redis(["SET", PREFIX + "poll", "1", "EX", 30, "NX"]):
        result["notice"] = "Sedang mengambil pembaruan dari ElevenLabs."
        return result
    retry = 60
    try:
        snapshot = library_snapshot(key)
        if snapshot is None:
            notice = "Voice belum ditemukan di Voice Library."
        else:
            result["latest"] = dict(snapshot, checked=int(time.time()))
            redis(["SET", PREFIX + "latest", json.dumps(result["latest"])])
            return result
    except HTTPError as exc:
        if exc.code in (401, 403):
            notice = "Akses Voice Library ditolak. Periksa izin baca pada API key."
        elif exc.code == 429:
            notice = "ElevenLabs sedang membatasi permintaan."
            delay = exc.headers.get("Retry-After", "")
            retry = max(INTERVAL, int(delay)) if delay.isdigit() else INTERVAL
        else:
            notice = f"ElevenLabs mengembalikan HTTP {exc.code}."
    except (OSError, ValueError, KeyError, TypeError):
        notice = "Pembaruan dari ElevenLabs belum berhasil."
    redis(["SET", PREFIX + "notice", notice, "EX", retry])
    result["notice"] = notice
    return result
