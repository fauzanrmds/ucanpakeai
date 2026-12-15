"""Serve the Ucan storefront and its private, local analytics dashboard."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sqlite3
import socket
from threading import Thread
from urllib.parse import parse_qs, urlsplit
import json
import mimetypes
import os
import hashlib
import hmac
import time
from owner import OwnerSession, SESSION_SECONDS, configure

SITE = Path(__file__).resolve().parents[1]
WIB = timezone(timedelta(hours=7))
PAGES = {"/index.html": "Beranda", "/coba-sql.html": "Latihan SQL"}
FILES = {}
CHECKOUTS = {}
for page in (SITE / "produk").glob("*.html"):
    route = "/" + page.relative_to(SITE).as_posix()
    PAGES[route] = re.search(r"<h1>(.*?)</h1>", page.read_text(encoding="utf8")).group(1)
    link = re.search(r'<a class="checkout" href="(https://lynk\.id/[A-Za-z0-9_/-]+/checkout)"', page.read_text(encoding="utf8"))
    if link:
        CHECKOUTS["/checkout/" + page.stem] = (route, link[1])
for route in PAGES:
    FILES[route] = SITE / route[1:]
for name in ("base.css", "studio.css", "site.css", "theme.js", "home-demo.js", "carousel.js", "checkout-bar.js", "prompt-copy.js", "header-scroll.js"):
    FILES["/" + name] = SITE / name
for name in ("editor.css", "editor.js", "worker.js", "lab-db.js", "worker-db.js", "data/kopi_senja_v3.db.gz",
             "vendor/sql-wasm.js", "vendor/sql-wasm.wasm", "vendor/LICENSE"):
    FILES["/sql/" + name] = SITE / "sql" / name
for asset in (SITE / "assets").rglob("*"):
    if asset.is_file():
        FILES["/" + asset.relative_to(SITE).as_posix()] = asset
# Versi Inggris buat dilihat di laptop (tools/build-en.mjs). Di Vercel halaman /en/ dilayani langsung dari vercel-public.
for page in (SITE / "en").rglob("*.html"):
    FILES["/" + page.relative_to(SITE).as_posix()] = page
    if page.name == "index.html":
        FILES["/en/"] = page
for movie in re.findall(r'src="\.\./(animasi/[^"]+\.mp4)"', (SITE / "index.html").read_text(encoding="utf8")):
    FILES["/" + movie] = SITE.parent / movie


def initialize(db):
    db.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS views (day TEXT, page TEXT, hits INTEGER NOT NULL, PRIMARY KEY(day,page))")
        conn.execute("CREATE TABLE IF NOT EXISTS checkout_clicks (day TEXT, page TEXT, hits INTEGER NOT NULL, PRIMARY KEY(day,page))")
        conn.commit()


def public_html(page):
    content = FILES[page].read_bytes()
    route = "/checkout/" + Path(page).stem
    if route in CHECKOUTS:
        _, destination = CHECKOUTS[route]
        content = content.replace(f'href="{destination}"'.encode(), f'href="{route}"'.encode())
    return content


def checkout_target(db, route, count):
    page, destination = CHECKOUTS[route]
    if count:
        day = datetime.now(WIB).date().isoformat()
        try:
            with closing(sqlite3.connect(db, timeout=1)) as conn:
                conn.execute("INSERT INTO checkout_clicks VALUES (?,?,1) ON CONFLICT(day,page) DO UPDATE SET hits=hits+1", (day,page))
                conn.commit()
        except sqlite3.Error:
            # A failed analytics write must not interrupt the checkout.
            import logging
            logging.exception("Checkout analytics write failed")
    return destination


def record(db, page):
    day = datetime.now(WIB).date().isoformat()
    with closing(sqlite3.connect(db, timeout=10)) as conn:
        conn.execute("INSERT INTO views VALUES (?,?,1) ON CONFLICT(day,page) DO UPDATE SET hits=hits+1", (day, page))
        conn.commit()


def report_dates(days):
    today = datetime.now(WIB).date()
    return [(today - timedelta(days=i)).isoformat() for i in reversed(range(days))]


def dashboard(db, days, public_port):
    dates = report_dates(days)
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT day,page,hits FROM views WHERE day BETWEEN ? AND ? ORDER BY day, hits DESC, page", (dates[0], dates[-1])).fetchall()
        clicks = dict(conn.execute("SELECT page,SUM(hits) FROM checkout_clicks WHERE day BETWEEN ? AND ? GROUP BY page", (dates[0],dates[-1])))
    return render_dashboard(dates, rows, clicks, public_port)


def render_dashboard(dates, rows, clicks, public_port=None, *, live_voice=False):
    days = len(dates)
    timeline = dict.fromkeys(dates, 0)
    pages_by_day = {day: [] for day in dates}
    ranking = {}
    for day, page, hits in rows:
        pages_by_day[day].append([PAGES.get(page, page), hits])
        timeline[day] += hits
        ranking[page] = ranking.get(page, 0) + hits
    def rate(clicked, viewed):
        return min(100, round(100 * clicked / viewed)) if viewed else 0
    product_rows = "".join(
        f'<tr><th>{PAGES[page]}</th><td class="num">{ranking.get(page,0)}</td><td class="num"><b>{clicks.get(page,0)}</b></td>'
        f'<td><div class="rate"><span class="track"><i style="width:{rate(clicks.get(page,0), ranking.get(page,0))}%"></i></span>'
        f'<span>{rate(clicks.get(page,0), ranking.get(page,0))}%</span></div></td></tr>'
        for page, _ in sorted(CHECKOUTS.values(), key=lambda item: (-clicks.get(item[0],0), -ranking.get(item[0],0), item[0]))
    )
    product_views = sum(n for p,n in ranking.items() if p.startswith("/produk/"))
    total_clicks = sum(clicks.get(page, 0) for page, _ in CHECKOUTS.values())
    click_rate = (f"{100 * total_clicks / product_views:.1f}".replace(".", ",") + "% dari tampilan produk"
                  if product_views else "Belum ada tampilan produk")
    total = sum(timeline.values())
    daily_rows = "".join(
        f"<li data-pages='{escape(json.dumps(pages_by_day[day], ensure_ascii=False))}'><span>{day[8:]}/{day[5:7]}</span><b>{count}</b></li>"
        for day, count in timeline.items()
    )
    top = max(ranking.values(), default=0)
    table = "".join(f'<tr><th>{PAGES.get(page, escape(page))}<span class="track"><i style="width:{round(100 * n / top)}%"></i></span></th><td class="num"><b>{n}</b></td></tr>'
                    for page,n in sorted(ranking.items(), key=lambda r: (-r[1],r[0])))
    if not table:
        table = '<tr><td colspan="2">Belum ada halaman yang dibuka pada periode ini.</td></tr>'
    periods = "".join(f'<a href="?days={n}"' + (' aria-current="page"' if n == days else '') + f'>{n} hari</a>' for n in (7,30))
    template = (SITE / "backend/owner-dashboard.html").read_text(encoding="utf8")
    voice_panel = (SITE / "backend/voice-panel.html").read_text(encoding="utf8") if live_voice else voice_tracker_frame()
    template = template.replace("{{voice_tracker}}", voice_panel)
    voice_nav = '<a href="/admin/voice">Voice</a>' if live_voice else ""
    for key,value in dict(voice_nav=voice_nav, periods=periods, total=total, today=timeline[dates[-1]], products=product_views, clicks=total_clicks, click_rate=click_rate, bars=daily_rows, product_rows=product_rows, table=table, period=f"{dates[0]} s.d. {dates[-1]} · WIB", public_port=public_port).items():
        template = template.replace("{{"+key+"}}", str(value))
    return template.encode()


def voice_tracker_frame():
    origin = os.getenv("TRACKER_EMBED_ORIGIN", "").rstrip("/")
    secret = os.getenv("TRACKER_EMBED_SECRET", "")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?", origin) or len(secret) < 32:
        return ""
    expiry = str(int(time.time()) + 300)
    signature = hmac.new(secret.encode(), ("voice-embed:" + expiry).encode(), hashlib.sha256).hexdigest()
    return (f'<iframe title="ElevenLabs Voice Analytics Tracker" referrerpolicy="no-referrer" '
            f'src="{origin}/embed?expires={expiry}&amp;sig={signature}" '
            'style="width:100%;height:900px;border:0;border-radius:12px"></iframe>')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_HEAD(self):
        self.respond(False)

    def do_GET(self):
        self.respond(True)

    def admin_response(self, status, data=b"", location=None, cookie=None):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if location:
            self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def login_page(self, status=200, message=""):
        form = (SITE / "backend/login.html").read_text(encoding="utf-8-sig")
        notice = f'<p role="alert">{escape(message)}</p>' if message else ""
        self.admin_response(status, form.replace("{{message}}", notice).encode())

    def do_POST(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        if self.server.admin or host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self.send_error(403)
            return
        if self.headers.get("Origin") != f"http://{host}":
            self.send_error(403)
            return
        if self.path == "/admin/logout":
            self.server.owner.authorized(self.headers.get("Cookie", ""), logout=True)
            self.admin_response(303, location="/admin", cookie="ucan_owner=; Path=/admin; HttpOnly; SameSite=Strict; Max-Age=0")
            return
        if self.path != "/admin/login":
            self.send_error(404)
            return
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,4}", length) or int(length) > 4096:
            self.send_error(400)
            return
        fields = parse_qs(self.rfile.read(int(length)).decode("utf8", "replace"))
        status, token = self.server.owner.login(fields.get("password", [""])[0])
        if token:
            cookie = f"ucan_owner={token}; HttpOnly; SameSite=Strict; Path=/admin; Max-Age={SESSION_SECONDS}"
            self.admin_response(303, location="/admin/dashboard", cookie=cookie)
        else:
            self.login_page(status, "Coba lagi dalam satu menit." if status == 429 else "Password belum cocok.")

    def respond(self, body):
        port = self.server.server_port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self.send_error(403)
            return
        url = urlsplit(self.path)
        path = url.path
        if self.server.admin:
            if path not in ("/", "/dashboard"):
                self.send_error(404)
                return
            self.admin_response(303, location=f"http://127.0.0.1:{self.server.public_port}/admin")
            return
        if path in ("/admin", "/admin/", "/admin/dashboard"):
            signed_in = self.server.owner.authorized(self.headers.get("Cookie", ""))
            if not signed_in and path == "/admin/dashboard":
                self.admin_response(303, location="/admin")
            elif not signed_in:
                self.login_page()
            elif path != "/admin/dashboard":
                self.admin_response(303, location="/admin/dashboard")
            else:
                days = 30 if parse_qs(url.query).get("days") == ["30"] else 7
                self.admin_response(200, dashboard(self.server.db, days, port))
            return
        page = "/index.html" if path == "/" else path
        if path in CHECKOUTS:
            self.admin_response(303, location=checkout_target(self.server.db, path, body))
            return
        if page in PAGES:
            if body:
                record(self.server.db, page)
            self.admin_response(200, public_html(page))
            return
        file = FILES.get(page)
        if not file or not file.is_file():
            self.send_error(404)
            return
        size = file.stat().st_size
        start, end = 0, size - 1
        partial = self.headers.get("Range") if file.suffix == ".mp4" else None
        if partial:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", partial)
            if match:
                start = int(match[1])
                end = min(end,int(match[2])) if match[2] else end
            if not match or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if partial else 200)
        mime = "text/vtt" if file.suffix == ".vtt" else mimetypes.guess_type(file.name)[0]
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(end-start+1))
        if file.suffix == ".mp4":
            self.send_header("Accept-Ranges","bytes")
        if partial:
            self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
        self.end_headers()
        if body:
            try:
                with file.open("rb") as stream:
                    stream.seek(start)
                    remaining = end-start+1
                    while remaining:
                        chunk = stream.read(min(65536,remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=18770)
    parser.add_argument("--admin-port",type=int,default=18771)
    parser.add_argument("--db",type=Path,default=SITE/"backend/data/views.sqlite3")
    parser.add_argument("--reset-password", action="store_true")
    args = parser.parse_args()
    initialize(args.db)
    credentials = configure(args.db, args.reset_password)
    with LocalServer(("127.0.0.1",args.port),Handler) as web, LocalServer(("127.0.0.1",args.admin_port),Handler) as admin:
        web.owner = OwnerSession(credentials)
        web.admin, admin.admin = False, True
        web.db = admin.db = args.db
        admin.public_port = web.server_port
        Thread(target=web.serve_forever,daemon=True).start()
        print(f"Web http://127.0.0.1:{web.server_port} | Login http://127.0.0.1:{web.server_port}/admin",flush=True)
        admin.serve_forever()


if __name__ == "__main__":
    main()
