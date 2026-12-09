"""Run with python backend/test_voice_phase2.py from the site directory."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from unittest import mock

import voice_intel as vi
import voice_market as vm
import voice_notify as vn
from test_voice_intel import EARNINGS, FakeRedis, Library, at
from voice_intel import NS, PRIMARY_ID

RIVAL = "voice000000000000009"  # rank 10 in the fake library
FAR = "voice000000000000200"


def collect(redis, api, when, **changes):
    for key, value in changes.items():
        setattr(api, key, value)
    return vi.collect(redis, "key", reason="manual", now=at(when), fetch=api)


class Watchlist(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.api = Library()

    def test_add_remove_and_validation(self):
        vi.update_watchlist(self.redis, "add", RIVAL, "Zephlyn", "pesaing utama")
        vi.update_watchlist(self.redis, "add", RIVAL, "Zephlyn baru")
        entries = vi.load_config(self.redis)["watchlist"]
        self.assertEqual([(w["id"], w["name"], w["notes"]) for w in entries], [(RIVAL, "Zephlyn baru", "")])
        for args, message in [(("add", "bad id"), "tidak valid"), (("add", PRIMARY_ID), "sudah selalu"),
                              (("pause", RIVAL), "tidak dikenal")]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, message):
                vi.update_watchlist(self.redis, *args)
        for i in range(30, 49):
            vi.update_watchlist(self.redis, "add", f"voice{i:015d}")
        with self.assertRaisesRegex(ValueError, "maksimal"):
            vi.update_watchlist(self.redis, "add", "voice000000000000099")
        vi.update_watchlist(self.redis, "remove", RIVAL)
        self.assertNotIn(RIVAL, vi.tracked_ids(vi.load_config(self.redis)))

    def test_collector_snapshots_watched_voices(self):
        vi.update_watchlist(self.redis, "add", RIVAL, "Zephlyn")
        vi.update_watchlist(self.redis, "add", FAR, "Jauh")
        vi.save_settings(self.redis, {"page_limit": 2})
        self.redis(["SET", NS + "top500:t", at("2026-12-10T07:00:00")])
        result = collect(self.redis, self.api, "2026-12-10T08:00:00")
        self.assertEqual((result["status"], result["tracked"]), ("ok", 3))
        self.assertIn("1 voice di luar jangkauan", result["error"])
        rival = vi.parse_snaps(self.redis(["HGETALL", f"{NS}snap:{RIVAL}:2026-12-10"]))
        far = vi.parse_snaps(self.redis(["HGETALL", f"{NS}snap:{FAR}:2026-12-10"]))
        self.assertEqual((rival[0]["rank"], far), (10, []))
        self.assertEqual(json.loads(self.redis(["GET", NS + "best:" + RIVAL]))["rank"], 10)


class Market(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.api = Library()

    def step(self, when, restart=False, fetch=None):
        return vm.market_step(self.redis, "key", now=at(when), fetch=fetch or self.api, budget=0, restart=restart)

    def scan(self, when):
        result = self.step(when, restart=True)
        while result["status"] == "continue":
            result = self.step(when)
        return result

    def test_scan_in_steps_then_compare(self):
        first = self.step("2026-12-09T23:40:00", restart=True)
        self.assertEqual((first["status"], first["next"]), ("continue", 1))
        self.assertEqual(self.step("2026-12-09T23:40:30")["status"], "continue")
        done = self.step("2026-12-09T23:41:00")
        self.assertEqual((done["status"], done["scanned"], done["pages"]), ("done", 250, 3))
        self.assertEqual(self.step("2026-12-09T23:50:00")["status"], "done")
        self.assertNotIn(NS + "mscan:rows", self.redis.data)
        stats = json.loads(self.redis.data[NS + "market:stats"]["2026-12-09"])
        self.assertEqual((stats["total"], stats["scanned"], stats["high_quality"], stats["compared_to"]), (250, 250, 250, None))
        self.assertEqual(stats["turnover"], {})

        self.api.position, self.api.added = 5, 4600
        self.scan("2026-12-10T23:40:00")
        self.assertIn(NS + "market:prev", self.redis.data)
        stats = json.loads(self.redis.data[NS + "market:stats"]["2026-12-10"])
        moves = json.loads(self.redis.data[NS + "market:moves"]["2026-12-10"])
        self.assertEqual(stats["turnover"]["top10"], 10.0)
        self.assertEqual(stats["compared_to"], at("2026-12-09T23:41:00"))
        self.assertEqual(moves["entered_top10"], [[PRIMARY_ID, "Ucan - Warm Indonesian Storyteller", 150, 5]])
        self.assertEqual([m[0] for m in moves["left_top10"]], ["voice000000000000004"])
        self.assertEqual(moves["gainers"][0][:1] + moves["gainers"][0][2:], [PRIMARY_ID, 150, 5])
        self.assertEqual(moves["losers"], [])

    def test_duplicates_errors_and_missing_key(self):
        pages = [{"voices": [self.api.record("voiceA00000000000000", "A"), self.api.record("voiceB00000000000000", "B")],
                  "has_more": True, "total_count": 3},
                 {"voices": [self.api.record("voiceB00000000000000", "B"), self.api.record("voiceC00000000000000", "C")],
                  "has_more": False}]
        done = self.scan_with(lambda params: pages[params["page"]])
        self.assertEqual((done["scanned"], done["duplicates"]), (3, 1))
        self.assertEqual(vm.market_step(self.redis, "", now=at("2026-12-10T10:00:00"))["status"], "error")

        def broken(params):
            if params["page"] == 1:
                raise vi.SyncError("ElevenLabs mengembalikan HTTP 500.")
            return self.api(params)
        self.assertEqual(self.step("2026-12-11T23:40:00", restart=True, fetch=broken)["status"], "continue")
        failed = self.step("2026-12-11T23:40:30", fetch=broken)
        self.assertEqual((failed["status"], failed["next"]), ("error", 1))
        # A new "start" while a scan is still running picks it up instead of starting over.
        resumed = self.step("2026-12-11T23:41:00", restart=True)
        self.assertEqual((resumed["status"], resumed["next"]), ("continue", 2))
        self.assertEqual(self.step("2026-12-11T23:41:30")["status"], "done")
        early = self.step("2026-12-12T08:00:00", restart=True)
        self.assertEqual(early["status"], "done")  # last scan finished under 20 hours ago
        stale = self.step("2026-12-12T23:40:00")
        self.assertEqual(stale["status"], "done")
        self.assertEqual(self.step("2026-12-12T23:40:00", restart=True)["next"], 1)

    def scan_with(self, fetch):
        result = vm.market_step(self.redis, "key", now=at("2026-12-09T23:40:00"), fetch=fetch, budget=0, restart=True)
        while result["status"] == "continue":
            result = vm.market_step(self.redis, "key", now=at("2026-12-09T23:40:00"), fetch=fetch, budget=0)
        return result

    def test_leaderboard_modes_filters_pages_and_csv(self):
        self.assertEqual(vm.leaderboard_page(self.redis, {})["scope"], "none")
        collect(self.redis, self.api, "2026-12-09T20:00:00")
        self.assertEqual(vm.leaderboard_page(self.redis, {}, now=at("2026-12-09T20:05:00"))["scope"], "top500")
        self.scan("2026-12-09T23:40:00")
        self.api.position, self.api.added = 5, 4600
        self.scan("2026-12-10T23:40:00")
        now = at("2026-12-10T23:45:00")
        page = vm.leaderboard_page(self.redis, {"per": "50", "page": "2"}, now=now)
        self.assertEqual((page["scope"], page["count"], page["pages"], page["page"]), ("full", 250, 5, 2))
        self.assertEqual([r["rank"] for r in page["rows"]][:2], [51, 52])
        self.assertEqual(page["latest_stats"]["turnover"]["top10"], 10.0)
        self.assertEqual(page["moves"]["entered_top10"][0][0], PRIMARY_ID)
        self.assertIn(PRIMARY_ID, page["watchlist"])

        def first(mode, **extra):
            return vm.leaderboard(self.redis, {"mode": mode, **extra}, now=now)[1]
        self.assertEqual(first("added")[0]["id"], PRIMARY_ID)
        self.assertEqual((first("growth_added")[0]["id"], first("growth_added")[0]["added_change"]), (PRIMARY_ID, 100))
        self.assertEqual((first("gainers")[0]["id"], first("gainers")[0]["rank_change"]), (PRIMARY_ID, 145))
        self.assertEqual(first("losers"), [])
        self.assertEqual([r["id"] for r in first("trending", q="ucan")], [PRIMARY_ID])
        self.assertEqual(len(first("trending", category="high_quality", lang="id")), 250)
        self.assertEqual(first("trending", lang="en"), [])
        age = (now - 1796306587) / 86400
        self.assertEqual(len(first("new")), 250 if age <= 30 else 0)
        with self.assertRaises(ValueError):
            vm.leaderboard(self.redis, {"mode": "acak"})
        with self.assertRaises(ValueError):
            vm.leaderboard(self.redis, {"age": "lama"})
        lines = vm.leaderboard_csv(self.redis, {"mode": "gainers"}, now=now).decode("utf-8-sig").splitlines()
        self.assertTrue(lines[0].startswith("rank,id,name"))
        self.assertEqual(len(lines), 2)

    def test_search_and_competitors(self):
        records = [self.api.record(RIVAL, "Zephlyn - Bright"), self.api.record("voiceX00000000000000", "Zephlyn Two")]
        calls = []

        def fetch(params):
            calls.append(params)
            return {"voices": records, "has_more": False}
        vi.update_watchlist(self.redis, "add", RIVAL, "Zephlyn")
        collect(self.redis, self.api, "2026-12-09T09:00:00")
        found = vm.search(self.redis, "key", " zephlyn ", fetch=fetch)
        self.assertEqual(calls[0], {"search": "zephlyn", "language": "id", "page_size": 30})
        self.assertEqual([(r["id"], r["rank"], r["watched"]) for r in found["results"]],
                         [(RIVAL, 10, True), ("voiceX00000000000000", None, False)])
        for query, key in [("z", "key"), ("zephlyn", "")]:
            with self.assertRaises(ValueError):
                vm.search(self.redis, key, query, fetch=fetch)
        collect(self.redis, self.api, "2026-12-10T09:00:00", position=90)
        data = vm.competitors(self.redis, period="7d", now=at("2026-12-10T09:10:00"))
        ucan, rival = data["voices"]
        self.assertEqual((ucan["primary"], ucan["rank"], ucan["rank_change_24h"], ucan["best_rank"]), (True, 90, 60, 90))
        self.assertEqual((rival["name"], rival["rank"], rival["rank_change_24h"], rival["new_24h"]), ("Voice", 10, 0, 0))
        self.assertEqual([d["date"] for d in rival["daily"]], ["2026-12-09", "2026-12-10"])
        self.assertEqual(len(rival["snaps"]), 2)


class Money(unittest.TestCase):
    def test_forecast_methods(self):
        days = [(f"2026-12-0{i}", float(v)) for i, v in enumerate([2, 4, 6, 8, 10], 1)]
        result = vi.forecast(days, "2026-12-10", 30.0, [{"name": "Baseline", "daily": 3.67}])
        methods = {m["key"]: m for m in result["methods"]}
        self.assertEqual((methods["avg3"]["rate"], methods["avg7"]["rate"], methods["avg7"]["days_used"]), (8, 6, 5))
        self.assertAlmostEqual(methods["ema"]["rate"], 5.8984375)
        self.assertAlmostEqual(methods["linear"]["rate"], 12)
        self.assertAlmostEqual(methods["linear"]["horizons"]["7d"]["value"], 126)
        self.assertAlmostEqual(methods["scenario0"]["horizons"]["7d"]["value"], 25.69)
        self.assertAlmostEqual(methods["avg3"]["horizons"]["month"]["value"], 8 * 22)
        self.assertAlmostEqual(methods["avg3"]["horizons"]["30d"]["cumulative"], 30 + 240)
        self.assertEqual({h["key"]: h["days"] for h in result["horizons"]}["month"], 22)
        self.assertEqual(len(methods["linear"]["next30"]), 30)
        short = {m["key"] for m in vi.forecast(days[:4], "2026-12-10", 0, [])["methods"]}
        self.assertEqual(short, {"avg3", "avg7", "avg14", "avg30", "ema"})
        self.assertEqual(vi.forecast(days[:2], "2026-12-10", 0, [])["methods"], [])
        falling = vi.forecast([(f"d{i}", v) for i, v in enumerate([10, 8, 6, 4, 2])], "2026-12-10", 0, [])
        self.assertEqual(min(next(m for m in falling["methods"] if m["key"] == "linear")["next30"]), 0)

    def test_payout_validation_storage_import_and_summary(self):
        redis = FakeRedis()
        for data, message in [({}, "wajib"), ({"initiated_date": "2026-12-01"}, "gross"),
                              ({"initiated_date": "2026-12-01", "gross_amount": 10, "bank_name": "BCA 1234567890"}, "rekening"),
                              ({"initiated_date": "2026-12-01", "gross_amount": 10, "status": "lost"}, "Status"),
                              ({"initiated_date": "2026-12-01", "gross_amount": 10, "net_amount": 11}, "Net"),
                              ({"initiated_date": "31/02/2026", "gross_amount": 10}, "DD/MM/YYYY"),
                              ({"initiated_date": "2026-12-01", "gross_amount": 10, "payout_id": "a b"}, "ID")]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                vi.clean_payout(data)
        old, payout = vi.save_payout(redis, {"payout_id": "po_1", "initiated_date": "2026-12-01", "gross_amount": "20",
                                             "tax_withheld": "2", "transfer_fee": "0.5", "bank_name": "BCA"})
        self.assertEqual((old, payout["net_amount"], payout["status"], payout["currency"]), (None, 17.5, "pending", "USD"))
        old, payout = vi.save_payout(redis, dict(payout, status="paid", received_date="2026-12-08"))
        self.assertEqual(old, "pending")
        csv_text = ("payout_id,initiated_date,received_date,gross_amount,net_amount,status\n"
                    "po_1,2026-12-01,2026-12-08,20,17.5,paid\npo_2,2026-12-05,,30,30,in_transit\n")
        preview = vi.import_payouts(redis, csv_text.encode(), dry=True)
        self.assertEqual((preview["inserted"], preview["status_changes"]), (1, []))
        self.assertIsNone(redis(["HGET", NS + "payouts", "po_2"]))
        vi.import_payouts(redis, csv_text.encode(), dry=False)
        changed = vi.import_payouts(redis, csv_text.replace("in_transit", "paid").replace(",,30", ",2026-12-09,30").encode(), dry=False)
        self.assertEqual([(c["payout_id"], c["old"], c["new"]) for c in changed["status_changes"]], [("po_2", "in_transit", "paid")])
        with self.assertRaisesRegex(vi.ImportProblem, "kolom"):
            vi.import_payouts(redis, b"id,amount\n1,2\n", dry=True)
        with self.assertRaisesRegex(vi.ImportProblem, "Baris 4"):
            vi.import_payouts(redis, (csv_text + "po_3,kemarin,,5,5,paid\n").encode(), dry=True)
        payouts = [json.loads(v) for v in redis.data[NS + "payouts"].values()]
        summary = vi.payout_summary(payouts, "2026-12-10")
        self.assertEqual((summary["paid"], summary["total_gross"], summary["total_net"], summary["pending"]), (2, 50, 47.5, 0))
        self.assertEqual((summary["processing_days"], summary["days_since_last"]), (5.5, 1))
        self.assertTrue(vi.delete_payout(redis, "po_2"))

    def test_payout_csv_saved_from_excel(self):
        redis = FakeRedis()
        excel = ("payout_id;initiated_date;expected_arrival_date;received_date;gross_amount;tax_withheld;transfer_fee;"
                 "net_amount;currency;bank_name;status;notes\r\n"
                 "1;07/12/2026;11/12/2026;-;976,693.17;0;0;976,693.17;IDR;BNI;Pending;\r\n"
                 "2;1/12/2026;-;8/12/2026;1.650.000,50;-;6.500;;IDR;BCA;Paid;\r\n"
                 ";;;;;;;;;;;\r\n").encode("cp1252")
        preview = vi.import_payouts(redis, excel, dry=True)
        self.assertEqual((preview["rows"], preview["inserted"]), (2, 2))
        vi.import_payouts(redis, excel, dry=False)
        first, second = (json.loads(redis(["HGET", NS + "payouts", i])) for i in ("1", "2"))
        self.assertEqual((first["initiated_date"], first["expected_arrival_date"], first["received_date"], first["status"]),
                         ("2026-12-07", "2026-12-11", None, "pending"))
        self.assertEqual((first["gross_amount"], second["gross_amount"], second["transfer_fee"], second["net_amount"]),
                         (976693.17, 1650000.5, 6500, 1643500.5))
        for raw, value in [("1.250", 1250), ("1,250", 1250), ("18,40", 18.4), ("25.5", 25.5), ("Rp 976.693", 976693)]:
            self.assertEqual(vi.parse_amount(raw), value)
        summary = vi.payout_summary([first, second, dict(first, payout_id="3", currency="EUR")], "2026-12-10", 16500)
        self.assertAlmostEqual(summary["pending"], 976693.17 / 16500)
        self.assertAlmostEqual(summary["total_net"], 1643500.5 / 16500)
        self.assertEqual((summary["unconverted"], summary["by_currency"]["IDR"]["pending"]), (["EUR"], 976693.17))
        self.assertFalse(vi.delete_payout(redis, "po_2"))

    def test_report_carries_phase_two_data(self):
        redis = FakeRedis()
        vi.import_export(redis, "e.csv", EARNINGS.encode(), dry=False, now=at("2026-12-10T08:00:00"))
        vi.save_payout(redis, {"payout_id": "po_1", "initiated_date": "2026-12-01", "gross_amount": 9, "status": "in_transit"})
        vi.update_watchlist(redis, "add", RIVAL, "Zephlyn")
        redis(["SET", NS + "notif:count", 3])
        redis(["SET", NS + "notif:read_count", 2])
        data = vi.report(redis, period="7d", now=at("2026-12-10T09:00:00"))
        self.assertEqual((data["forecast"]["observations"], data["forecast"]["base"]), (2, 9.45))
        self.assertEqual([m["key"] for m in data["forecast"]["methods"]][:1], ["scenario0"])
        self.assertEqual((data["payout_summary"]["pending"], data["watchlist"][0]["id"], data["notifications"]["unread"]),
                         (9, RIVAL, 1))


class Notifications(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.api = Library()
        self.sent = []
        patcher = mock.patch.object(vn, "send_telegram", side_effect=lambda text: self.sent.append(text) or "sent")
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_at(self, when, **changes):
        entry = collect(self.redis, self.api, when, **changes)
        return [n["type"] for n in vn.after_collect(self.redis, entry)]

    def test_rank_thresholds_moves_and_milestones(self):
        self.assertEqual(self.run_at("2026-12-09T05:00:00", position=150, added=4400), [])
        self.assertEqual(self.run_at("2026-12-10T05:00:00", position=90, added=4510), ["top100", "rank_move", "added_milestone"])
        self.assertEqual(self.run_at("2026-12-10T05:30:00", position=40), ["top50"])
        self.assertEqual(self.run_at("2026-12-10T06:00:00", position=8), ["top10"])
        self.assertEqual(self.run_at("2026-12-10T06:30:00", position=15), ["exit_top10"])
        state = json.loads(self.redis.data[NS + "notif:state"])
        self.assertEqual((state["added_milestone"], state["flags"]["top10"]), (4500, False))
        self.assertEqual(len(self.sent), 6)
        self.assertTrue(self.sent[0].startswith("Ucan masuk top 100!"))

    def test_competitor_move_cooldown_failures_and_summaries(self):
        vi.update_watchlist(self.redis, "add", "voice000000000000199", "Rival")
        self.run_at("2026-12-09T05:00:00")
        self.redis.data[f"{NS}snap:voice000000000000199:2026-12-09"] = {
            str(at("2026-12-09T06:00:00")): json.dumps({"t": at("2026-12-09T06:00:00"), "rank": 260})}
        self.assertIn("competitor_move", self.run_at("2026-12-10T06:00:00"))
        self.assertNotIn("competitor_move", self.run_at("2026-12-10T06:30:00"))
        failed = {"status": "error", "t": at("2026-12-10T06:40:00"), "error": "HTTP 500"}
        self.assertEqual(vn.after_collect(self.redis, failed), [])
        self.assertEqual([n["type"] for n in vn.after_collect(self.redis, dict(failed, t=at("2026-12-10T06:45:00")))],
                         ["sync_failed"])
        self.assertEqual(vn.after_collect(self.redis, dict(failed, t=at("2026-12-10T06:50:00"))), [])
        types = self.run_at("2026-12-14T07:30:00")
        self.assertEqual(types[-2:], ["daily_summary", "weekly_summary"])
        self.assertNotIn("daily_summary", self.run_at("2026-12-14T08:00:00"))
        self.assertEqual(vn.after_collect(self.redis, {"status": "skipped"}), [])

    def test_disabled_rules_import_payout_overview_and_test(self):
        vi.save_settings(self.redis, {"notifications": {"rules": {"top100": {"enabled": False}}}})
        self.run_at("2026-12-09T05:00:00")
        self.assertEqual(self.run_at("2026-12-09T05:30:00", position=90), [])
        drop = "Time,voice_id,voice_name,usage_category,request_source,Earnings\n" + "".join(
            f'"2026-12-0{d}T00:00:00+0700","{PRIMARY_ID}","Ucan","Paid-tier workspace","Website","{v}"\n'
            for d, v in [(1, 5), (2, 5), (3, 5), (4, 1), (5, 4.5)])
        summary = vi.import_export(self.redis, "drop.csv", drop.encode(), dry=False)
        made = vn.after_import(self.redis, summary, now=at("2026-12-09T10:00:00"))
        # 12-05 is the last day of the export, so it is still partial and gets no notification.
        self.assertEqual([n["title"] for n in made],
                         ["Target pendapatan 1 Des 2026 tercapai", "Target pendapatan 2 Des 2026 tercapai",
                          "Target pendapatan 3 Des 2026 tercapai", "Pendapatan 4 Des 2026 turun tajam"])
        self.assertEqual(made[0]["message"], "$5,00 dari target $4,00.")
        self.assertEqual(vn.dollars(12345.6), "$12.345,60")
        self.assertEqual(vn.after_import(self.redis, summary, now=at("2026-12-09T11:00:00")), [])
        old, payout = vi.save_payout(self.redis, {"payout_id": "po", "initiated_date": "2026-12-01", "gross_amount": 5})
        self.assertIsNone(vn.payout_changed(self.redis, old, payout))
        old, payout = vi.save_payout(self.redis, dict(payout, status="paid"))
        self.assertEqual(vn.payout_changed(self.redis, old, payout)["type"], "payout_status")
        view = vn.overview(self.redis)
        self.assertEqual((view["unread"], view["telegram"]), (len(view["items"]), False))
        vn.mark_read(self.redis)
        self.assertEqual(vn.overview(self.redis)["unread"], 0)
        self.assertEqual(vn.send_test(self.redis, now=at("2027-01-01T00:00:00"))["type"], "test")
        self.assertEqual(vn.overview(self.redis)["unread"], 1)
        for bad in [{"notifications": {"rules": {"nope": {}}}}, {"notifications": {"cooldown_minutes": -1}},
                    {"notifications": {"rules": {"rank_move": {"threshold": 0}}}}, {"scenarios": []},
                    {"scenarios": [{"name": "", "daily": 1}]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                vi.save_settings(self.redis, bad)

    def test_telegram_uses_environment(self):
        mock.patch.stopall()
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}):
            self.assertEqual(vn.send_telegram("halo"), "in-app")
            self.assertFalse(vn.telegram_configured())
        calls = []

        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, *args):
                return b'{"ok": true}'
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:abc", "TELEGRAM_CHAT_ID": "42"}), \
                mock.patch.object(vn, "urlopen", side_effect=lambda request, timeout: calls.append(request) or Reply()):
            self.assertEqual(vn.send_telegram("halo"), "sent")
        self.assertEqual(calls[0].full_url, "https://api.telegram.org/bot123:abc/sendMessage")
        self.assertIn(b"chat_id=42", calls[0].data)


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from api import site
        cls.site = site

    def setUp(self):
        self.redis = FakeRedis()
        for patcher in (mock.patch.object(self.site, "redis", self.redis),
                        mock.patch.object(vn, "send_telegram", return_value="in-app")):
            patcher.start()
            self.addCleanup(patcher.stop)
        token = secrets.token_urlsafe(32)
        self.redis(["SET", "ucan:session", hashlib.sha256(token.encode()).hexdigest()])
        self.cookie = "ucan_owner=" + token

    def call(self, route, method="GET", body=b"", query="", **headers):
        from io import BytesIO
        env = {"HTTP_HOST": "ucanpakeai.com", "REQUEST_METHOD": method, "PATH_INFO": "/api/site",
               "QUERY_STRING": "route=" + route + ("&" + query if query else ""), "CONTENT_LENGTH": str(len(body)),
               "wsgi.input": BytesIO(body), "HTTP_ORIGIN": "https://ucanpakeai.com", "HTTP_COOKIE": self.cookie}
        env.update(headers)
        result = {}

        def start(status, response_headers):
            result.update(code=int(status[:3]), headers=dict(response_headers))
        result["body"] = b"".join(self.site.app(env, start))
        return result

    def post(self, route, payload, **headers):
        return self.call(route, "POST", json.dumps(payload).encode(), CONTENT_TYPE="application/json", **headers)

    def test_new_routes_auth_and_flows(self):
        for route in ("/admin/voice-competitors", "/admin/voice-market", "/admin/voice-search", "/admin/voice-notifications"):
            self.assertEqual(self.call(route, HTTP_COOKIE="")["code"], 401)
        self.assertEqual(self.call("/admin/voice-market")["code"], 200)
        self.assertEqual(self.call("/admin/voice-market", query="mode=acak")["code"], 400)
        csv_reply = self.call("/admin/voice-market", query="format=csv")
        self.assertEqual((csv_reply["code"], csv_reply["headers"]["Content-Type"]), (200, "text/csv; charset=utf-8"))
        self.assertIn("attachment", csv_reply["headers"]["Content-Disposition"])
        with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": ""}):
            self.assertEqual(self.call("/admin/voice-search", query="q=zephlyn")["code"], 400)
        self.assertEqual(self.post("/admin/voice-watchlist", {"action": "add", "id": RIVAL, "name": "Zephlyn"},
                                   HTTP_ORIGIN="https://evil.test")["code"], 403)
        added = self.post("/admin/voice-watchlist", {"action": "add", "id": RIVAL, "name": "Zephlyn"})
        self.assertEqual(json.loads(added["body"])["watchlist"][0]["id"], RIVAL)
        self.assertEqual(self.post("/admin/voice-watchlist", {"action": "add", "id": "x"})["code"], 422)
        self.assertEqual(json.loads(self.call("/admin/voice-competitors", query="period=7d")["body"])["voices"][1]["id"], RIVAL)
        saved = self.post("/admin/voice-payout", {"payout": {"payout_id": "po", "initiated_date": "2026-12-01", "gross_amount": 3}})
        self.assertEqual(json.loads(saved["body"])["payout"]["net_amount"], 3)
        moved = self.post("/admin/voice-payout", {"payout": {"payout_id": "po", "initiated_date": "2026-12-01",
                                                             "gross_amount": 3, "status": "paid"}})
        self.assertTrue(json.loads(moved["body"])["notified"])
        self.assertTrue(json.loads(self.post("/admin/voice-payout", {"action": "delete", "payout_id": "po"})["body"])["deleted"])
        csv_body = b"payout_id,initiated_date,gross_amount,status\npo9,2026-12-02,7,pending\n"
        imported = self.call("/admin/voice-payout-import", "POST", csv_body, query="dry=1", CONTENT_TYPE="text/csv")
        self.assertEqual(json.loads(imported["body"])["inserted"], 1)
        self.assertEqual(self.call("/admin/voice-payout-import", "POST", b"a\n1\n", CONTENT_TYPE="text/csv")["code"], 422)
        notes = json.loads(self.call("/admin/voice-notifications")["body"])
        self.assertEqual((notes["unread"], notes["items"][0]["type"]), (1, "payout_status"))
        self.assertEqual(json.loads(self.post("/admin/voice-notifications", {"action": "read"})["body"])["unread"], 0)
        self.assertEqual(json.loads(self.post("/admin/voice-notifications", {"action": "test"})["body"])["unread"], 1)
        changed = self.post("/admin/voice-notifications", {"action": "settings", "notifications": {"cooldown_minutes": 30}})
        self.assertEqual(json.loads(changed["body"])["cooldown_minutes"], 30)
        self.assertEqual(self.post("/admin/voice-notifications", {"action": "hapus"})["code"], 422)
        scenarios = self.post("/admin/voice-settings", {"scenarios": [{"name": "Santai", "daily": 2.5}]})
        self.assertEqual(json.loads(scenarios["body"])["scenarios"], [{"name": "Santai", "daily": 2.5}])

    def test_market_cron(self):
        secret = secrets.token_urlsafe(32)
        api = Library()
        with mock.patch.dict(os.environ, {"CRON_SECRET": secret, "ELEVENLABS_API_KEY": "k"}), \
                mock.patch.object(vi, "api_get", lambda key, params, deadline, **_: api(params)), \
                mock.patch.object(vm, "api_get", lambda key, params, deadline, **_: api(params)):
            self.assertEqual(self.call("/cron/market", "POST", HTTP_COOKIE="")["code"], 401)
            with mock.patch.object(vm, "market_step", wraps=vm.market_step) as spy:
                done = self.call("/cron/market", "POST", query="start=1&budget=22", HTTP_AUTHORIZATION="Bearer " + secret)
            self.assertEqual(spy.call_args.kwargs["budget"], 22)
            self.assertEqual((done["code"], json.loads(done["body"])["status"]), (200, "done"))
            again = self.call("/cron/market", "POST", HTTP_AUTHORIZATION="Bearer " + secret)
            self.assertEqual(json.loads(again["body"])["status"], "done")
            voice = self.call("/cron/voice", "POST", HTTP_AUTHORIZATION="Bearer " + secret)
            self.assertEqual(json.loads(voice["body"])["status"], "ok")
        self.assertIn(NS + "notif:state", self.redis.data)


if __name__ == "__main__":
    unittest.main()
