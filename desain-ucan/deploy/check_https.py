"""Run inside the isolated edge network namespace via test_images.py."""
import http.client
import re
import ssl
from urllib.parse import urlencode

context = ssl.create_default_context(cadata=ca)

def request(path, method="GET", data=None, headers=None):
    conn = http.client.HTTPSConnection("localhost", context=context, timeout=5)
    conn.request(method, path, body=data, headers=headers or {})
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response, body

conn = http.client.HTTPConnection("localhost")
conn.request("GET", "/")
assert conn.getresponse().status == 308
conn.close()
home, html = request("/")
assert home.status == 200 and home.getheader("Strict-Transport-Security")
for asset in ("assets/ucan.png","assets/favicon-round.png","studio.css","assets/ep01.vtt"):
    assert request("/"+asset)[0].status == 200, asset
videos = re.findall(rb'src="\.\./(animasi/[^"]+\.mp4)"', html)
assert len(videos) == 6
for video in videos:
    assert request("/"+video.decode(),headers={"Range":"bytes=0-63"})[0].status == 206
products = re.findall(rb'href="(produk/[^"]+\.html)"', html)
for path in products:
    assert request("/"+path.decode())[0].status == 200
for private in ("/backend/data/views.sqlite3","/data/views.sqlite3","/backend/owner.py","/PRD.md"):
    assert request(private)[0].status == 404
assert request("/admin/dashboard")[0].status == 303
assert request("/admin")[0].status == 200
auth,_ = request("/admin/login", "POST", urlencode({"password":password}),
                 {"Content-Type":"application/x-www-form-urlencoded","Origin":"https://localhost"})
assert auth.status == 303, auth.status
cookie = auth.getheader("Set-Cookie")
assert "HttpOnly" in cookie and "Secure" in cookie
session = {"Cookie":cookie.split(";")[0]}
report, body = request("/admin/dashboard?days=30",headers=session)
assert report.status == 200 and b"data-pages" in body
assert f"Tampilan produk<strong>{len(products)}".encode() in body
assert request("/admin/logout","POST","",dict(session,Origin="https://localhost"))[0].status == 303
assert request("/admin/dashboard",headers=session)[0].status == 303
print("HTTPS, redirect, catalog, assets, six video ranges, private paths, dashboard analytics, login and logout passed.")
