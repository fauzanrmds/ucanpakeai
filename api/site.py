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
from urllib.parse import parse_qs
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desain-ucan" / "backend"))
from owner import SESSION_SECONDS, digest
from production import make_app
from server import CHECKOUTS, PAGES, render_dashboard, report_dates
from voice_live import voice_report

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


def app(env, start_response):
    def empty(status):
        start_response(status, [("Cache-Control", "private, no-store"), ("Content-Length", "0")])
        return [b""]

    host = env.get("HTTP_HOST", "").lower().removesuffix(":443")
    if host not in admin_by_host:
        return empty("404 Not Found")
    path = env.get("PATH_INFO", "")
    if path.rstrip("/") == "/api/site":
        path = parse_qs(env.get("QUERY_STRING", "")).get("route", [""])[0]
    try:
        if path == "/admin/voice":
            if not CloudOwner().authorized(env.get("HTTP_COOKIE", "")):
                return empty("401 Unauthorized")
            if env["REQUEST_METHOD"] != "GET":
                return empty("405 Method Not Allowed")
            data = json.dumps(voice_report(redis)).encode()
            start_response("200 OK", [("Content-Type", "application/json"), ("Cache-Control", "private, no-store"),
                                      ("Content-Length", str(len(data)))])
            return [data]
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
