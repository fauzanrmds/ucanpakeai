"""Production Vercel entry point. Public HTML and media are served by the CDN."""
from collections import Counter
import hashlib
import hmac
from http.cookies import CookieError, SimpleCookie
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
from urllib.error import URLError
from urllib.parse import parse_qs, unquote
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desain-ucan" / "backend"))
from owner import SESSION_SECONDS, digest
from production import make_app
from server import CHECKOUTS, PAGES, SITE, render_dashboard, report_dates
from voice_intel import MAX_CSV_BYTES, ImportProblem, collect, import_export, log_failed_import, report as voice_report, save_settings

PRODUCTION_HOSTS = ("ucanpakeai.com", "ucanpakeai.vercel.app")


class StoreUnavailable(Exception):
    pass


def redis(payload, *, pipeline=False):
    try:
        url = os.environ["KV_REST_API_URL"].rstrip("/") + ("/pipeline" if pipeline else "")
        request = Request(url, data=json.dumps(payload).encode(), headers={
            "Authorization": "Bearer " + os.environ["KV_REST_API_TOKEN"],
            "Content-Type": "application/json",
        })
        with urlopen(request, timeout=3) as response:
            result = json.load(response)
        replies = result if pipeline else [result]
        values = [reply["result"] for reply in replies]
        return values if pipeline else values[0]
    except (OSError, URLError, KeyError, TypeError, ValueError) as exc:
        raise StoreUnavailable() from exc


class CloudOwner:
    def login(self, password):
        # Take the slot before hashing so concurrent requests share the limit.
        limit = redis(["EVAL", "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n",
                       1, "ucan:login-attempts"])
        if limit > 6:
            return 429, None
        try:
            salt, expected = (bytes.fromhex(v) for v in os.environ["UCAN_ADMIN_VERIFIER"].strip().split("."))
        except (KeyError, ValueError) as exc:
            raise StoreUnavailable() from exc
        if not hmac.compare_digest(digest(password, salt), expected):
            return 401, None
        token = secrets.token_urlsafe(32)
        redis(["SET", "ucan:session", hashlib.sha256(token.encode()).hexdigest(), "EX", SESSION_SECONDS])
        redis(["DEL", "ucan:login-attempts"])
        return 303, token

    def authorized(self, header, logout=False):
        cookies = SimpleCookie()
        try:
            cookies.load(header)
        except CookieError:
            return False
        cookie = cookies.get("ucan_owner")
        if not cookie or not re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie.value):
            return False
        fingerprint = hashlib.sha256(cookie.value.encode()).hexdigest()
        if logout:
            return bool(redis(["EVAL", "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end; return 0",
                               1, "ucan:session", fingerprint]))
        return hmac.compare_digest(redis(["GET", "ucan:session"]) or "", fingerprint)


def count(kind, page):
    key = "ucan:day:" + report_dates(1)[0]
    redis(["HINCRBY", key, kind + ":" + page, 1])


def checkout(path, track):
    page, destination = CHECKOUTS[path]
    if track:
        try:
            count("click", page)
        except StoreUnavailable:
            logging.warning("Checkout counter unavailable")
    return destination


def report(days):
    dates = report_dates(days)
    results = redis([["HGETALL", "ucan:day:" + day] for day in dates], pipeline=True)
    clicks = Counter()
    views = []
    for day, entries in zip(dates, results, strict=True):
        for field, value in zip(entries[::2], entries[1::2], strict=True):
            kind, _, page = field.partition(":")
            if page in PAGES:
                if kind == "click":
                    clicks[page] += int(value)
                elif kind == "view":
                    views.append((day, page, int(value)))
    return render_dashboard(dates, sorted(views, key=lambda row: (row[0], -row[2], row[1])), clicks, live_voice=True)


admin_by_host = {
    host: make_app(host, CloudOwner(), report, lambda page: count("view", page), checkout)
    for host in PRODUCTION_HOSTS
}


VOICE_PAGE = (SITE / "backend/voice-intel.html").read_bytes()
VOICE_ROUTES = {"/admin/voice": "GET", "/admin/voice-data": "GET", "/admin/voice-sync": "POST",
                "/admin/voice-import": "POST", "/admin/voice-settings": "POST"}


def elevenlabs_key():
    return os.environ.get("ELEVENLABS_API_KEY", "").strip()


def read_body(env, limit):
    length = env.get("CONTENT_LENGTH", "")
    if not length.isdigit() or int(length) > limit:
        return None
    return env["wsgi.input"].read(int(length))


def voice_admin(env, host, path, send, empty):
    method = env["REQUEST_METHOD"]
    allowed = VOICE_ROUTES.get(path)
    if not allowed:
        return empty("404 Not Found")
    if method != allowed and not (method == "HEAD" and allowed == "GET"):
        return empty("405 Method Not Allowed", [("Allow", allowed)])
    if not CloudOwner().authorized(env.get("HTTP_COOKIE", "")):
        return empty("303 See Other", [("Location", "/admin")]) if path == "/admin/voice" else empty("401 Unauthorized")
    query = {k: v[0] for k, v in parse_qs(env.get("QUERY_STRING", "")).items()}
    if path == "/admin/voice":
        return send("200 OK", VOICE_PAGE, "text/html; charset=utf-8")
    if path == "/admin/voice-data":
        try:
            data = voice_report(redis, period=query.get("period", "30d"), start=query.get("from"), end=query.get("to"))
        except ValueError as exc:
            return send("400 Bad Request", {"error": str(exc)})
        return send("200 OK", data)
    if env.get("HTTP_ORIGIN") != "https://" + host:
        return empty("403 Forbidden")
    kind = env.get("CONTENT_TYPE", "").split(";")[0].strip()
    if path == "/admin/voice-sync":
        if not redis(["SET", "ucan:vi:manual", 1, "EX", 300, "NX"]):
            return send("429 Too Many Requests", {"error": "Tunggu 5 menit sebelum memperbarui lagi."})
        return send("200 OK", collect(redis, elevenlabs_key(), reason="manual", budget=45))
    if path == "/admin/voice-import":
        if kind != "text/csv":
            return empty("415 Unsupported Media Type")
        body = read_body(env, MAX_CSV_BYTES)
        if body is None:
            return send("413 Content Too Large", {"error": "Ukuran file maksimal 2 MB."})
        name = re.sub(r"[\x00-\x1f\x7f]", "", unquote(env.get("HTTP_X_FILE_NAME", "")))[:200] or "tanpa-nama.csv"
        dry = query.get("dry") == "1"
        try:
            return send("200 OK", import_export(redis, name, body, dry=dry))
        except ImportProblem as exc:
            if not dry:
                log_failed_import(redis, name, exc)
            return send("422 Unprocessable Content", {"error": str(exc)})
    if kind != "application/json":
        return empty("415 Unsupported Media Type")
    body = read_body(env, 8192)
    if body is None:
        return empty("413 Content Too Large")
    try:
        config = save_settings(redis, json.loads(body))
    except ValueError as exc:
        return send("422 Unprocessable Content", {"error": str(exc)})
    return send("200 OK", {"targets": config["targets"], "usd_idr": config["usd_idr"], "page_limit": config["page_limit"]})


def scheduled_voice(env, send, empty):
    secret = os.environ.get("CRON_SECRET", "")
    if len(secret) < 32:
        return empty("503 Service Unavailable")
    if not hmac.compare_digest(env.get("HTTP_AUTHORIZATION", "").encode(), ("Bearer " + secret).encode()):
        return empty("401 Unauthorized")
    if env["REQUEST_METHOD"] not in ("GET", "POST"):
        return empty("405 Method Not Allowed")
    result = collect(redis, elevenlabs_key(), reason="schedule", budget=45)
    return send("502 Bad Gateway" if result["status"] == "error" else "200 OK", result)


def app(env, start_response):
    def empty(status, headers=()):
        start_response(status, [("Cache-Control", "private, no-store"), ("Content-Length", "0"), *headers])
        return [b""]

    def send(status, body, content_type="application/json", headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        start_response(status, [("Content-Type", content_type), ("Cache-Control", "private, no-store"),
                                ("Content-Length", str(len(data))), *headers])
        return [b"" if env["REQUEST_METHOD"] == "HEAD" else data]

    host = env.get("HTTP_HOST", "").lower().removesuffix(":443")
    if host not in admin_by_host:
        return empty("404 Not Found")
    path = env.get("PATH_INFO", "")
    if path.rstrip("/") == "/api/site":
        path = parse_qs(env.get("QUERY_STRING", "")).get("route", [""])[0]
    try:
        if path == "/cron/voice":
            return scheduled_voice(env, send, empty)
        if path == "/admin/voice" or path.startswith("/admin/voice-"):
            return voice_admin(env, host, path, send, empty)
        if path == "/metrics/view":
            if env["REQUEST_METHOD"] != "POST" or env.get("HTTP_ORIGIN") != "https://" + host:
                return empty("403 Forbidden")
            page = parse_qs(env.get("QUERY_STRING", "")).get("page", [""])[0]
            if page not in PAGES:
                return empty("404 Not Found")
            count("view", page)
            return empty("204 No Content")
        if path not in CHECKOUTS and path not in ("/admin", "/admin/", "/admin/dashboard", "/admin/login", "/admin/logout"):
            return empty("404 Not Found")
        return admin_by_host[host]({**env, "PATH_INFO": path}, start_response)
    except StoreUnavailable:
        logging.warning("Admin data store or configuration unavailable")
        return empty("503 Service Unavailable")
