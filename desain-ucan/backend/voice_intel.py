"""Voice Intelligence: Voice Library snapshots, ElevenLabs earnings exports and daily targets.

Everything lives in the admin's private Redis (Upstash REST). Each function takes a `redis`
callable shaped like api.site.redis, so tests can pass an in-memory store instead.
"""
import csv
import hashlib
import io
import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

WIB = timezone(timedelta(hours=7))
NS = "ucan:vi:"
API = "https://api.elevenlabs.io/v1/shared-voices"
SLOT = 1800
PRIMARY_ID = "9xbpr4eAs6X2XRr5hfZ3"
CSV_METRICS = {"Earnings": "earnings", "Characters": "characters", "Requests": "requests"}
CSV_HEADER = ["Time", "voice_id", "voice_name", "usage_category", "request_source"]
TARGET_METRICS = ("earnings", "characters", "paid_characters", "requests", "added_users", "paid_share")
SUMMABLE = ("earnings", "characters", "paid_characters", "requests", "added_users")
DEFAULTS = {
    "voices": [{"id": PRIMARY_ID, "name": "Ucan - Warm Indonesian Storyteller",
                "published_at": "2026-11-29T17:00:00+07:00", "primary": True}],
    "language": "id",
    "page_limit": 30,
    "usd_idr": 16500,
    "targets": {"earnings": [3, 4, 5], "characters": [400000, 500000, 650000],
                "paid_characters": [70000, 90000, 110000], "requests": [900, 1100, 1400],
                "added_users": [100, 150, 200], "paid_share": [15, 18, 20]},
    "watchlist": [],
    "scenarios": [{"name": "Bearish", "daily": 2}, {"name": "Conservative", "daily": 3},
                  {"name": "Baseline", "daily": 3.67}, {"name": "Recovery", "daily": 5},
                  {"name": "Trending Comeback", "daily": 8}],
    "notifications": {
        "cooldown_minutes": 60,
        "rules": {"top100": {"enabled": True}, "top50": {"enabled": True}, "top10": {"enabled": True},
                  "top6": {"enabled": True}, "exit_top10": {"enabled": True},
                  "rank_move": {"enabled": True, "threshold": 50},
                  "added_milestone": {"enabled": True, "threshold": 500},
                  "chars_milestone": {"enabled": True, "threshold": 1000000},
                  "revenue_target": {"enabled": True}, "revenue_drop": {"enabled": True, "threshold": 40},
                  "payout_status": {"enabled": True}, "sync_failed": {"enabled": True, "threshold": 2},
                  "competitor_move": {"enabled": True, "threshold": 50},
                  "daily_summary": {"enabled": True}, "weekly_summary": {"enabled": True}},
    },
}
WATCHLIST_MAX = 20
VOICE_ID = re.compile(r"[A-Za-z0-9]{10,40}")
WIDE_PAGES = 5
WIDE_EVERY = 6 * 3600
# PRD §2.2: the first reading taken through the API, kept as the opening historical observation.
SEED = {"t": int(datetime(2026, 12, 9, 14, 39, 18, tzinfo=WIB).timestamp()), "rank": 281, "total": 7359,
        "added": 4434, "c7": 6549427, "c1y": 9334881, "scanned": None, "flag": "seed"}
MAX_CSV_BYTES = 2 * 1024 * 1024
MAX_RANGE_DAYS = 400
RAW_RANGE_DAYS = 45


class SyncError(Exception):
    pass


class ImportProblem(ValueError):
    pass


# ---------- time helpers ----------

def wib_day(ts):
    return datetime.fromtimestamp(ts, WIB).date().isoformat()


def day_start(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=WIB).timestamp())


def shift(day, days):
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def span(start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def pairs(flat):
    flat = flat or []
    return zip(flat[::2], flat[1::2])


# ---------- configuration ----------

def load_config(redis):
    cfg = json.loads(json.dumps(DEFAULTS))
    stored = redis(["GET", NS + "config"])
    if stored:
        data = json.loads(stored)
        cfg.update({k: v for k, v in data.items() if k in cfg and k not in ("targets", "notifications")})
        cfg["targets"].update({k: v for k, v in data.get("targets", {}).items() if k in TARGET_METRICS})
        notify = data.get("notifications") or {}
        if "cooldown_minutes" in notify:
            cfg["notifications"]["cooldown_minutes"] = notify["cooldown_minutes"]
        for rule, values in (notify.get("rules") or {}).items():
            if rule in cfg["notifications"]["rules"]:
                cfg["notifications"]["rules"][rule].update(values)
    return cfg


def tracked_ids(cfg):
    return [primary(cfg)["id"]] + [w["id"] for w in cfg["watchlist"] if w["id"] != primary(cfg)["id"]]


def update_watchlist(redis, action, identity, name="", notes=""):
    cfg = load_config(redis)
    identity = str(identity or "").strip()
    if not VOICE_ID.fullmatch(identity):
        raise ValueError("Voice ID tidak valid.")
    entries = [w for w in cfg["watchlist"] if w["id"] != identity]
    if action == "add":
        if identity == primary(cfg)["id"]:
            raise ValueError("Voice utama sudah selalu dipantau.")
        if len(entries) >= WATCHLIST_MAX:
            raise ValueError(f"Watchlist maksimal {WATCHLIST_MAX} voice.")
        entries.append({"id": identity, "name": str(name or identity).strip()[:80], "added_at": int(time.time()),
                        "notes": str(notes or "").strip()[:200]})
    elif action != "remove":
        raise ValueError("Aksi watchlist tidak dikenal.")
    cfg["watchlist"] = entries
    redis(["SET", NS + "config", json.dumps(cfg)])
    return entries


def primary(cfg):
    return next(v for v in cfg["voices"] if v.get("primary"))


def save_settings(redis, payload):
    if not isinstance(payload, dict):
        raise ValueError("Format pengaturan tidak dikenal.")
    cfg = load_config(redis)
    for metric, values in (payload.get("targets") or {}).items():
        if metric not in TARGET_METRICS or not isinstance(values, list) or len(values) != 3:
            raise ValueError("Isi minimum, target, dan stretch untuk setiap metrik.")
        try:
            numbers = [float(v) for v in values]
        except (TypeError, ValueError):
            raise ValueError("Target harus berupa angka.") from None
        if not all(math.isfinite(n) and n >= 0 for n in numbers) or not numbers[0] <= numbers[1] <= numbers[2]:
            raise ValueError("Urutan target harus minimum ≤ target ≤ stretch dan tidak negatif.")
        if metric == "paid_share" and numbers[2] > 100:
            raise ValueError("Paid character share maksimal 100%.")
        cfg["targets"][metric] = [int(n) if n.is_integer() else n for n in numbers]
    if "usd_idr" in payload:
        try:
            rate = float(payload["usd_idr"])
        except (TypeError, ValueError):
            raise ValueError("Kurs USD/IDR harus berupa angka.") from None
        if not 1000 <= rate <= 100000:
            raise ValueError("Kurs USD/IDR di luar rentang wajar.")
        cfg["usd_idr"] = rate
    if "page_limit" in payload:
        if not isinstance(payload["page_limit"], int) or not 1 <= payload["page_limit"] <= 80:
            raise ValueError("Batas halaman pemindaian antara 1 dan 80.")
        cfg["page_limit"] = payload["page_limit"]
    if "scenarios" in payload:
        scenarios = payload["scenarios"]
        if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 8:
            raise ValueError("Isi 1 sampai 8 skenario.")
        cleaned = []
        for item in scenarios:
            name = str((item or {}).get("name", "")).strip()[:40] if isinstance(item, dict) else ""
            try:
                daily = float(item.get("daily"))
            except (AttributeError, TypeError, ValueError):
                raise ValueError("Pendapatan harian skenario harus angka.") from None
            if not name or not math.isfinite(daily) or not 0 <= daily <= 100000:
                raise ValueError("Setiap skenario butuh nama dan pendapatan harian 0–100.000.")
            cleaned.append({"name": name, "daily": int(daily) if daily.is_integer() else daily})
        cfg["scenarios"] = cleaned
    if "notifications" in payload:
        notify = payload["notifications"]
        if not isinstance(notify, dict):
            raise ValueError("Format notifikasi tidak dikenal.")
        if "cooldown_minutes" in notify:
            cooldown = notify["cooldown_minutes"]
            if not isinstance(cooldown, int) or not 0 <= cooldown <= 1440:
                raise ValueError("Jeda notifikasi antara 0 dan 1.440 menit.")
            cfg["notifications"]["cooldown_minutes"] = cooldown
        for rule, values in (notify.get("rules") or {}).items():
            current = cfg["notifications"]["rules"].get(rule)
            if current is None or not isinstance(values, dict):
                raise ValueError("Aturan notifikasi tidak dikenal.")
            if "enabled" in values:
                current["enabled"] = bool(values["enabled"])
            if "threshold" in values and "threshold" in current:
                try:
                    threshold = float(values["threshold"])
                except (TypeError, ValueError):
                    raise ValueError("Ambang notifikasi harus angka.") from None
                if not math.isfinite(threshold) or threshold <= 0 or threshold > 1e12:
                    raise ValueError("Ambang notifikasi harus lebih dari nol.")
                current["threshold"] = int(threshold) if threshold.is_integer() else threshold
    redis(["SET", NS + "config", json.dumps(cfg)])
    return cfg


# ---------- ElevenLabs Voice Library ----------

def api_get(key, params, deadline, timeout=10):
    request = Request(API + "?" + urlencode(params), headers={"xi-api-key": key, "Accept": "application/json"})
    for attempt in range(4):
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            if exc.code in (401, 403):
                raise SyncError(f"Akses Voice Library ditolak (HTTP {exc.code}). Periksa API key.") from None
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise SyncError(f"ElevenLabs mengembalikan HTTP {exc.code}.") from None
            wait = exc.headers.get("Retry-After", "")
            delay = max(2 ** attempt, int(wait) if wait.isdigit() else 0)
        except (URLError, TimeoutError, ValueError):
            if attempt == 3:
                raise SyncError("Koneksi ke ElevenLabs gagal.") from None
            delay = 2 ** attempt
        if time.monotonic() + delay > deadline:
            raise SyncError("Waktu sinkronisasi habis saat menunggu ElevenLabs.")
        time.sleep(delay)


def voice_meta(record):
    keep = ("voice_id", "name", "category", "language", "locale", "date_unix", "cloned_by_count",
            "usage_character_count_7d", "usage_character_count_1y", "play_api_usage_character_count_1y",
            "free_users_allowed", "featured", "rate", "notice_period", "gender", "age", "accent",
            "use_case", "descriptive")
    meta = {k: record.get(k) for k in keep}
    meta["verified_languages"] = [
        {k: v.get(k) for k in ("language", "model_id", "accent", "locale")}
        for v in record.get("verified_languages") or [] if isinstance(v, dict)]
    return meta


def compact_row(record):
    """One voice in a market list: [id, name, added, c7, c1y, published, category, languages, free]."""
    languages = sorted({v.get("language") for v in record.get("verified_languages") or []
                        if isinstance(v, dict) and v.get("language")})
    return [record["voice_id"], (record.get("name") or "")[:80], record.get("cloned_by_count"),
            record.get("usage_character_count_7d"), record.get("usage_character_count_1y"), record.get("date_unix"),
            record.get("category"), ",".join(languages), record.get("free_users_allowed")]


def snapshot(record, rank, total, scanned, flag, now):
    return {"t": now, "rank": rank, "total": total, "added": record.get("cloned_by_count"),
            "c7": record.get("usage_character_count_7d"), "c1y": record.get("usage_character_count_1y"),
            "scanned": scanned, "flag": flag}


def collect(redis, key, *, reason="schedule", now=None, fetch=None, budget=50):
    """Take one trending snapshot for every configured voice. Never deletes history."""
    now = int(now or time.time())
    cfg = load_config(redis)
    voice = primary(cfg)
    if reason == "schedule":
        latest = redis(["GET", NS + "meta:" + voice["id"]])
        if latest and now - json.loads(latest)["snapshot"]["t"] < 600:
            return {"status": "skipped", "message": "Snapshot terakhir masih kurang dari 10 menit."}
    if not redis(["SET", NS + "lock", now, "EX", 90, "NX"]):
        return {"status": "busy", "message": "Sinkronisasi lain sedang berjalan."}
    try:
        return _collect(redis, key, cfg, reason, now, fetch, budget)
    finally:
        redis(["DEL", NS + "lock"])


def _collect(redis, key, cfg, reason, now, fetch, budget):
    plant_seed(redis, cfg)
    tracked = tracked_ids(cfg)
    found, seen, top, wide = {}, set(), [], []
    total, calls, page, error, exhausted, shifted, truncated = None, 0, 0, None, False, False, False
    last_wide = redis(["GET", NS + "top500:t"])
    min_pages = WIDE_PAGES if not last_wide or now - int(last_wide) >= WIDE_EVERY else 1
    if not key:
        error = "ELEVENLABS_API_KEY belum diatur di server."
    else:
        deadline = time.monotonic() + budget
        fetch = fetch or (lambda params: api_get(key, params, deadline))
        try:
            while True:
                data = fetch({"language": cfg["language"], "sort": "trending", "page_size": 100, "page": page})
                calls += 1
                batch = data["voices"]
                if total is None and isinstance(data.get("total_count"), int):
                    total = data["total_count"]
                for record in batch:
                    identity = record["voice_id"]
                    if identity in seen:
                        shifted = True
                        continue
                    seen.add(identity)
                    if page == 0:
                        top.append({"rank": len(seen), "id": identity, "name": record.get("name"),
                                    "added": record.get("cloned_by_count"),
                                    "c7": record.get("usage_character_count_7d"),
                                    "c1y": record.get("usage_character_count_1y"),
                                    "published": record.get("date_unix"), "category": record.get("category")})
                    if page < WIDE_PAGES:
                        wide.append(compact_row(record))
                    if identity in tracked and identity not in found:
                        found[identity] = (len(seen), record)
                if len(found) == len(tracked) and page + 1 >= min_pages:
                    break
                if data.get("has_more") is not True or not batch:
                    exhausted = True
                    break
                page += 1
                if page >= max(cfg["page_limit"], min_pages):
                    break
                if time.monotonic() > deadline - 8:
                    truncated = True
                    break
            for identity in tracked:
                if identity not in found and time.monotonic() < deadline - 4:
                    data = fetch({"search": identity, "page_size": 100})
                    calls += 1
                    match = next((r for r in data["voices"] if r["voice_id"] == identity), None)
                    if match:
                        found[identity] = (None, match)
        except SyncError as exc:
            error = str(exc)
        except (KeyError, TypeError, AttributeError):
            error = "Format respons ElevenLabs tidak sesuai dugaan."
    day = wib_day(now)
    saved = 0
    for identity, (rank, record) in found.items():
        flag = ("absent" if exhausted else "outside") if rank is None else ("shifted" if shifted else None)
        snap = snapshot(record, rank, total, len(seen), flag, now)
        if redis(["HSETNX", f"{NS}snap:{identity}:{day}", now, json.dumps(snap)]):
            saved += 1
        meta = voice_meta(record)
        meta["snapshot"] = snap
        redis(["SET", NS + "meta:" + identity, json.dumps(meta)])
        if rank:
            update_best(redis, identity, rank, now)
        refresh_daily(redis, identity, day, now)
    commands = []
    if top:
        commands.append(["SET", NS + "top100", json.dumps({"t": now, "total": total, "voices": top})])
    if len(wide) >= min(total or 0, WIDE_PAGES * 100) and len(wide) > 100 or exhausted and wide:
        commands += [["SET", NS + "top500", json.dumps({"t": now, "total": total, "rows": wide})],
                     ["SET", NS + "top500:t", now]]
    if total:
        commands.append(["HSET", NS + "market", day, json.dumps({"t": now, "total": total})])
    missing = [v for v in tracked if v not in found or found[v][0] is None]
    primary_ok = tracked[0] in found and found[tracked[0]][0] is not None
    status = "error" if not saved else "ok" if not error and primary_ok else "partial"
    note = error or (f"{len(missing)} voice di luar jangkauan pemindaian." if missing else None)
    if truncated and not error:
        note = (note + " " if note else "") + "Pemindaian dipotong karena batas waktu."
    entry = {"t": now, "end": int(time.time()), "reason": reason, "status": status, "requests": calls,
             "fetched": len(seen), "saved": saved, "pages": page + 1 if calls else 0, "error": note,
             "tracked": len(tracked)}
    commands += [["LPUSH", NS + "sync", json.dumps(entry)], ["LTRIM", NS + "sync", 0, 1999]]
    redis(commands, pipeline=True)
    return entry


def plant_seed(redis, cfg):
    if primary(cfg)["id"] != PRIMARY_ID:
        return
    if redis(["HSETNX", f"{NS}snap:{PRIMARY_ID}:{wib_day(SEED['t'])}", SEED["t"], json.dumps(SEED)]):
        update_best(redis, PRIMARY_ID, SEED["rank"], SEED["t"])
        refresh_daily(redis, PRIMARY_ID, wib_day(SEED["t"]), SEED["t"])


def update_best(redis, identity, rank, now):
    best = redis(["GET", NS + "best:" + identity])
    if not best or rank < json.loads(best)["rank"]:
        redis(["SET", NS + "best:" + identity, json.dumps({"rank": rank, "t": now})])


def parse_snaps(flat):
    return sorted((json.loads(v) for _, v in pairs(flat)), key=lambda s: s["t"])


def refresh_daily(redis, identity, day, now):
    today, before = redis([["HGETALL", f"{NS}snap:{identity}:{day}"],
                           ["HGETALL", f"{NS}snap:{identity}:{shift(day, -1)}"]], pipeline=True)
    snaps = parse_snaps(today)
    if snaps:
        redis(["HSET", NS + "daily:" + identity, day, json.dumps(daily_row(day, snaps, parse_snaps(before), now))])


def daily_row(day, snaps, before, now):
    start = day_start(day)
    carried = bool(before) and start - before[-1]["t"] <= 3600
    opening, closing = (before[-1] if carried else snaps[0]), snaps[-1]
    ranks = [s["rank"] for s in snaps if s.get("rank")]
    elapsed = min(86400, max(0, now - start))

    def delta(field):
        a, b = opening.get(field), closing.get(field)
        return b - a if isinstance(a, int) and isinstance(b, int) else None
    return {
        "date": day, "open_t": opening["t"], "close_t": closing["t"],
        "open_exact": carried or snaps[0]["t"] - start <= 900,
        "added_open": opening.get("added"), "added_close": closing.get("added"), "new_added": delta("added"),
        "c1y_open": opening.get("c1y"), "c1y_close": closing.get("c1y"), "est_chars": delta("c1y"),
        "c7_close": closing.get("c7"), "total_close": closing.get("total"),
        "best": min(ranks) if ranks else None, "worst": max(ranks) if ranks else None,
        "avg": round(sum(ranks) / len(ranks), 1) if ranks else None, "closing_rank": closing.get("rank"),
        "count": len(snaps), "completeness": round(min(1, len(snaps) / (elapsed // SLOT + 1)), 3),
    }


# ---------- earnings exports ----------

def parse_export(text):
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows or rows[0][:5] != CSV_HEADER or len(rows[0]) != 6 or rows[0][5] not in CSV_METRICS:
        raise ImportProblem("Kolom tidak cocok dengan ekspor ElevenLabs (Earnings, Characters, atau Requests "
                            "by voice ID, usage category, and request source).")
    metric = CSV_METRICS[rows[0][5]]
    values, names = {}, {}
    for line, row in enumerate(rows[1:], 2):
        if not any(cell.strip() for cell in row):
            continue
        try:
            if len(row) != 6:
                raise ValueError
            stamp, identity, name, category, source, raw = (cell.strip() for cell in row)
            moment = datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", stamp))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=WIB)
            if not re.fullmatch(r"[A-Za-z0-9]{10,40}", identity):
                raise ValueError
            for label in (category, source):
                if not label or len(label) > 60 or "|" in label:
                    raise ValueError
            number = float(raw)
            if not math.isfinite(number) or number < 0 or number > 1e12:
                raise ValueError
            if metric != "earnings" and not number.is_integer():
                raise ValueError
        except ValueError:
            raise ImportProblem(f"Baris {line} tidak valid. Pastikan file belum diedit.") from None
        field = "|".join((identity, moment.astimezone(WIB).date().isoformat(), category, source))
        if field in values:
            raise ImportProblem(f"Baris {line} ganda untuk tanggal, kategori, dan sumber yang sama.")
        values[field] = number if metric == "earnings" else int(number)
        names[identity] = name[:120]
    if not values:
        raise ImportProblem("File tidak berisi data.")
    return metric, values, names


def import_export(redis, name, data, *, dry, now=None):
    if len(data) > MAX_CSV_BYTES:
        raise ImportProblem("Ukuran file maksimal 2 MB.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ImportProblem("File harus CSV UTF-8 dari ElevenLabs.") from None
    metric, values, names = parse_export(text)
    key = NS + "csv:" + metric
    fields = list(values)
    current = redis(["HMGET", key, *fields])
    inserted = sum(old is None for old in current)
    updated = sum(old is not None and float(old) != values[f] for f, old in zip(fields, current))
    decreased = sum(old is not None and values[f] < float(old) for f, old in zip(fields, current))
    days = sorted({f.split("|")[1] for f in fields})
    digest = hashlib.sha256(data).hexdigest()
    seen = any(json.loads(e).get("hash") == digest for e in redis(["LRANGE", NS + "imports", 0, 199]) or [])
    summary = {"file": name, "type": metric, "rows": len(values), "from": days[0], "to": days[-1],
               "inserted": inserted, "updated": updated, "unchanged": len(values) - inserted - updated,
               "decreased": decreased, "voices": names, "hash": digest, "seen_before": seen}
    if dry:
        return summary
    flat = [part for field in fields for part in (field, repr(values[field]) if metric == "earnings" else values[field])]
    log = {k: summary[k] for k in ("file", "type", "rows", "from", "to", "inserted", "updated", "hash")}
    log.update(t=int(now or time.time()), status="ok")
    # An export stops at the moment it was taken, so its last day is partial until a later export covers it.
    commands = [["HSET", key, *flat], ["HSET", NS + "csv:partial", f"{metric}|{days[-1]}", 1]]
    if len(days) > 1:
        commands.append(["HDEL", NS + "csv:partial", *(f"{metric}|{d}" for d in days[:-1])])
    redis(commands + [["LPUSH", NS + "imports", json.dumps(log)], ["LTRIM", NS + "imports", 0, 199]], pipeline=True)
    return summary


def log_failed_import(redis, name, problem, now=None):
    entry = {"t": int(now or time.time()), "file": name, "status": "error", "error": str(problem)}
    redis([["LPUSH", NS + "imports", json.dumps(entry)], ["LTRIM", NS + "imports", 0, 199]], pipeline=True)


def earnings_days(identity, earnings, characters, requests):
    days = {}
    for metric, flat in (("earnings", earnings), ("characters", characters), ("requests", requests)):
        for field, value in pairs(flat):
            owner, day, category, source = field.split("|", 3)
            if owner != identity:
                continue
            row = days.setdefault(day, {"date": day, "present": [], "by_source": {}, "by_category": {}})
            if metric not in row["present"]:
                row["present"].append(metric)
                row[metric] = row[metric + "_paid"] = row[metric + "_free"] = 0
            amount = float(value) if metric == "earnings" else int(value)
            row[metric] += amount
            row[metric + ("_paid" if category.lower().startswith("paid") else "_free")] += amount
            for group, label in (("by_source", source), ("by_category", category)):
                bucket = row[group].setdefault(label, {})
                bucket[metric] = bucket.get(metric, 0) + amount
    for row in days.values():
        row["paid_characters"] = row.get("characters_paid")
        row["paid_share"] = (100 * row["characters_paid"] / row["characters"]
                             if row.get("characters") else None)
    return days


# ---------- forecast ----------

HORIZONS = (("today", "Akhir hari ini"), ("7d", "7 hari ke depan"), ("14d", "14 hari ke depan"),
            ("month", "Akhir bulan"), ("30d", "30 hari ke depan"), ("90d", "90 hari ke depan"),
            ("365d", "365 hari ke depan"))


def horizon_days(key, today):
    if key == "month":
        first = date.fromisoformat(today)
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        return (following - first).days
    return {"today": 1, "7d": 7, "14d": 14, "30d": 30, "90d": 90, "365d": 365}[key]


def forecast(complete, today, base, scenarios):
    """Project earnings from complete CSV days. `complete` is [(day, earnings)] oldest first.

    Day 1 of every horizon is today. Linear trend never goes below zero. No confidence interval
    is reported: a handful of daily observations does not support one."""
    values = [v for _, v in complete]
    methods = []

    def flat(key, label, rate, used):
        methods.append({"key": key, "label": label, "rate": rate, "days_used": used, "kind": "flat"})
    if len(values) >= 3:
        for n in (3, 7, 14, 30):
            window = values[-n:]
            flat(f"avg{n}", f"Rata-rata {n} hari", sum(window) / len(window), len(window))
        ema = values[0]
        for v in values[1:]:
            ema = 0.25 * v + 0.75 * ema
        flat("ema", "EMA (bobot 7 hari)", ema, len(values))
    if len(values) >= 5:
        window = values[-14:]
        n = len(window)
        mean_x, mean_y = (n - 1) / 2, sum(window) / n
        slope = sum((i - mean_x) * (v - mean_y) for i, v in enumerate(window)) / sum((i - mean_x) ** 2 for i in range(n))
        intercept = mean_y - slope * mean_x
        methods.append({"key": "linear", "label": "Tren linear 14 hari", "rate": max(0, intercept + slope * n),
                        "slope": slope, "intercept": intercept, "origin": n, "days_used": n, "kind": "linear"})
    for i, item in enumerate(scenarios):
        flat(f"scenario{i}", "Skenario " + item["name"], float(item["daily"]), None)
        methods[-1]["kind"] = "scenario"

    def daily(method, k):
        if method["kind"] == "linear":
            return max(0.0, method["intercept"] + method["slope"] * (method["origin"] + k))
        return method["rate"]
    for method in methods:
        path = [daily(method, k) for k in range(365)]
        method["next30"] = path[:30]
        method["horizons"] = {}
        for key, _ in HORIZONS:
            total = sum(path[:horizon_days(key, today)])
            method["horizons"][key] = {"value": total, "cumulative": base + total}
        method["monthly"] = sum(path[:30]) * 30.44 / 30
        method["annual"] = sum(path)
    return {"methods": methods, "horizons": [{"key": k, "label": label, "days": horizon_days(k, today)} for k, label in HORIZONS],
            "base": base, "observations": len(values), "last_complete": complete[-1][0] if complete else None}


# ---------- payouts ----------

PAYOUT_STATUSES = ("pending", "in_transit", "paid", "failed", "cancelled")
PAYOUT_COLUMNS = ["payout_id", "initiated_date", "expected_arrival_date", "received_date", "gross_amount",
                  "tax_withheld", "transfer_fee", "net_amount", "currency", "bank_name", "status", "notes"]
PAYOUT_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


BLANK = ("", "-", "–", "—")


def parse_amount(raw):
    """Accept 1234.5, 1,234.56 (Excel EN) and 1.234,56 (Excel ID). Raises ValueError otherwise."""
    if isinstance(raw, (int, float)):
        return float(raw)
    text = re.sub(r"[\s$]|Rp|IDR|USD", "", str(raw))
    if "," in text and "." in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        text = text.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif "," in text:
        head, _, tail = text.rpartition(",")
        text = text.replace(",", "") if text.count(",") > 1 or len(tail) == 3 else head.replace(",", "") + "." + tail
    elif text.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", text):
        text = text.replace(".", "")
    return float(text)


def parse_day(raw):
    """Accept YYYY-MM-DD and the Indonesian DD/MM/YYYY (or DD-MM-YYYY, DD.MM.YYYY)."""
    raw = raw.strip()
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", raw)
    if match:
        return date(int(match[3]), int(match[2]), int(match[1])).isoformat()
    return date.fromisoformat(raw[:10]).isoformat()


def clean_payout(data):
    if not isinstance(data, dict):
        raise ValueError("Format payout tidak dikenal.")

    def text(key, limit):
        value = str(data.get(key) or "").strip()
        return "" if value in BLANK else value[:limit]

    def when(key, required=False):
        raw = text(key, 20)
        if not raw:
            if required:
                raise ValueError("Tanggal mulai payout wajib diisi.")
            return None
        try:
            return parse_day(raw)
        except ValueError:
            raise ValueError("Tanggal payout pakai format DD/MM/YYYY atau YYYY-MM-DD.") from None

    def money(key, default=None):
        raw = data.get(key)
        if raw is None or str(raw).strip() in BLANK:
            if default is None:
                raise ValueError("Jumlah gross payout wajib diisi.")
            return default
        try:
            number = round(parse_amount(raw), 2)
        except (TypeError, ValueError):
            raise ValueError("Jumlah payout harus angka.") from None
        if not math.isfinite(number) or not 0 <= number <= 1e9:
            raise ValueError("Jumlah payout di luar rentang wajar.")
        return number
    payout_id = text("payout_id", 64) or "P" + datetime.now(WIB).strftime("%Y%m%d%H%M%S")
    if not PAYOUT_ID.fullmatch(payout_id):
        raise ValueError("ID payout cuma boleh huruf, angka, titik, titik dua, garis bawah, dan strip.")
    bank, notes = text("bank_name", 60), text("notes", 300)
    if re.search(r"\d{6,}", bank) or re.search(r"\d{8,}", notes):
        raise ValueError("Jangan simpan nomor rekening. Cukup nama bank.")
    status = text("status", 20).lower().replace(" ", "_") or "pending"
    if status not in PAYOUT_STATUSES:
        raise ValueError("Status payout tidak dikenal.")
    currency = (text("currency", 3) or "USD").upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Mata uang pakai kode 3 huruf, misalnya USD.")
    gross, tax, fee = money("gross_amount"), money("tax_withheld", 0.0), money("transfer_fee", 0.0)
    net = money("net_amount", round(gross - tax - fee, 2))
    if net < 0 or net > gross:
        raise ValueError("Net payout harus di antara 0 dan gross.")
    return {"payout_id": payout_id, "initiated_date": when("initiated_date", True),
            "expected_arrival_date": when("expected_arrival_date"), "received_date": when("received_date"),
            "gross_amount": gross, "tax_withheld": tax, "transfer_fee": fee, "net_amount": net,
            "currency": currency, "bank_name": bank, "status": status, "notes": notes}


def save_payout(redis, data):
    payout = clean_payout(data)
    old = redis(["HGET", NS + "payouts", payout["payout_id"]])
    redis(["HSET", NS + "payouts", payout["payout_id"], json.dumps(payout)])
    return (json.loads(old)["status"] if old else None), payout


def delete_payout(redis, payout_id):
    if not PAYOUT_ID.fullmatch(str(payout_id or "")):
        raise ValueError("ID payout tidak valid.")
    return bool(redis(["HDEL", NS + "payouts", payout_id]))


def import_payouts(redis, data, *, dry):
    if len(data) > 512 * 1024:
        raise ImportProblem("Ukuran file payout maksimal 512 KB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")  # Excel on Windows may save CSV in the ANSI code page.
    header = text.splitlines()[0] if text else ""
    delimiter = max((";", ",", "\t"), key=header.count)
    try:
        rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    except csv.Error:
        raise ImportProblem("File payout bukan CSV yang bisa dibaca.") from None
    rows = [{(k or "").strip(): v for k, v in row.items()} for row in rows
            if any((v or "").strip() for v in row.values() if isinstance(v, str))]
    if not rows or set(rows[0]) - set(PAYOUT_COLUMNS) or "gross_amount" not in rows[0] or "initiated_date" not in rows[0]:
        raise ImportProblem("Pakai kolom template payout: " + ", ".join(PAYOUT_COLUMNS) + ".")
    payouts = []
    for line, row in enumerate(rows, 2):
        try:
            payouts.append(clean_payout(row))
        except ValueError as exc:
            raise ImportProblem(f"Baris {line}: {exc}") from None
    ids = [item["payout_id"] for item in payouts]
    if len(set(ids)) != len(ids):
        raise ImportProblem("Ada ID payout ganda di file.")
    current = redis(["HMGET", NS + "payouts", *ids])
    changes = [{"payout_id": item["payout_id"], "old": json.loads(old)["status"], "new": item["status"], "payout": item}
               for item, old in zip(payouts, current) if old and json.loads(old)["status"] != item["status"]]
    summary = {"rows": len(payouts), "inserted": sum(old is None for old in current),
               "updated": sum(old is not None and json.loads(old) != item for item, old in zip(payouts, current)),
               "status_changes": changes}
    if not dry:
        redis(["HSET", NS + "payouts", *[part for item in payouts for part in (item["payout_id"], json.dumps(item))]])
    return summary


def payout_summary(payouts, today, usd_idr=DEFAULTS["usd_idr"]):
    """Totals in USD. IDR payouts are converted with the configured rate; other currencies are left out."""
    def usd(p, field):
        value = p[field]
        return value if p["currency"] == "USD" else value / usd_idr if p["currency"] == "IDR" else 0.0
    unknown = sorted({p["currency"] for p in payouts} - {"USD", "IDR"})
    paid = [p for p in payouts if p["status"] == "paid"]
    waiting = [p for p in payouts if p["status"] in ("pending", "in_transit")]
    durations = [(date.fromisoformat(p["received_date"]) - date.fromisoformat(p["initiated_date"])).days
                 for p in paid if p["received_date"]]
    received = [p["received_date"] for p in paid if p["received_date"]]
    counted = [p for p in paid if p["currency"] in ("USD", "IDR")]
    by_currency = {}
    for p in payouts:
        bucket = by_currency.setdefault(p["currency"], {"paid_net": 0.0, "pending": 0.0})
        if p["status"] == "paid":
            bucket["paid_net"] += p["net_amount"]
        elif p["status"] in ("pending", "in_transit"):
            bucket["pending"] += p["net_amount"]
    return {"count": len(payouts), "paid": len(paid), "waiting": len(waiting),
            "total_gross": sum(usd(p, "gross_amount") for p in paid), "total_net": sum(usd(p, "net_amount") for p in paid),
            "total_tax": sum(usd(p, "tax_withheld") for p in paid), "total_fee": sum(usd(p, "transfer_fee") for p in paid),
            "pending": sum(usd(p, "net_amount") for p in waiting),
            "average": sum(usd(p, "net_amount") for p in counted) / len(counted) if counted else None,
            "by_currency": by_currency, "unconverted": unknown, "usd_idr": usd_idr,
            "processing_days": sum(durations) / len(durations) if durations else None,
            "days_since_last": (date.fromisoformat(today) - date.fromisoformat(max(received))).days if received else None,
            "currencies": sorted({p["currency"] for p in payouts})}


# ---------- report ----------

def resolve_period(period, start, end, today, published):
    if period == "custom":
        try:
            first, last = date.fromisoformat(start).isoformat(), date.fromisoformat(end).isoformat()
        except (TypeError, ValueError):
            raise ValueError("Tanggal tidak valid.") from None
        if first > last:
            first, last = last, first
        if (date.fromisoformat(last) - date.fromisoformat(first)).days >= MAX_RANGE_DAYS:
            raise ValueError(f"Rentang maksimal {MAX_RANGE_DAYS} hari.")
        return first, min(last, today)
    month_start = today[:8] + "01"
    choices = {"today": (today, today), "yesterday": (shift(today, -1),) * 2, "7d": (shift(today, -6), today),
               "14d": (shift(today, -13), today), "30d": (shift(today, -29), today),
               "month": (month_start, today), "lifetime": (max(published, shift(today, -MAX_RANGE_DAYS + 1)), today)}
    if period not in choices:
        raise ValueError("Periode tidak dikenal.")
    return choices[period]


def status_for(value, levels):
    if value is None:
        return None
    low, mid, high = levels
    return "stretch" if value >= high else "target" if value >= mid else "minimum" if value >= low else "below"


def spearman(xs, ys):
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return result
    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return round(cov / var, 3) if var else None


def report(redis, *, period="30d", start=None, end=None, now=None):
    now = int(now or time.time())
    cfg = load_config(redis)
    voice = primary(cfg)
    identity = voice["id"]
    today = wib_day(now)
    published = datetime.fromisoformat(voice["published_at"])
    first, last = resolve_period(period, start, end, today, published.astimezone(WIB).date().isoformat())
    days = span(first, last)
    raw_days = sorted(set(days[-RAW_RANGE_DAYS:]) | {today, shift(today, -1)})
    base = [["GET", NS + "meta:" + identity], ["GET", NS + "best:" + identity],
            ["HGETALL", NS + "daily:" + identity], ["HGETALL", NS + "csv:earnings"],
            ["HGETALL", NS + "csv:characters"], ["HGETALL", NS + "csv:requests"],
            ["LRANGE", NS + "sync", 0, 49], ["LRANGE", NS + "imports", 0, 29], ["HGETALL", NS + "market"],
            ["HGETALL", NS + "csv:partial"], ["HGETALL", NS + "payouts"], ["GET", NS + "notif:count"],
            ["GET", NS + "notif:read_count"]]
    results = redis(base + [["HGETALL", f"{NS}snap:{identity}:{d}"] for d in raw_days], pipeline=True)
    (meta, best, daily_flat, earn_flat, char_flat, req_flat, syncs, imports, market, partial_flat,
     payout_flat, notif_count, notif_read) = results[:13]
    snaps_by_day = {d: parse_snaps(flat) for d, flat in zip(raw_days, results[13:])}
    meta = json.loads(meta) if meta else None
    daily = {d: json.loads(v) for d, v in pairs(daily_flat)}
    csv_days = earnings_days(identity, earn_flat, char_flat, req_flat)
    edge = max(csv_days, default=None)
    flagged = {tuple(field.split("|", 1)) for field, _ in pairs(partial_flat)}

    def partial(day, metric):
        return day >= today or (metric, day) in flagged
    for d, row in csv_days.items():
        row["partial_metrics"] = [m for m in row["present"] if partial(d, m)]
        row["partial"] = bool(row["partial_metrics"])
    syncs = [json.loads(e) for e in syncs or []]
    imports = [json.loads(e) for e in imports or []]
    payouts = sorted((json.loads(v) for _, v in pairs(payout_flat)), key=lambda x: x["initiated_date"], reverse=True)

    recent = snaps_by_day[shift(today, -1)] + snaps_by_day[today]
    ranked = [s for s in recent if s.get("rank")]
    latest = (meta or {}).get("snapshot") or (recent[-1] if recent else None)
    current = latest if latest and latest.get("rank") else None

    def change_from(age, tolerance):
        if not current:
            return None
        options = [s for s in ranked if s["t"] < current["t"] and abs(current["t"] - s["t"] - age) <= tolerance]
        if not options:
            return None
        then = min(options, key=lambda s: abs(current["t"] - s["t"] - age))
        return {"from": then["rank"], "to": current["rank"], "gain": then["rank"] - current["rank"], "t": then["t"]}

    best = json.loads(best) if best else None
    today_row, yesterday_row = daily.get(today), daily.get(shift(today, -1))
    projection = None
    if today_row and today_row["open_exact"] and today_row["new_added"] is not None:
        observed = today_row["close_t"] - today_row["open_t"]
        if observed >= 3 * 3600:
            whole = day_start(today) + 86400 - today_row["open_t"]
            projection = round(today_row["new_added"] * whole / observed)
    same_time = None
    yesterday_snaps = snaps_by_day[shift(today, -1)]
    if yesterday_row and yesterday_snaps:
        clock = now - 86400
        earlier = [s for s in yesterday_snaps if s["t"] <= clock and s.get("added") is not None]
        if earlier and yesterday_row["added_open"] is not None and clock - earlier[-1]["t"] <= 3600:
            same_time = earlier[-1]["added"] - yesterday_row["added_open"]

    def csv_value(day, metric):
        row = csv_days.get(day)
        needed = "characters" if metric in ("paid_characters", "paid_share") else metric
        return row.get(metric) if row and needed in row["present"] else None

    complete = sorted(d for d, r in csv_days.items() if "earnings" in r["present"] and not partial(d, "earnings"))
    with_earnings = sorted(d for d, r in csv_days.items() if "earnings" in r["present"])
    lifetime = sum(csv_days[d]["earnings"] for d in with_earnings)
    both = [d for d in with_earnings if "characters" in csv_days[d]["present"]]
    chars_total = sum(csv_days[d]["characters"] for d in both)
    paid_total = sum(csv_days[d]["characters_paid"] for d in both)
    earn_both = sum(csv_days[d]["earnings"] for d in both)
    with_requests = [d for d in with_earnings if "requests" in csv_days[d]["present"]]
    requests_total = sum(csv_days[d]["requests"] for d in with_requests)
    earn_requests = sum(csv_days[d]["earnings"] for d in with_requests)

    def window(days_back):
        chosen = [d for d in with_earnings if d >= shift(today, -days_back + 1)]
        return {"value": sum(csv_days[d]["earnings"] for d in chosen), "days": len(chosen), "of": days_back}

    def ratio(a, b, scale=1):
        return a / b * scale if b else None
    added_now = latest.get("added") if latest else None
    dod = None
    if len(complete) >= 2:
        a, b = csv_days[complete[-2]]["earnings"], csv_days[complete[-1]]["earnings"]
        dod = {"from": complete[-2], "to": complete[-1], "pct": ratio(b - a, a, 100)}
    highest = max(complete, key=lambda d: csv_days[d]["earnings"], default=None)
    month = [d for d in with_earnings if d[:7] == today[:7]]
    earnings = {
        "today": csv_value(today, "earnings"), "yesterday": csv_value(shift(today, -1), "earnings"),
        "today_partial": partial(today, "earnings"),
        "yesterday_partial": partial(shift(today, -1), "earnings"),
        "dod": dod, "last7": window(7), "last30": window(30),
        "mtd": {"value": sum(csv_days[d]["earnings"] for d in month), "days": len(month)},
        "lifetime": lifetime if with_earnings else None,
        "average_daily": ratio(sum(csv_days[d]["earnings"] for d in complete), len(complete)),
        "highest": {"date": highest, "value": csv_days[highest]["earnings"]} if highest else None,
        "per_million_chars": ratio(earn_both, chars_total, 1e6),
        "per_million_paid_chars": ratio(earn_both, paid_total, 1e6),
        "per_thousand_requests": ratio(earn_requests, requests_total, 1e3),
        "per_added_user": ratio(lifetime, added_now) if with_earnings and added_now else None,
        "paid_share": ratio(paid_total, chars_total, 100),
        "complete_days": len(complete), "edge": edge,
        "last_import": next((e["t"] for e in imports if e.get("status") == "ok"), None),
    }

    def metric_value(day, metric):
        if metric == "added_users":
            row = daily.get(day)
            return row["new_added"] if row else None
        return csv_value(day, metric)

    def metric_partial(day, metric):
        if day >= today:
            return True
        if metric == "added_users":
            row = daily.get(day)
            return bool(row) and (not row["open_exact"] or day_start(day) + 86400 - row["close_t"] > 3600)
        return partial(day, "characters" if metric in ("paid_characters", "paid_share") else metric)

    targets = cfg["targets"]

    def evaluate(day):
        metrics = {}
        for metric in TARGET_METRICS:
            value = metric_value(day, metric)
            levels = targets[metric]
            metrics[metric] = {"value": value, "status": status_for(value, levels), "partial": metric_partial(day, metric),
                               "pct": ratio(value, levels[1], 100) if value is not None else None,
                               "remaining": max(0, levels[1] - value) if value is not None else None}
        return {"date": day, "metrics": metrics}
    evaluation = [evaluate(day) for day in reversed(days)]
    streak = 0
    for day in reversed(complete):
        if csv_days[day]["earnings"] >= targets["earnings"][1]:
            streak += 1
        else:
            break
    elapsed_days = int(today[8:])
    monthly = {}
    for metric in SUMMABLE:
        values = [metric_value(d, metric) for d in span(today[:8] + "01", today)]
        known = [v for v in values if v is not None]
        monthly[metric] = {"actual": sum(known) if known else None, "days_with_data": len(known),
                           "target": targets[metric][1] * elapsed_days}

    correlation = []
    joined = []
    for day in days:
        row, money = daily.get(day), csv_days.get(day)
        if day >= today or not row:
            continue
        joined.append({"closing_rank": row["closing_rank"], "new_added": row["new_added"], "est_chars": row["est_chars"],
                       "earnings": money.get("earnings") if money and "earnings" in money["present"] and not partial(day, "earnings") else None,
                       "characters": money.get("characters") if money and "characters" in money["present"] and not partial(day, "characters") else None,
                       "age": (day_start(day) - published.timestamp()) / 86400})
    for x, y in (("closing_rank", "new_added"), ("closing_rank", "est_chars"), ("closing_rank", "earnings"),
                 ("characters", "earnings"), ("age", "new_added")):
        points = [(r[x], r[y]) for r in joined if r[x] is not None and r[y] is not None]
        correlation.append({"x": x, "y": y, "n": len(points),
                            "rho": spearman(*zip(*points)) if len(points) >= 7 else None})

    def period_total(metric):
        known = [(d, csv_value(d, metric)) for d in days if csv_value(d, metric) is not None]
        needed = "characters" if metric == "paid_characters" else metric
        return {"value": sum(v for _, v in known) if known else None, "days": len(known),
                "partial": any(partial(d, needed) for d, _ in known)}
    shared = [d for d in days if csv_value(d, "earnings") is not None and csv_value(d, "characters") is not None]
    shared_req = [d for d in days if csv_value(d, "earnings") is not None and csv_value(d, "requests") is not None]
    closed = [d for d in complete if first <= d <= last]
    rows = [daily[d] for d in days if d in daily]
    ranked_rows = [r for r in rows if r.get("best")]
    grew = (rows[-1]["added_close"] - rows[0]["added_open"]
            if rows and isinstance(rows[0]["added_open"], int) and isinstance(rows[-1]["added_close"], int) else None)
    summary_chars = sum(csv_days[d]["characters"] for d in shared)
    summary_paid = sum(csv_days[d]["characters_paid"] for d in shared)
    summary_earn = sum(csv_days[d]["earnings"] for d in shared)
    period_summary = {
        "days": len(days), "earnings": period_total("earnings"), "characters": period_total("characters"),
        "paid_characters": period_total("paid_characters"), "requests": period_total("requests"),
        "paid_share": ratio(summary_paid, summary_chars, 100),
        "per_million_chars": ratio(summary_earn, summary_chars, 1e6),
        "per_million_paid_chars": ratio(summary_earn, summary_paid, 1e6),
        "per_thousand_requests": ratio(sum(csv_days[d]["earnings"] for d in shared_req),
                                       sum(csv_days[d]["requests"] for d in shared_req), 1e3),
        "average_daily": ratio(sum(csv_days[d]["earnings"] for d in closed), len(closed)),
        "complete_days": len(closed),
        "highest": (lambda d: {"date": d, "value": csv_days[d]["earnings"]} if d else None)(
            max(closed, key=lambda d: csv_days[d]["earnings"], default=None)),
        "earnings_target": targets["earnings"][1] * len(days),
        "new_added": grew, "new_added_from_start": bool(rows) and rows[0]["date"] == first and rows[0]["open_exact"],
        "new_added_exact": bool(rows) and rows[0]["date"] == first and rows[0]["open_exact"] and last < today,
        "new_added_days": len(rows),
        "best_rank": min((r["best"] for r in ranked_rows), default=None),
        "worst_rank": max((r["worst"] for r in ranked_rows), default=None),
        "est_chars": sum(r["est_chars"] for r in rows if r["est_chars"] is not None) if rows else None,
    }

    last_ok = next((e for e in syncs if e.get("status") in ("ok", "partial")), None)
    fresh_age = now - latest["t"] if latest and latest.get("flag") != "seed" else None
    status = {
        "id": identity, "name": (meta or {}).get("name") or voice["name"], "published_at": voice["published_at"],
        "age_days": (now - published.timestamp()) / 86400, "category": (meta or {}).get("category"),
        "verified_languages": (meta or {}).get("verified_languages") or [],
        "free_users_allowed": (meta or {}).get("free_users_allowed"), "featured": (meta or {}).get("featured"),
        "notice_period": (meta or {}).get("notice_period"), "last_sync": last_ok, "last_attempt": syncs[0] if syncs else None,
        "freshness": None if fresh_age is None else "fresh" if fresh_age < 2700 else "late" if fresh_age < 10800 else "stale",
        "snapshot_age": fresh_age,
    }
    kpis = {
        "current": current, "latest": latest, "change_30m": change_from(SLOT, 900), "change_24h": change_from(86400, 5400),
        "percentile": ratio(current["rank"], current["total"], 100) if current and current.get("total") else None,
        "best": best, "added": added_now, "new_today": today_row["new_added"] if today_row else None,
        "new_today_exact": bool(today_row and today_row["open_exact"]), "new_yesterday": yesterday_row["new_added"] if yesterday_row else None,
        "same_time_yesterday": same_time, "projection_today": projection,
        "c7": latest.get("c7") if latest else None, "c1y": latest.get("c1y") if latest else None,
        "chars_today": csv_value(today, "characters"),
    }
    snapshots = [[s["t"], s.get("rank"), s.get("total"), s.get("added"), s.get("c7"), s.get("c1y"), s.get("flag")]
                 for d in raw_days if first <= d <= last for s in snaps_by_day[d]]
    return {
        "generated": now, "today": today, "period": {"key": period, "from": first, "to": last, "raw": len(days) <= RAW_RANGE_DAYS},
        "config": {"targets": targets, "usd_idr": cfg["usd_idr"], "page_limit": cfg["page_limit"], "language": cfg["language"]},
        "status": status, "kpis": kpis, "earnings": earnings, "period_summary": period_summary,
        "targets": {"days": evaluation, "today": evaluate(today), "streak": streak, "monthly": monthly},
        "snapshots": snapshots, "daily": [daily[d] for d in days if d in daily],
        "csv": [csv_days[d] for d in days if d in csv_days],
        "lifetime_csv_before": sum(csv_days[d]["earnings"] for d in with_earnings if d < first),
        "market": {d: json.loads(v) for d, v in pairs(market) if first <= d <= last},
        "correlation": correlation, "syncs": syncs[:20], "imports": imports,
        "forecast": forecast([(d, csv_days[d]["earnings"]) for d in complete], today,
                             sum(csv_days[d]["earnings"] for d in complete), cfg["scenarios"]),
        "earnings_recent": [[d, csv_days[d]["earnings"]] for d in complete[-30:]],
        "scenarios": cfg["scenarios"], "payouts": payouts, "payout_summary": payout_summary(payouts, today, cfg["usd_idr"]),
        "watchlist": cfg["watchlist"],
        "notifications": {"unread": max(0, min(500, int(notif_count or 0) - int(notif_read or 0)))},
    }
