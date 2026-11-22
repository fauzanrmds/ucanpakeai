"""Local owner authentication. Credential setup runs in the owner's terminal."""
from collections import deque
from contextlib import closing
from getpass import getpass
import hashlib
import hmac
from http.cookies import CookieError, SimpleCookie
import secrets
import sqlite3
from threading import Lock
from time import monotonic

SESSION_SECONDS = 8 * 3600


def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)


def configure(db, reset=False):
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS owner (id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB, verifier BLOB)")
        row = conn.execute("SELECT salt, verifier FROM owner WHERE id=1").fetchone()
        if row and not reset:
            return row
        print("Buat password admin Ucan di terminal ini (minimal 12 karakter).")
        while True:
            password = getpass("Password baru: ")
            if len(password) >= 12 and password == getpass("Ulangi password: "):
                break
            print("Password terlalu pendek atau konfirmasi berbeda.")
        salt = secrets.token_bytes(16)
        verifier = digest(password, salt)
        conn.execute("INSERT OR REPLACE INTO owner VALUES (1,?,?)", (salt,verifier))
        conn.commit()
        return salt, verifier


class OwnerSession:
    def __init__(self, credential):
        self.salt, self.verifier = credential
        self.lock = Lock()
        self.failures = deque()
        self.token = None
        self.expires = 0

    def login(self, password):
        with self.lock:
            now = monotonic()
            while self.failures and self.failures[0] <= now - 60:
                self.failures.popleft()
            if len(self.failures) >= 6:
                return 429, None
            if not hmac.compare_digest(digest(password,self.salt),self.verifier):
                self.failures.append(now)
                return 401, None
            self.failures.clear()
            self.token = secrets.token_urlsafe(32)
            self.expires = now + SESSION_SECONDS
            return 303, self.token

    def authorized(self, header, logout=False):
        cookies = SimpleCookie()
        try:
            cookies.load(header)
        except CookieError:
            return False
        value = cookies.get("ucan_owner")
        with self.lock:
            valid = (value and self.token and self.expires > monotonic()
                     and hmac.compare_digest(value.value.encode(), self.token.encode()))
            if valid and logout:
                self.token = None
            return bool(valid)
