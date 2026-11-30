"""Run with python backend/test_production.py from the site directory."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest
from urllib.parse import urlencode

from owner import digest
from production import create_app
from server import initialize


class ProductionFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "views.sqlite3"
        initialize(self.db)
        with self.assertRaises(RuntimeError):
            create_app(self.db, "ucan.test")
        self.password = secrets.token_urlsafe(24)
        salt = secrets.token_bytes(16)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE owner (id INTEGER PRIMARY KEY,salt BLOB,verifier BLOB)")
            conn.execute("INSERT INTO owner VALUES (1,?,?)", (salt,digest(self.password,salt)))
            conn.commit()
        self.app = create_app(self.db,"ucan.test")

    def request(self, path, method="GET", data=None, **headers):
        payload = urlencode(data or {}).encode()
        env = dict(HTTP_HOST="ucan.test", HTTP_ORIGIN="https://ucan.test", REQUEST_METHOD=method,
                   PATH_INFO=path, CONTENT_TYPE="application/x-www-form-urlencoded", CONTENT_LENGTH=str(len(payload)))
        env.update(headers)
        env["wsgi.input"] = BytesIO(payload)
        result = {}
        def start(status, response_headers):
            result.update(code=int(status[:3]), headers=dict(response_headers))
        result["body"] = b"".join(self.app(env,start))
        return result

    def test_private_report_checkout_pages_and_logout(self):
        self.assertEqual(self.request("/admin/dashboard")["headers"]["Location"],"/admin")
        self.assertEqual(self.request("/")["code"],200)
        self.assertEqual(self.request("/produk/paket-lengkap.html")["code"],200)
        form = dict(password=self.password)
        self.assertEqual(self.request("/admin/login","POST",form,HTTP_ORIGIN="https://other.test")["code"],403)
        self.assertEqual(self.request("/admin/login","POST",dict(password="wrong"))["code"],401)
        auth = self.request("/admin/login","POST",form)
        self.assertEqual(auth["code"],303)
        cookie = auth["headers"]["Set-Cookie"]
        for flag in ("HttpOnly","Secure","SameSite=Strict","Path=/admin"):
            self.assertIn(flag,cookie)
        session = dict(HTTP_COOKIE=cookie.split(";")[0])
        report = self.request("/admin/dashboard",**session)
        self.assertIn(b'Tampilan halaman</p><strong>2',report["body"])
        self.assertIn(b'Tampilan produk</p><strong>1',report["body"])
        self.assertNotIn(b"127.0.0.1",report["body"])
        self.assertEqual(self.request("/admin/logout","POST",**session)["code"],303)
        self.assertEqual(self.request("/admin/dashboard",**session)["code"],303)
        self.app = create_app(self.db,"ucan.test")
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT SUM(hits) FROM views").fetchone()[0],2)

    def test_checkout_counts_by_product_and_period(self):
        from datetime import datetime, timedelta
        from server import CHECKOUTS, WIB
        self.assertEqual(len(CHECKOUTS), 7)
        for route, (page, destination) in CHECKOUTS.items():
            self.assertIn(f'href="{route}"'.encode(), self.request(page)["body"])
            self.assertEqual(self.request(route, "HEAD")["headers"]["Location"], destination)
        route = "/checkout/ebook-02"
        page, destination = CHECKOUTS[route]
        result = self.request(route)
        self.assertEqual((result["code"],result["headers"]["Location"]), (303,destination))
        for agent in ("WhatsApp/2.23.20.0", "facebookexternalhit/1.1", "TelegramBot (like TwitterBot)", "Twitterbot/1.0"):
            self.assertEqual(self.request(route, HTTP_USER_AGENT=agent)["headers"]["Location"], destination)
        self.assertEqual(self.request(route, HTTP_SEC_PURPOSE="prefetch")["headers"]["Location"], destination)
        self.assertEqual(self.request("/checkout/template-excel")["code"],404)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT page,hits FROM checkout_clicks").fetchall(),[(page,1)])
            day = (datetime.now(WIB).date()-timedelta(days=10)).isoformat()
            conn.execute("INSERT INTO checkout_clicks VALUES (?,?,?)",(day,page,2))
            conn.commit()
        auth = self.request("/admin/login","POST",dict(password=self.password))
        cookie = auth["headers"]["Set-Cookie"].split(";")[0]
        for period, count in [(7,1),(30,3)]:
            rows = self.request("/admin/dashboard",QUERY_STRING=f"days={period}",HTTP_COOKIE=cookie)["body"]
            self.assertIn(f'<th>SQL Untuk Data Analyst</th><td class="num">1</td><td class="num"><b>{count}</b></td>'.encode(),rows)

    def test_host_private_paths_and_rate_limit(self):
        self.assertEqual(self.request("/",HTTP_HOST="other.test")["code"],400)
        for path in ("/data/views.sqlite3","/backend/server.py","/backend/data/views.sqlite3","/backend/owner-dashboard.html","/produk/../backend/owner.py"):
            self.assertEqual(self.request(path)["code"],404)
        for _ in range(6):
            self.assertEqual(self.request("/admin/login","POST",dict(password="wrong"))["code"],401)
        self.assertEqual(self.request("/admin/login","POST",dict(password="wrong"))["code"],429)


if __name__ == "__main__":
    unittest.main()
