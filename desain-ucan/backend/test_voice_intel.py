"""Run with python backend/test_voice_intel.py from the site directory."""
from datetime import datetime
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from unittest import mock

import voice_intel as vi
from voice_intel import NS, PRIMARY_ID, WIB


class FakeRedis:
    """In-memory stand-in for the Upstash REST calls the admin makes (string values, like Upstash)."""

    def __init__(self):
        self.data = {}
        self.calls = 0

    def __call__(self, payload, *, pipeline=False):
        if pipeline:
            return [self.run(command) for command in payload]
        return self.run(payload)

    def run(self, command):
        self.calls += 1
        op, *args = command
        args = [a if isinstance(a, str) else str(a) for a in args]
        op = op.upper()
        if op == "GET":
            return self.data.get(args[0])
        if op == "SET":
            key, value, *options = args
            if "NX" in [o.upper() for o in options] and key in self.data:
                return None
            self.data[key] = value
            return "OK"
        if op == "DEL":
            return sum(self.data.pop(k, None) is not None for k in args)
        if op in ("HSET", "HSETNX"):
            table = self.data.setdefault(args[0], {})
            if op == "HSETNX":
                if args[1] in table:
                    return 0
                table[args[1]] = args[2]
                return 1
            added = 0
            for field, value in zip(args[1::2], args[2::2]):
                added += field not in table
                table[field] = value
            return added
        if op == "INCR":
            self.data[args[0]] = str(int(self.data.get(args[0], 0)) + 1)
            return int(self.data[args[0]])
        if op == "HGET":
            return self.data.get(args[0], {}).get(args[1])
        if op == "RENAME":
            if args[0] not in self.data:
                raise AssertionError("RENAME of a missing key")
            self.data[args[1]] = self.data.pop(args[0])
            return "OK"
        if op == "HDEL":
            table = self.data.get(args[0], {})
            return sum(table.pop(f, None) is not None for f in args[1:])
        if op == "HGETALL":
            return [part for item in self.data.get(args[0], {}).items() for part in item]
        if op == "HMGET":
            table = self.data.get(args[0], {})
            return [table.get(f) for f in args[1:]]
        if op == "HINCRBY":
            table = self.data.setdefault(args[0], {})
            table[args[1]] = str(int(table.get(args[1], 0)) + int(args[2]))
            return int(table[args[1]])
        if op == "LPUSH":
            items = self.data.setdefault(args[0], [])
            for value in args[1:]:
                items.insert(0, value)
            return len(items)
        if op in ("LRANGE", "LTRIM"):
            items = self.data.get(args[0], [])
            start, stop = int(args[1]), int(args[2])
            chosen = items[start:None if stop == -1 else stop + 1]
            if op == "LTRIM":
                self.data[args[0]] = chosen
                return "OK"
            return chosen
        raise AssertionError("Unsupported command " + op)


def at(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=WIB).timestamp())


class Library:
    """A fake trending list: 250 Indonesian voices with Ucan at a chosen position."""

    def __init__(self, position=150, added=4500, c7=6_600_000, c1y=9_400_000, total=250):
        self.position, self.added, self.c7, self.c1y, self.total = position, added, c7, c1y, total
        self.requests = []
        self.fail = None

    def record(self, identity, name):
        return {"voice_id": identity, "name": name, "cloned_by_count": self.added if identity == PRIMARY_ID else 10,
                "usage_character_count_7d": self.c7, "usage_character_count_1y": self.c1y,
                "category": "high_quality", "date_unix": 1796306587, "free_users_allowed": True,
                "verified_languages": [{"language": "id", "model_id": "eleven_v4", "preview_url": "https://x"}]}

    def voices(self):
        ids = [f"voice{i:015d}" for i in range(self.total)]
        if self.position:
            ids[self.position - 1] = PRIMARY_ID
        return ids

    def __call__(self, params):
        self.requests.append(params)
        if self.fail:
            raise vi.SyncError(self.fail)
        ids = self.voices()
        if "search" in params:
            return {"voices": [self.record(PRIMARY_ID, "Ucan")] if self.position else [], "has_more": False}
        page = params["page"]
        chunk = ids[page * 100:(page + 1) * 100]
        return {"voices": [self.record(i, "Ucan - Warm Indonesian Storyteller" if i == PRIMARY_ID else "Voice") for i in chunk],
                "has_more": (page + 1) * 100 < len(ids),
                "total_count": self.total}


EARNINGS = '''Time,voice_id,voice_name,usage_category,request_source,Earnings
"2026-12-08T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Website","3.5"
"2026-12-08T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","API","0.7"
"2026-12-08T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Free-tier workspace","Website","0"
"2026-12-09T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Website","5.25"
"2026-12-09T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Delayed payout","0"
"2026-12-10T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Website","1.0"
'''
CHARACTERS = '''Time,voice_id,voice_name,usage_category,request_source,Characters
"2026-12-08T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Website","80000"
"2026-12-08T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Free-tier workspace","Website","320000"
"2026-12-09T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Website","100000"
"2026-12-09T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Free-tier workspace","Mobile App","400000"
'''
REQUESTS = '''Time,voice_id,voice_name,usage_category,request_source,Requests
"2026-12-08T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Paid-tier workspace","Website","300"
"2026-12-09T00:00:00+0700","9xbpr4eAs6X2XRr5hfZ3","Ucan (9xbpr4eAs6X2XRr5hfZ3)","Free-tier workspace","Website","950"
'''


class Collector(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.api = Library()

    def collect(self, when, reason="manual", **changes):
        for key, value in changes.items():
            setattr(self.api, key, value)
        return vi.collect(self.redis, "key", reason=reason, now=at(when), fetch=self.api)

    def snaps(self, day):
        return vi.parse_snaps(self.redis(["HGETALL", f"{NS}snap:{PRIMARY_ID}:{day}"]))

    def test_paginates_to_rank_and_keeps_history(self):
        result = self.collect("2026-12-09T23:40:00")
        # The first run of every six hours reads the top 500 even after the voice is found.
        self.assertEqual((result["status"], result["requests"], result["fetched"], result["saved"]), ("ok", 3, 250, 1))
        self.assertEqual([r["page"] for r in self.api.requests], [0, 1, 2])
        wide = json.loads(self.redis(["GET", NS + "top500"]))
        self.assertEqual((len(wide["rows"]), wide["rows"][149][0], wide["rows"][149][7]), (250, PRIMARY_ID, "id"))
        self.api.requests.clear()
        self.collect("2026-12-09T23:55:00")
        self.assertEqual([r["page"] for r in self.api.requests], [0, 1])
        self.assertEqual(self.api.requests[0], {"language": "id", "sort": "trending", "page_size": 100, "page": 0})
        snaps = self.snaps("2026-12-09")
        self.assertEqual([s["rank"] for s in snaps], [281, 150, 150])
        self.assertEqual(snaps[0]["flag"], "seed")
        self.assertEqual((snaps[1]["total"], snaps[1]["added"]), (250, 4500))
        meta = json.loads(self.redis(["GET", NS + "meta:" + PRIMARY_ID]))
        self.assertEqual(meta["verified_languages"], [{"language": "id", "model_id": "eleven_v4", "accent": None, "locale": None}])
        self.assertNotIn("preview_url", json.dumps(meta))
        top = json.loads(self.redis(["GET", NS + "top100"]))
        self.assertEqual(len(top["voices"]), 100)
        self.assertEqual(top["voices"][0]["rank"], 1)

        self.collect("2026-12-10T00:10:00", added=4510)
        self.collect("2026-12-10T12:00:00", added=4600, position=120)
        self.collect("2026-12-10T23:45:00", added=4700, position=100)
        daily = json.loads(self.redis(["HGETALL", NS + "daily:" + PRIMARY_ID])[3])
        self.assertEqual(daily["date"], "2026-12-10")
        self.assertTrue(daily["open_exact"])
        self.assertEqual((daily["new_added"], daily["best"], daily["worst"], daily["closing_rank"]), (200, 100, 150, 100))
        self.assertEqual(len(self.snaps("2026-12-09")), 3)
        first_day = json.loads(dict(vi.pairs(self.redis(["HGETALL", NS + "daily:" + PRIMARY_ID])))["2026-12-09"])
        self.assertFalse(first_day["open_exact"])
        self.assertEqual(first_day["new_added"], 66)
        self.assertEqual(json.loads(self.redis(["GET", NS + "best:" + PRIMARY_ID]))["rank"], 100)

        skipped = self.collect("2026-12-10T23:50:00", reason="schedule")
        self.assertEqual(skipped["status"], "skipped")
        self.assertEqual(len(self.snaps("2026-12-10")), 3)
        self.assertEqual(self.redis(["HSETNX", f"{NS}snap:{PRIMARY_ID}:2026-12-10", at("2026-12-10T23:45:00"), "{}"]), 0)
        self.assertEqual(len(self.redis(["LRANGE", NS + "sync", 0, -1])), 5)
        self.assertIsNone(self.redis(["GET", NS + "lock"]))

    def test_outside_range_failure_and_missing_key(self):
        vi.save_settings(self.redis, {"page_limit": 1})
        self.redis(["SET", NS + "top500:t", at("2026-12-10T07:00:00")])
        result = self.collect("2026-12-10T08:00:00")
        self.assertEqual(result["status"], "partial")
        latest = self.snaps("2026-12-10")[-1]
        self.assertEqual((latest["rank"], latest["flag"], latest["added"]), (None, "outside", 4500))
        report = vi.report(self.redis, period="today", now=at("2026-12-10T08:05:00"))
        self.assertIsNone(report["kpis"]["current"])
        self.assertEqual(report["kpis"]["latest"]["flag"], "outside")

        before = self.snaps("2026-12-10")
        failed = self.collect("2026-12-10T09:00:00", fail="ElevenLabs mengembalikan HTTP 500.")
        self.assertEqual((failed["status"], failed["saved"]), ("error", 0))
        self.assertEqual(self.snaps("2026-12-10"), before)
        self.assertIsNotNone(self.redis(["GET", NS + "meta:" + PRIMARY_ID]))
        no_key = vi.collect(self.redis, "", reason="manual", now=at("2026-12-10T10:00:00"), fetch=self.api)
        self.assertEqual(no_key["status"], "error")
        self.assertIn("ELEVENLABS_API_KEY", no_key["error"])

    def test_absent_voice_is_not_rank_zero(self):
        result = self.collect("2026-12-10T08:00:00", position=0)
        self.assertEqual(result["status"], "error")
        self.assertEqual([s["flag"] for s in self.snaps("2026-12-10")], [])


class Imports(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()

    def run_import(self, text, dry=False, name="file.csv"):
        return vi.import_export(self.redis, name, text.encode(), dry=dry, now=at("2026-12-10T09:00:00"))

    def test_preview_upsert_and_no_double_counting(self):
        preview = self.run_import(EARNINGS, dry=True)
        self.assertEqual((preview["type"], preview["rows"], preview["inserted"], preview["from"], preview["to"]),
                         ("earnings", 6, 6, "2026-12-08", "2026-12-10"))
        self.assertNotIn(NS + "csv:earnings", self.redis.data)
        self.run_import(EARNINGS)
        again = self.run_import(EARNINGS, dry=True)
        self.assertEqual((again["inserted"], again["updated"], again["unchanged"], again["seen_before"]), (0, 0, 6, True))
        self.run_import(EARNINGS)
        changed = self.run_import(EARNINGS.replace('"Website","1.0"', '"Website","2.5"'))
        self.assertEqual((changed["inserted"], changed["updated"]), (0, 1))
        self.run_import(CHARACTERS)
        self.run_import(REQUESTS)
        days = vi.earnings_days(PRIMARY_ID, *self.redis([["HGETALL", NS + "csv:" + m] for m in ("earnings", "characters", "requests")], pipeline=True))
        self.assertAlmostEqual(days["2026-12-08"]["earnings"], 4.2)
        self.assertAlmostEqual(days["2026-12-10"]["earnings"], 2.5)
        self.assertEqual(days["2026-12-09"]["characters_paid"], 100000)
        self.assertEqual(days["2026-12-09"]["paid_share"], 20)
        self.assertEqual(days["2026-12-08"]["by_source"]["API"]["earnings"], 0.7)
        self.assertEqual(days["2026-12-09"]["by_source"]["Delayed payout"]["earnings"], 0)
        self.assertNotIn("characters", days["2026-12-10"]["present"])
        self.assertEqual(len(self.redis(["LRANGE", NS + "imports", 0, -1])), 5)
        self.assertEqual(set(self.redis.data[NS + "csv:partial"]), {"earnings|2026-12-10", "characters|2026-12-09", "requests|2026-12-09"})

    def test_partial_days_follow_the_latest_covering_export(self):
        head = EARNINGS.splitlines()[0]
        rows = [line for line in EARNINGS.splitlines()[1:]]
        older = "\n".join([head] + [r.replace('"3.5"', '"1.0"') for r in rows if "12-08" in r]) + "\n"
        self.run_import(EARNINGS)
        warning = self.run_import(older, dry=True)
        self.assertEqual((warning["decreased"], warning["updated"]), (1, 1))
        self.run_import(older)
        self.assertEqual(set(self.redis.data[NS + "csv:partial"]), {"earnings|2026-12-08", "earnings|2026-12-10"})
        self.run_import(EARNINGS)
        self.assertEqual(set(self.redis.data[NS + "csv:partial"]), {"earnings|2026-12-10"})
        data = vi.report(self.redis, period="7d", now=at("2026-12-11T09:00:00"))
        self.assertEqual({r["date"]: r["partial"] for r in data["csv"]}, {"2026-12-08": False, "2026-12-09": False, "2026-12-10": True})

    def test_rejects_wrong_files(self):
        for text, message in [("a,b\n1,2\n", "Kolom"), (EARNINGS.replace('"3.5"', '"tiga"'), "Baris 2"),
                              (EARNINGS.replace('"0.7"', '"-1"'), "Baris 3"), (CHARACTERS.replace('"80000"', '"1.5"'), "Baris 2"),
                              (EARNINGS + EARNINGS.splitlines()[1] + "\n", "ganda"), (EARNINGS.splitlines()[0] + "\n", "tidak berisi")]:
            with self.subTest(message=message), self.assertRaisesRegex(vi.ImportProblem, message):
                self.run_import(text, dry=True)
        with self.assertRaises(vi.ImportProblem):
            vi.import_export(self.redis, "x.csv", b"\xff\xfe", dry=True)
        self.assertEqual(self.redis.data, {})


class Report(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        api = Library()
        for when, added, position in [("2026-12-09T23:40:00", 4500, 150), ("2026-12-10T00:05:00", 4510, 140),
                                      ("2026-12-10T08:00:00", 4560, 130), ("2026-12-10T08:30:00", 4570, 120)]:
            api.added, api.position = added, position
            vi.collect(self.redis, "key", reason="manual", now=at(when), fetch=api)
        for text in (EARNINGS, CHARACTERS, REQUESTS):
            vi.import_export(self.redis, "f.csv", text.encode(), dry=False, now=at("2026-12-10T08:40:00"))

    def test_kpis_earnings_and_targets(self):
        data = vi.report(self.redis, period="7d", now=at("2026-12-10T08:45:00"))
        json.dumps(data)
        k = data["kpis"]
        self.assertEqual(k["current"]["rank"], 120)
        self.assertEqual(k["change_30m"]["gain"], 10)
        self.assertIsNone(k["change_24h"])
        self.assertAlmostEqual(k["percentile"], 48.0)
        self.assertEqual(k["best"]["rank"], 120)
        self.assertEqual((k["added"], k["new_today"], k["new_today_exact"]), (4570, 70, True))
        self.assertEqual(k["projection_today"], 193)  # 70 baru dalam 8 j 50 m, diteruskan sampai 24.00
        e = data["earnings"]
        self.assertEqual((e["today"], e["today_partial"], e["edge"]), (1.0, True, "2026-12-10"))
        self.assertAlmostEqual(e["yesterday"], 5.25)
        self.assertFalse(e["yesterday_partial"])
        self.assertAlmostEqual(e["lifetime"], 10.45)
        self.assertAlmostEqual(e["dod"]["pct"], 25.0)
        self.assertEqual(e["complete_days"], 2)
        self.assertAlmostEqual(e["per_million_chars"], 9.45 / 900000 * 1e6)
        self.assertAlmostEqual(e["per_thousand_requests"], 9.45 / 1250 * 1000)
        days = {r["date"]: r["metrics"] for r in data["targets"]["days"]}
        self.assertEqual(days["2026-12-08"]["earnings"]["status"], "target")
        self.assertEqual(days["2026-12-09"]["earnings"]["status"], "stretch")
        self.assertEqual(days["2026-12-10"]["earnings"]["status"], "below")
        self.assertTrue(days["2026-12-10"]["earnings"]["partial"])
        self.assertEqual(days["2026-12-09"]["paid_share"]["status"], "stretch")
        self.assertEqual(days["2026-12-09"]["requests"]["status"], "minimum")
        self.assertIsNone(days["2026-12-07"]["earnings"]["value"])
        self.assertEqual(days["2026-12-10"]["added_users"]["value"], 70)
        self.assertEqual(data["targets"]["streak"], 2)
        self.assertAlmostEqual(data["targets"]["monthly"]["earnings"]["actual"], 10.45)
        self.assertEqual(data["targets"]["monthly"]["earnings"]["target"], 40)
        self.assertEqual(data["period"], {"key": "7d", "from": "2026-12-04", "to": "2026-12-10", "raw": True})
        p = data["period_summary"]
        self.assertAlmostEqual(p["earnings"]["value"], 10.45)
        self.assertEqual((p["earnings"]["days"], p["earnings"]["partial"]), (3, True))
        self.assertEqual((p["characters"]["value"], p["paid_characters"]["value"], p["requests"]["value"]), (900000, 180000, 1250))
        self.assertAlmostEqual(p["paid_share"], 20.0)
        self.assertAlmostEqual(p["per_million_chars"], 10.5)
        self.assertAlmostEqual(p["average_daily"], 4.725)
        self.assertEqual(p["highest"]["date"], "2026-12-09")
        self.assertEqual(p["earnings_target"], 28)
        self.assertEqual((p["new_added"], p["new_added_exact"], p["best_rank"], p["worst_rank"]), (136, False, 120, 281))
        whole = vi.report(self.redis, period="yesterday", now=at("2026-12-10T08:45:00"))
        self.assertEqual((whole["targets"]["today"]["date"], whole["targets"]["today"]["metrics"]["earnings"]["value"]), ("2026-12-10", 1.0))
        self.assertEqual([r["date"] for r in whole["targets"]["days"]], ["2026-12-09"])
        yesterday = whole["period_summary"]
        self.assertAlmostEqual(yesterday["earnings"]["value"], 5.25)
        self.assertEqual((yesterday["earnings"]["partial"], yesterday["characters"]["partial"]), (False, True))
        self.assertEqual((yesterday["new_added"], yesterday["best_rank"], yesterday["days"]), (66, 150, 1))
        empty = vi.report(self.redis, period="custom", start="2026-11-01", end="2026-11-02", now=at("2026-12-10T08:45:00"))["period_summary"]
        self.assertEqual((empty["earnings"]["value"], empty["new_added"], empty["best_rank"], empty["paid_share"]), (None, None, None, None))
        self.assertEqual(len(data["snapshots"]), 5)
        self.assertEqual(data["status"]["freshness"], "fresh")
        self.assertEqual(data["status"]["category"], "high_quality")

    def test_periods_and_settings(self):
        today = "2026-12-10"
        self.assertEqual(vi.resolve_period("lifetime", None, None, today, "2026-11-29"), ("2026-11-29", today))
        self.assertEqual(vi.resolve_period("month", None, None, today, "2026-11-29"), ("2026-12-01", today))
        self.assertEqual(vi.resolve_period("custom", "2026-12-09", "2026-12-01", today, "2026-11-29"), ("2026-12-01", "2026-12-09"))
        for bad in [("custom", "kemarin", today), ("custom", "2024-01-01", today), ("forever", None, None)]:
            with self.assertRaises(ValueError):
                vi.resolve_period(*bad, today, "2026-11-29")
        for payload in [{"targets": {"earnings": [5, 4, 3]}}, {"targets": {"earnings": [1, 2]}}, {"targets": {"paid_share": [10, 50, 120]}},
                        {"usd_idr": "murah"}, {"page_limit": 0}, {"targets": {"earnings": ["a", 1, 2]}}, []]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                vi.save_settings(self.redis, payload)
        vi.save_settings(self.redis, {"targets": {"earnings": [2, 3.5, 6]}, "usd_idr": 16250})
        cfg = vi.load_config(self.redis)
        self.assertEqual((cfg["targets"]["earnings"], cfg["targets"]["requests"], cfg["usd_idr"]), ([2, 3.5, 6], [900, 1100, 1400], 16250))
        data = vi.report(self.redis, period="custom", start="2026-12-08", end="2026-12-08", now=at("2026-12-10T08:45:00"))
        self.assertEqual(data["targets"]["days"][0]["metrics"]["earnings"]["status"], "target")
        self.assertEqual(data["snapshots"], [])

    def test_spearman(self):
        self.assertEqual(vi.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertEqual(vi.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertEqual(vi.spearman([1, 1, 2, 3], [5, 6, 7, 8]), 0.949)
        self.assertIsNone(vi.spearman([1, 1, 1], [1, 2, 3]))


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from api import site
        cls.site = site

    def setUp(self):
        self.redis = FakeRedis()
        patcher = mock.patch.object(self.site, "redis", self.redis)
        patcher.start()
        self.addCleanup(patcher.stop)
        token = secrets.token_urlsafe(32)
        self.redis(["SET", "ucan:session", hashlib.sha256(token.encode()).hexdigest()])
        self.cookie = "ucan_owner=" + token

    def call(self, route, method="GET", body=b"", query="", **headers):
        env = {"HTTP_HOST": "ucanpakeai.com", "REQUEST_METHOD": method, "PATH_INFO": "/api/site",
               "QUERY_STRING": "route=" + route + ("&" + query if query else ""), "CONTENT_LENGTH": str(len(body)),
               "wsgi.input": BytesIO(body), "HTTP_ORIGIN": "https://ucanpakeai.com"}
        env.update(headers)
        result = {}

        def start(status, response_headers):
            result.update(code=int(status[:3]), headers=dict(response_headers))
        result["body"] = b"".join(self.site.app(env, start))
        return result

    def test_admin_voice_routes_require_owner(self):
        self.assertEqual(self.call("/admin/voice")["headers"]["Location"], "/admin")
        self.assertEqual(self.call("/admin/voice-data")["code"], 401)
        self.assertEqual(self.call("/admin/voice-sync", "POST")["code"], 401)
        self.assertEqual(self.call("/admin/voice-unknown", HTTP_COOKIE=self.cookie)["code"], 404)
        page = self.call("/admin/voice", HTTP_COOKIE=self.cookie)
        self.assertEqual(page["code"], 200)
        self.assertIn(b"Voice Intelligence", page["body"])
        self.assertEqual(self.call("/admin/voice-data", "POST", HTTP_COOKIE=self.cookie)["code"], 405)
        data = self.call("/admin/voice-data", query="period=7d", HTTP_COOKIE=self.cookie)
        self.assertEqual(data["code"], 200)
        self.assertEqual(json.loads(data["body"])["period"]["key"], "7d")
        self.assertEqual(self.call("/admin/voice-data", query="period=abad", HTTP_COOKIE=self.cookie)["code"], 400)

    def test_import_settings_and_sync_endpoints(self):
        csv_headers = dict(HTTP_COOKIE=self.cookie, CONTENT_TYPE="text/csv", HTTP_X_FILE_NAME="pendapatan%20des.csv")
        body = EARNINGS.encode()
        self.assertEqual(self.call("/admin/voice-import", "POST", body, HTTP_ORIGIN="https://evil.test", **{k: v for k, v in csv_headers.items()})["code"], 403)
        self.assertEqual(self.call("/admin/voice-import", "POST", body, HTTP_COOKIE=self.cookie, CONTENT_TYPE="text/plain")["code"], 415)
        dry = self.call("/admin/voice-import", "POST", body, query="dry=1", **csv_headers)
        self.assertEqual((dry["code"], json.loads(dry["body"])["inserted"]), (200, 6))
        self.assertNotIn(NS + "csv:earnings", self.redis.data)
        done = self.call("/admin/voice-import", "POST", body, **csv_headers)
        self.assertEqual(done["code"], 200)
        self.assertEqual(json.loads(self.redis(["LRANGE", NS + "imports", 0, 0])[0])["file"], "pendapatan des.csv")
        bad = self.call("/admin/voice-import", "POST", b"x,y\n", **csv_headers)
        self.assertEqual(bad["code"], 422)
        self.assertEqual(json.loads(self.redis(["LRANGE", NS + "imports", 0, 0])[0])["status"], "error")
        big = self.call("/admin/voice-import", "POST", b"", **dict(csv_headers, CONTENT_LENGTH=str(3 * 1024 * 1024)))
        self.assertEqual(big["code"], 413)

        settings = json.dumps({"targets": {"earnings": [3, 4, 6]}}).encode()
        saved = self.call("/admin/voice-settings", "POST", settings, HTTP_COOKIE=self.cookie, CONTENT_TYPE="application/json")
        self.assertEqual((saved["code"], json.loads(saved["body"])["targets"]["earnings"]), (200, [3, 4, 6]))
        wrong = self.call("/admin/voice-settings", "POST", b'{"page_limit": 900}', HTTP_COOKIE=self.cookie, CONTENT_TYPE="application/json")
        self.assertEqual(wrong["code"], 422)

        with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": ""}):
            first = self.call("/admin/voice-sync", "POST", HTTP_COOKIE=self.cookie)
            self.assertEqual((first["code"], json.loads(first["body"])["status"]), (200, "error"))
            self.assertEqual(self.call("/admin/voice-sync", "POST", HTTP_COOKIE=self.cookie)["code"], 429)

    def test_cron_endpoint_needs_secret(self):
        secret = secrets.token_urlsafe(32)
        with mock.patch.dict(os.environ, {"CRON_SECRET": "", "ELEVENLABS_API_KEY": ""}):
            self.assertEqual(self.call("/cron/voice", "POST")["code"], 503)
        with mock.patch.dict(os.environ, {"CRON_SECRET": secret, "ELEVENLABS_API_KEY": ""}):
            self.assertEqual(self.call("/cron/voice", "POST")["code"], 401)
            self.assertEqual(self.call("/cron/voice", "POST", HTTP_AUTHORIZATION="Bearer " + secret[:-1] + "x")["code"], 401)
            self.assertEqual(self.call("/cron/voice", "PUT", HTTP_AUTHORIZATION="Bearer " + secret)["code"], 405)
            failed = self.call("/cron/voice", "GET", HTTP_AUTHORIZATION="Bearer " + secret)
            self.assertEqual(failed["code"], 502)
            self.assertIn("ELEVENLABS_API_KEY", json.loads(failed["body"])["error"])
            api = Library()
            with mock.patch.object(vi, "api_get", lambda key, params, deadline, **_: api(params)), \
                    mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "k"}):
                ok = self.call("/cron/voice", "POST", HTTP_AUTHORIZATION="Bearer " + secret)
            self.assertEqual((ok["code"], json.loads(ok["body"])["status"]), (200, "ok"))


if __name__ == "__main__":
    unittest.main()
