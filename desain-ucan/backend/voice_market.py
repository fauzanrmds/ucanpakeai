"""Market and competitor intelligence for the Voice Library (PRD Fase 2).

The daily full scan of the Indonesian trending list is split into steps so one call stays within
the serverless time limit. Only the latest two full scans are kept, plus small daily statistics.
"""
import csv
import io
import json
import time

from voice_intel import (NS, SyncError, api_get, compact_row, load_config, pairs, parse_snaps, primary,
                         resolve_period, shift, span, tracked_ids, wib_day)

MAX_PAGES = 120
STEP_BUDGET = 50
# Deep pages of the trending list answer slowly (8+ seconds around page 50), so allow long requests
# and never start one that could run past the 60-second function limit.
REQUEST_TIMEOUT = 25
RESCAN_GAP = 20 * 3600
SCAN_STALE = 3 * 3600
MODES = {"trending": "Trending", "added": "Added users terbanyak", "c7": "Karakter 7 hari terbanyak",
         "c1y": "Karakter 12 bulan terbanyak", "growth_added": "Added users tumbuh tercepat",
         "growth_c7": "Karakter tumbuh tercepat", "gainers": "Rank naik terbanyak", "losers": "Rank turun terbanyak",
         "new": "Baru rilis (30 hari)"}
AGES = {"0-7": (0, 7), "8-30": (8, 30), "31-90": (31, 90), "90+": (91, None)}
MOVE_LIMIT = 50


# ---------- daily full scan ----------

def market_step(redis, key, *, now=None, fetch=None, budget=STEP_BUDGET, restart=False):
    """Fetch as many trending pages as fit in `budget` seconds, then finish the scan when the list ends."""
    now = int(now or time.time())
    if not key:
        return {"status": "error", "error": "ELEVENLABS_API_KEY belum diatur di server."}
    if not redis(["SET", NS + "mscan:lock", now, "EX", 90, "NX"]):
        return {"status": "busy"}
    try:
        state = json.loads(redis(["GET", NS + "mscan"]) or "null")
        running = bool(state) and not state.get("done") and now - state["started"] <= SCAN_STALE
        if not running:
            if state and state.get("done") and (not restart or now - state.get("finished", 0) < RESCAN_GAP):
                return {"status": "done", "t": state.get("finished"), "pages": state["next"]}
            state = {"started": now, "next": 0, "done": False, "total": None, "requests": 0}
            redis(["DEL", NS + "mscan:rows"])
        cfg = load_config(redis)
        began = time.monotonic()
        slowest = 0.0
        fetch = fetch or (lambda params: api_get(key, params, began + budget,
                                                 timeout=max(5, min(REQUEST_TIMEOUT, budget - 2))))
        try:
            while True:
                started = time.monotonic()
                data = fetch({"language": cfg["language"], "sort": "trending", "page_size": 100, "page": state["next"]})
                state["requests"] += 1
                if state["total"] is None and isinstance(data.get("total_count"), int):
                    state["total"] = data["total_count"]
                rows = [compact_row(r) for r in data["voices"]]
                page = state["next"]
                state["next"] += 1
                redis([["HSET", NS + "mscan:rows", page, json.dumps(rows)], ["SET", NS + "mscan", json.dumps(state)]],
                      pipeline=True)
                if data.get("has_more") is not True or not rows or state["next"] >= MAX_PAGES:
                    return finalize(redis, state, now)
                # Stop before a page as slow as the slowest so far could overrun the budget.
                slowest = max(slowest, time.monotonic() - started)
                if time.monotonic() - began + max(slowest * 1.5, 2) >= budget:
                    break
        except SyncError as exc:
            redis(["SET", NS + "mscan", json.dumps(state)])
            return {"status": "error", "error": str(exc), "next": state["next"]}
        except (KeyError, TypeError, AttributeError):
            redis(["SET", NS + "mscan", json.dumps(state)])
            return {"status": "error", "error": "Format respons ElevenLabs tidak sesuai dugaan.", "next": state["next"]}
        redis(["SET", NS + "mscan", json.dumps(state)])
        return {"status": "continue", "next": state["next"], "requests": state["requests"]}
    finally:
        redis(["DEL", NS + "mscan:lock"])


def finalize(redis, state, now):
    pages = sorted(pairs(redis(["HGETALL", NS + "mscan:rows"])), key=lambda kv: int(kv[0]))
    seen, rows, duplicates = set(), [], 0
    for _, page in pages:
        for row in json.loads(page):
            if row[0] in seen:
                duplicates += 1
                continue
            seen.add(row[0])
            rows.append(row)
    previous = redis(["GET", NS + "market:latest"])
    prior = json.loads(previous) if previous else None
    stats, moves = market_stats(rows, prior, now, state["total"])
    stats.update(duplicates=duplicates, pages=state["next"], requests=state["requests"], started=state["started"])
    day = wib_day(now)
    commands = []
    if previous:
        commands.append(["RENAME", NS + "market:latest", NS + "market:prev"])
    state.update(done=True, finished=now)
    commands += [["SET", NS + "market:latest", json.dumps({"t": now, "total": state["total"], "rows": rows})],
                 ["HSET", NS + "market:stats", day, json.dumps(stats)],
                 ["HSET", NS + "market:moves", day, json.dumps(moves)],
                 ["DEL", NS + "mscan:rows"], ["SET", NS + "mscan", json.dumps(state)]]
    redis(commands, pipeline=True)
    return {"status": "done", "t": now, "scanned": len(rows), "duplicates": duplicates, "pages": state["next"]}


def market_stats(rows, prior, now, total):
    def age(row):
        return (now - row[5]) / 86400 if isinstance(row[5], (int, float)) else None

    def average(values):
        values = [v for v in values if v is not None]
        return sum(values) / len(values) if values else None
    today = wib_day(now)
    stats = {"t": now, "total": total, "scanned": len(rows),
             "new_today": sum(1 for r in rows if isinstance(r[5], (int, float)) and wib_day(r[5]) == today),
             "new_week": sum(1 for r in rows if isinstance(r[5], (int, float)) and now - r[5] <= 7 * 86400),
             "high_quality": sum(1 for r in rows if r[6] == "high_quality"),
             "avg_age_top10": average(age(r) for r in rows[:10]), "avg_age_top100": average(age(r) for r in rows[:100]),
             "turnover": {}, "compared_to": prior["t"] if prior else None}
    moves = {"entered_top10": [], "left_top10": [], "entered_top100": [], "left_top100": [], "gainers": [], "losers": []}
    if not prior:
        return stats, moves
    before = prior["rows"]
    rank_before = {r[0]: i for i, r in enumerate(before, 1)}
    rank_now = {r[0]: i for i, r in enumerate(rows, 1)}
    for n in (10, 50, 100):
        left = {r[0] for r in before[:n]} - {r[0] for r in rows[:n]}
        stats["turnover"][f"top{n}"] = 100 * len(left) / n if len(before) >= n else None
    for n in (10, 100):
        moves[f"entered_top{n}"] = [[r[0], r[1], rank_before.get(r[0]), i] for i, r in enumerate(rows[:n], 1)
                                    if rank_before.get(r[0], n + 1) > n]
        moves[f"left_top{n}"] = [[r[0], r[1], i, rank_now.get(r[0])] for i, r in enumerate(before[:n], 1)
                                 if rank_now.get(r[0], n + 1) > n]
    changes = [[r[0], r[1], rank_before[r[0]], i] for i, r in enumerate(rows, 1) if r[0] in rank_before]
    moves["gainers"] = sorted((c for c in changes if c[2] - c[3] > 50), key=lambda c: c[3] - c[2])[:MOVE_LIMIT]
    moves["losers"] = sorted((c for c in changes if c[3] - c[2] > 50), key=lambda c: c[2] - c[3])[:MOVE_LIMIT]
    stats["big_moves"] = len([c for c in changes if abs(c[2] - c[3]) > 50])
    return stats, moves


# ---------- leaderboard ----------

def load_market(redis):
    latest, prev, wide, top = redis([["GET", NS + "market:latest"], ["GET", NS + "market:prev"],
                                     ["GET", NS + "top500"], ["GET", NS + "top100"]], pipeline=True)
    if latest:
        data = json.loads(latest)
        return {"scope": "full", "t": data["t"], "total": data["total"], "rows": data["rows"],
                "prev": json.loads(prev) if prev else None}
    if wide:
        data = json.loads(wide)
        return {"scope": "top500", "t": data["t"], "total": data["total"], "rows": data["rows"], "prev": None}
    if top:
        data = json.loads(top)
        rows = [[v["id"], v["name"], v["added"], v["c7"], v["c1y"], v["published"], v["category"], "", None]
                for v in data["voices"]]
        return {"scope": "top100", "t": data["t"], "total": data["total"], "rows": rows, "prev": None}
    return {"scope": "none", "t": None, "total": None, "rows": [], "prev": None}


def entries(market, now):
    before = {}
    if market["prev"]:
        before = {r[0]: (i, r) for i, r in enumerate(market["prev"]["rows"], 1)}
    out = []
    for rank, row in enumerate(market["rows"], 1):
        old = before.get(row[0])

        def delta(index):
            return row[index] - old[1][index] if old and isinstance(row[index], int) and isinstance(old[1][index], int) else None
        out.append({"rank": rank, "id": row[0], "name": row[1], "added": row[2], "c7": row[3], "c1y": row[4],
                    "published": row[5], "age_days": (now - row[5]) / 86400 if isinstance(row[5], (int, float)) else None,
                    "category": row[6], "languages": row[7], "free": row[8],
                    "prev_rank": old[0] if old else None, "rank_change": old[0] - rank if old else None,
                    "added_change": delta(2), "c7_change": delta(3)})
    return out


def leaderboard(redis, params, *, now=None):
    now = int(now or time.time())
    mode = params.get("mode") or "trending"
    if mode not in MODES:
        raise ValueError("Mode leaderboard tidak dikenal.")
    market = load_market(redis)
    rows = entries(market, now)
    query = (params.get("q") or "").strip().casefold()[:60]
    if query:
        rows = [r for r in rows if query in r["name"].casefold() or query == r["id"].casefold()]
    if params.get("category"):
        rows = [r for r in rows if r["category"] == params["category"]]
    if params.get("lang"):
        rows = [r for r in rows if params["lang"] in (r["languages"] or "").split(",")]
    if params.get("age"):
        if params["age"] not in AGES:
            raise ValueError("Filter umur tidak dikenal.")
        low, high = AGES[params["age"]]
        rows = [r for r in rows if r["age_days"] is not None and low <= r["age_days"] < (high + 1 if high else 10 ** 9)]
    keys = {"added": "added", "c7": "c7", "c1y": "c1y", "growth_added": "added_change", "growth_c7": "c7_change",
            "gainers": "rank_change"}
    if mode in keys:
        rows = [r for r in rows if isinstance(r[keys[mode]], (int, float)) and (mode != "gainers" or r[keys[mode]] > 0)]
        rows.sort(key=lambda r: (-r[keys[mode]], r["rank"]))
    elif mode == "losers":
        rows = sorted((r for r in rows if isinstance(r["rank_change"], int) and r["rank_change"] < 0),
                      key=lambda r: (r["rank_change"], r["rank"]))
    elif mode == "new":
        rows = sorted((r for r in rows if r["age_days"] is not None and r["age_days"] <= 30),
                      key=lambda r: (-r["published"], r["rank"]))
    return market, rows


def leaderboard_page(redis, params, *, now=None):
    now = int(now or time.time())
    market, rows = leaderboard(redis, params, now=now)
    try:
        page = max(1, int(params.get("page") or 1))
        per = min(100, max(10, int(params.get("per") or 50)))
    except ValueError:
        raise ValueError("Halaman tidak valid.") from None
    pages = max(1, -(-len(rows) // per))
    page = min(page, pages)
    flat_stats, moves_today = redis([["HGETALL", NS + "market:stats"], ["HGET", NS + "market:moves", wib_day(market["t"])
                                     if market["t"] else "-"]], pipeline=True)
    stats = {d: json.loads(v) for d, v in pairs(flat_stats)}
    cfg = load_config(redis)
    return {"scope": market["scope"], "t": market["t"], "total": market["total"], "scanned": len(market["rows"]),
            "compared_to": market["prev"]["t"] if market["prev"] else None, "mode": params.get("mode") or "trending",
            "modes": MODES, "count": len(rows), "page": page, "pages": pages, "per": per,
            "rows": rows[(page - 1) * per: page * per],
            "categories": sorted({r[6] for r in market["rows"] if r[6]}),
            "languages": sorted({code for r in market["rows"] for code in (r[7] or "").split(",") if code}),
            "latest_stats": stats.get(wib_day(market["t"])) if market["t"] and market["scope"] == "full" else None,
            "moves": json.loads(moves_today) if moves_today else None, "history": stats,
            "watchlist": tracked_ids(cfg), "primary": primary(cfg)["id"]}


def leaderboard_csv(redis, params, *, now=None):
    market, rows = leaderboard(redis, params, now=now)
    out = io.StringIO()
    writer = csv.writer(out)
    columns = ["rank", "id", "name", "added", "c7", "c1y", "age_days", "category", "languages", "prev_rank",
               "rank_change", "added_change", "c7_change"]
    writer.writerow(columns)
    for r in rows:
        writer.writerow([round(r[c], 1) if c == "age_days" and r[c] is not None else r[c] for c in columns])
    return out.getvalue().encode("utf-8-sig")


# ---------- search & competitors ----------

def search(redis, key, query, *, fetch=None):
    query = (query or "").strip()[:60]
    if len(query) < 2:
        raise ValueError("Ketik minimal 2 huruf atau voice ID.")
    if not key:
        raise ValueError("ELEVENLABS_API_KEY belum diatur di server.")
    cfg = load_config(redis)
    deadline = time.monotonic() + 15
    fetch = fetch or (lambda params: api_get(key, params, deadline))
    try:
        data = fetch({"search": query, "language": cfg["language"], "page_size": 30})
        records = data["voices"]
    except SyncError as exc:
        raise ValueError(str(exc)) from None
    except (KeyError, TypeError):
        raise ValueError("Format respons ElevenLabs tidak sesuai dugaan.") from None
    market = load_market(redis)
    ranks = {r[0]: i for i, r in enumerate(market["rows"], 1)}
    watched = set(tracked_ids(cfg))
    found = []
    for record in records:
        row = compact_row(record)
        found.append({"id": row[0], "name": row[1], "added": row[2], "c7": row[3], "c1y": row[4], "published": row[5],
                      "category": row[6], "languages": row[7], "rank": ranks.get(row[0]),
                      "rank_scope": market["scope"], "watched": row[0] in watched})
    return {"query": query, "results": found}


def competitors(redis, *, period="30d", start=None, end=None, now=None):
    now = int(now or time.time())
    cfg = load_config(redis)
    main = primary(cfg)
    ids = tracked_ids(cfg)
    names = {main["id"]: main["name"], **{w["id"]: w["name"] for w in cfg["watchlist"]}}
    today = wib_day(now)
    first, last = resolve_period(period, start, end, today, main["published_at"][:10])
    days = span(first, last)
    raw_days = sorted(set(d for d in days[-7:]) | {today, shift(today, -1)})
    commands = []
    for identity in ids:
        commands += [["GET", NS + "meta:" + identity], ["GET", NS + "best:" + identity],
                     ["HGETALL", NS + "daily:" + identity]]
        commands += [["HGETALL", f"{NS}snap:{identity}:{d}"] for d in raw_days]
    results = redis(commands, pipeline=True)
    width = 3 + len(raw_days)
    voices = []
    for n, identity in enumerate(ids):
        chunk = results[n * width:(n + 1) * width]
        meta = json.loads(chunk[0]) if chunk[0] else {}
        best = json.loads(chunk[1]) if chunk[1] else None
        daily = {d: json.loads(v) for d, v in pairs(chunk[2])}
        snaps = [s for flat in chunk[3:] for s in parse_snaps(flat)]
        latest = meta.get("snapshot") or (snaps[-1] if snaps else None)

        def ago(field, seconds=86400):
            if not latest or latest.get(field) is None:
                return None
            options = [s for s in snaps if s.get(field) is not None and abs(latest["t"] - s["t"] - seconds) <= 5400]
            if not options:
                return None
            then = min(options, key=lambda s: abs(latest["t"] - s["t"] - seconds))
            return latest[field] - then[field]
        published = meta.get("date_unix")
        voices.append({
            "id": identity, "name": meta.get("name") or names.get(identity) or identity, "primary": identity == main["id"],
            "rank": latest.get("rank") if latest else None, "flag": latest.get("flag") if latest else None,
            "rank_change_24h": -ago("rank") if ago("rank") is not None else None,
            "best_rank": best["rank"] if best else None, "added": latest.get("added") if latest else None,
            "new_24h": ago("added"), "c7": latest.get("c7") if latest else None, "c1y": latest.get("c1y") if latest else None,
            "c1y_24h": ago("c1y"), "age_days": (now - published) / 86400 if isinstance(published, (int, float)) else None,
            "category": meta.get("category"), "languages": [v.get("language") for v in meta.get("verified_languages") or []],
            "updated": latest["t"] if latest else None, "notes": next((w.get("notes") for w in cfg["watchlist"] if w["id"] == identity), ""),
            "daily": [daily[d] for d in days if d in daily],
            "snaps": [[s["t"], s.get("rank"), s.get("added"), s.get("c7")] for s in snaps if first <= wib_day(s["t"]) <= last],
        })
    return {"generated": now, "today": today, "period": {"key": period, "from": first, "to": last,
                                                         "raw_from": max(first, days[-7] if len(days) >= 7 else first)},
            "voices": voices}
