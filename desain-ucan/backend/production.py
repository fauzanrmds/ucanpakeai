"""Production WSGI application. Public media is served separately by Caddy."""
import argparse
from contextlib import closing
from http import HTTPStatus
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs

from owner import OwnerSession, SESSION_SECONDS, configure
from server import CHECKOUTS, PAGES, SITE, checkout_target, dashboard, initialize, public_html, record


LINK_PREVIEW = re.compile(
    r"whatsapp|facebookexternalhit|facebot|meta-externalagent|twitterbot|telegrambot|slackbot|"
    r"discordbot|linkedinbot|skypeuripreview|bytespider|googlebot|bingbot|"
    r"bot|crawler|spider|preview", re.I)


def is_link_preview(env):
    """Aplikasi chat/sosmed yang cuma ngintip link buat bikin pratinjau, bukan orang beneran."""
    purpose = (env.get("HTTP_SEC_PURPOSE", "") + env.get("HTTP_PURPOSE", "")).lower()
    return "prefetch" in purpose or bool(LINK_PREVIEW.search(env.get("HTTP_USER_AGENT", "")))


def create_app(db, host):
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host):
        raise ValueError("Isi UCAN_DOMAIN dengan nama domain tanpa skema atau path.")
    initialize(db)
    with closing(sqlite3.connect(db)) as conn:
        try:
            credentials = conn.execute("SELECT salt,verifier FROM owner WHERE id=1").fetchone()
        except sqlite3.OperationalError:
            credentials = None
    if not credentials:
        raise RuntimeError("Buat admin dulu dengan perintah init-admin.")
    return make_app(host, OwnerSession(credentials), lambda days: dashboard(db, days, None),
                    lambda page: record(db, page), lambda path, count: checkout_target(db, path, count))


def make_app(host, owner, report, record_view, checkout):
    login = (SITE / "backend/login.html").read_text(encoding="utf-8-sig")
    cookie_settings = "; Path=/admin; HttpOnly; Secure; SameSite=Strict"

    def application(env, start_response):
        path = env.get("PATH_INFO", "/")
        method = env["REQUEST_METHOD"]

        def reply(status, data=b"", headers=()):
            if isinstance(data, str):
                data = data.encode()
            start_response(f"{status} {HTTPStatus(status).phrase}", [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Cache-Control", "no-store"), ("Content-Length", str(len(data))),
                *headers,
            ])
            return [b"" if method == "HEAD" else data]

        def redirect(to, cookie=None):
            headers = [("Location", to)]
            if cookie is not None:
                headers.append(("Set-Cookie", cookie + cookie_settings))
            return reply(303, headers=headers)

        if env.get("HTTP_HOST", "").lower() not in (host, host + ":443"):
            return reply(400)
        if method == "POST":
            if path not in ("/admin/login", "/admin/logout"):
                return reply(404)
            if env.get("HTTP_ORIGIN") != "https://" + host:
                return reply(403)
            if path == "/admin/logout":
                owner.authorized(env.get("HTTP_COOKIE", ""), logout=True)
                return redirect("/admin", "ucan_owner=; Max-Age=0")
            length = env.get("CONTENT_LENGTH", "")
            if not re.fullmatch(r"[0-9]{1,4}", length) or int(length) > 4096:
                return reply(413)
            if env.get("CONTENT_TYPE","").split(";")[0] != "application/x-www-form-urlencoded":
                return reply(415)
            fields = parse_qs(env["wsgi.input"].read(int(length)).decode("utf8","replace"))
            status, token = owner.login(fields.get("password", [""])[0])
            if token:
                return redirect("/admin/dashboard", f"ucan_owner={token}; Max-Age={SESSION_SECONDS}")
            error = "Coba lagi dalam satu menit." if status == 429 else "Password belum cocok."
            return reply(status, login.replace("{{message}}", f'<p role="alert">{error}</p>'))
        if method not in ("HEAD","GET"):
            return reply(405, headers=[("Allow","GET, HEAD, POST")])
        if path in ("/admin", "/admin/", "/admin/dashboard"):
            if not owner.authorized(env.get("HTTP_COOKIE", "")):
                if path == "/admin/dashboard":
                    return redirect("/admin")
                return reply(200, login.replace("{{message}}", ""))
            if path != "/admin/dashboard":
                return redirect("/admin/dashboard")
            days = 30 if parse_qs(env.get("QUERY_STRING","")).get("days") == ["30"] else 7
            return reply(200, report(days))
        if path in CHECKOUTS:
            return redirect(checkout(path, method == "GET" and not is_link_preview(env)))
        page = "/index.html" if path == "/" else path
        if page not in PAGES:
            return reply(404)
        data = public_html(page)
        if method == "GET":
            record_view(page)
        return reply(200, data)
    return application


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["serve", "init-admin", "reset-password"])
    command = parser.parse_args().command
    os.umask(0o077)
    db = Path(os.environ.get("UCAN_DB","/data/views.sqlite3"))
    if command == "serve":
        from waitress import serve
        serve(create_app(db, os.environ["UCAN_DOMAIN"]), host="0.0.0.0", port=8080,
              threads=6, max_request_body_size=8192, max_request_header_size=16384,
              expose_tracebacks=False)
    else:
        initialize(db)
        configure(db, reset=command == "reset-password")
