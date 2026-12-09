"""Notifications for Voice Intelligence: rules after each snapshot, CSV import or payout change.

Every notification is kept in the dashboard history. Telegram delivery is optional and only runs when
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set on the server.
"""
from datetime import datetime
import json
import os
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from voice_intel import NS, WIB, load_config, pairs, parse_snaps, primary, shift, wib_day

RULES = {
    "top100": "Masuk top 100", "top50": "Masuk top 50", "top10": "Masuk top 10", "top6": "Masuk top 6",
    "exit_top10": "Keluar dari top 10", "rank_move": "Rank berubah ≥ ambang posisi dalam 24 jam",
    "added_milestone": "Added users tembus kelipatan", "chars_milestone": "Karakter 12 bulan tembus kelipatan",
    "revenue_target": "Target pendapatan harian tercapai", "revenue_drop": "Pendapatan turun ≥ ambang % dari rata-rata 7 hari",
    "payout_status": "Status payout berubah", "sync_failed": "Sinkronisasi gagal ≥ ambang kali berturut-turut",
    "competitor_move": "Kompetitor berubah ≥ ambang posisi dalam 24 jam",
    "daily_summary": "Ringkasan harian (mulai 07.00 WIB)", "weekly_summary": "Ringkasan mingguan (Senin mulai 07.00 WIB)",
}
MOVE_COOLDOWN = 6 * 3600
HISTORY = 500


MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")


def number(value):
    return f"{value:,.0f}".replace(",", ".")


def dollars(value):
    return "$" + f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def tanggal(iso):
    year, month, day = (int(part) for part in iso.split("-"))
    return f"{day} {MONTHS[month - 1]} {year}"


def telegram_configured():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def send_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return "in-app"
    body = urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    try:
        with urlopen(Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body), timeout=5) as response:
            return "sent" if json.load(response).get("ok") else "failed"
    except (OSError, ValueError):
        return "failed"


def load_state(redis):
    state = json.loads(redis(["GET", NS + "notif:state"]) or "{}")
    state.setdefault("sent", {})
    state.setdefault("flags", {})
    return state


def save_state(redis, state):
    redis(["SET", NS + "notif:state", json.dumps(state)])


def push(redis, cfg, state, kind, title, message, *, now, mark=None, voice=None, force=False, cooldown=None):
    rule = cfg["notifications"]["rules"].get(kind)
    if kind != "test" and (not rule or not rule.get("enabled")):
        return None
    mark = mark or kind
    wait = cfg["notifications"]["cooldown_minutes"] * 60 if cooldown is None else cooldown
    if not force and now - state["sent"].get(mark, 0) < wait:
        return None
    delivery = send_telegram(f"{title}\n{message}")
    item = {"id": f"{now}-{mark}", "t": now, "type": kind, "title": title, "message": message, "voice": voice,
            "delivery": delivery}
    redis([["LPUSH", NS + "notif", json.dumps(item)], ["LTRIM", NS + "notif", 0, HISTORY - 1],
           ["INCR", NS + "notif:count"]], pipeline=True)
    state["sent"][mark] = now
    return item


def snapshots_around(redis, identity, now):
    today, before = redis([["HGETALL", f"{NS}snap:{identity}:{wib_day(now)}"],
                           ["HGETALL", f"{NS}snap:{identity}:{shift(wib_day(now), -1)}"]], pipeline=True)
    return parse_snaps(before) + parse_snaps(today)


def day_ago(snaps, latest, field):
    options = [s for s in snaps if s.get(field) is not None and abs(latest["t"] - s["t"] - 86400) <= 5400]
    return min(options, key=lambda s: abs(latest["t"] - s["t"] - 86400)) if options else None


def after_collect(redis, entry, *, now=None):
    """Check every rule that depends on a fresh snapshot. Returns the notifications created."""
    if entry.get("status") not in ("ok", "partial", "error"):
        return []
    now = int(now or entry.get("t") or time.time())
    cfg = load_config(redis)
    rules = cfg["notifications"]["rules"]
    state = load_state(redis)
    made = []

    def note(*args, **kwargs):
        item = push(redis, cfg, state, *args, now=now, **kwargs)
        if item:
            made.append(item)
    if entry["status"] == "error":
        state["fail_streak"] = state.get("fail_streak", 0) + 1
        if state["fail_streak"] >= rules["sync_failed"]["threshold"] and not state.get("fail_notified"):
            note("sync_failed", "Sinkronisasi Voice Library gagal",
                 f"{state['fail_streak']} kali berturut-turut. {entry.get('error') or ''}".strip(), force=True)
            state["fail_notified"] = True
    else:
        state["fail_streak"], state["fail_notified"] = 0, False
    main = primary(cfg)
    raw = redis(["GET", NS + "meta:" + main["id"]])
    latest = json.loads(raw)["snapshot"] if raw else None
    if latest and entry["status"] != "error":
        rank = latest.get("rank")
        for level in (100, 50, 10, 6):
            inside = rank is not None and rank <= level
            was = state["flags"].get(f"top{level}")
            if was is False and inside:
                note(f"top{level}", f"Ucan masuk top {level}!", f"Trending rank sekarang #{rank}.", force=True)
            if level == 10 and was and not inside:
                note("exit_top10", "Ucan keluar dari top 10",
                     f"Trending rank sekarang {'#' + str(rank) if rank else 'di luar jangkauan pemindaian'}.", force=True)
            state["flags"][f"top{level}"] = inside
        snaps = snapshots_around(redis, main["id"], latest["t"])
        then = day_ago(snaps, latest, "rank")
        if rank and then and abs(then["rank"] - rank) >= rules["rank_move"]["threshold"]:
            word = "naik" if rank < then["rank"] else "turun"
            note("rank_move", f"Rank Ucan {word} {abs(then['rank'] - rank)} posisi",
                 f"Dalam 24 jam: #{then['rank']} → #{rank}.", cooldown=MOVE_COOLDOWN)
        for kind, field, label in (("added_milestone", "added", "added users"), ("chars_milestone", "c1y", "karakter 12 bulan")):
            value, step = latest.get(field), rules[kind]["threshold"]
            if not isinstance(value, int) or step <= 0:
                continue
            reached = int(value // step * step)
            previous = state.get(kind)
            if previous is not None and reached > previous:
                note(kind, f"Ucan tembus {number(reached)} {label}", f"Sekarang {number(value)} {label}.", force=True)
            state[kind] = reached if previous is None else max(previous, reached)
        for watched in cfg["watchlist"]:
            meta = redis(["GET", NS + "meta:" + watched["id"]])
            if not meta:
                continue
            other = json.loads(meta)["snapshot"]
            past = day_ago(snapshots_around(redis, watched["id"], other["t"]), other, "rank")
            if other.get("rank") and past and abs(past["rank"] - other["rank"]) >= rules["competitor_move"]["threshold"]:
                word = "naik" if other["rank"] < past["rank"] else "turun"
                note("competitor_move", f"{watched['name']} {word} {abs(past['rank'] - other['rank'])} posisi",
                     f"Dalam 24 jam: #{past['rank']} → #{other['rank']}.", mark="competitor_move:" + watched["id"],
                     voice=watched["id"], cooldown=MOVE_COOLDOWN)
    local = datetime.fromtimestamp(now, WIB)
    today = local.date().isoformat()
    if local.hour >= 7 and state.get("daily") != today:
        note("daily_summary", f"Ringkasan kemarin ({tanggal(shift(today, -1))})", summary(redis, main["id"], shift(today, -1), 1),
             force=True)
        state["daily"] = today
    if local.weekday() == 0 and local.hour >= 7 and state.get("weekly") != today:
        note("weekly_summary", f"Ringkasan 7 hari ({tanggal(shift(today, -7))} s.d. {tanggal(shift(today, -1))})",
             summary(redis, main["id"], shift(today, -1), 7), force=True)
        state["weekly"] = today
    save_state(redis, state)
    return made


def earnings_by_day(redis, identity):
    flat, partial = redis([["HGETALL", NS + "csv:earnings"], ["HGETALL", NS + "csv:partial"]], pipeline=True)
    totals = {}
    for field, value in pairs(flat):
        owner, day, _, _ = field.split("|", 3)
        if owner == identity:
            totals[day] = totals.get(day, 0.0) + float(value)
    flagged = {field.split("|", 1)[1] for field, _ in pairs(partial) if field.startswith("earnings|")}
    return totals, flagged


def summary(redis, identity, last, days):
    first = shift(last, -(days - 1))
    daily = {d: json.loads(v) for d, v in pairs(redis(["HGETALL", NS + "daily:" + identity]))}
    rows = [daily[d] for d in sorted(daily) if first <= d <= last]
    totals, flagged = earnings_by_day(redis, identity)
    money = [totals[d] for d in sorted(totals) if first <= d <= last]
    parts = []
    if rows:
        ranks = [r["best"] for r in rows if r.get("best")]
        if rows[-1].get("closing_rank"):
            parts.append(f"rank tutup #{rows[-1]['closing_rank']}" + (f" (terbaik #{min(ranks)})" if ranks else ""))
        if isinstance(rows[0].get("added_open"), int) and isinstance(rows[-1].get("added_close"), int):
            parts.append(f"+{number(rows[-1]['added_close'] - rows[0]['added_open'])} added users")
    if money:
        partial = any(d in flagged for d in totals if first <= d <= last)
        parts.append(f"pendapatan {dollars(sum(money))}" + (" (sebagian hari)" if partial else "") +
                     (f" dari {len(money)} hari" if days > 1 else ""))
    text = ", ".join(parts)
    return text[0].upper() + text[1:] + "." if parts else "Belum ada data untuk periode ini."


def after_import(redis, result, *, now=None):
    """Rules that depend on earnings CSV: target reached and a sharp drop, once per complete day."""
    if result.get("type") != "earnings":
        return []
    now = int(now or time.time())
    cfg = load_config(redis)
    rules = cfg["notifications"]["rules"]
    state = load_state(redis)
    totals, flagged = earnings_by_day(redis, primary(cfg)["id"])
    today = wib_day(now)
    complete = sorted(d for d in totals if d not in flagged and d < today)
    reached, dropped = set(state.get("revenue_target_days", [])), set(state.get("revenue_drop_days", []))
    made = []
    target = cfg["targets"]["earnings"][1]
    for i, day in enumerate(complete):
        if not result["from"] <= day <= result["to"]:
            continue
        value = totals[day]
        if value >= target and day not in reached:
            item = push(redis, cfg, state, "revenue_target", f"Target pendapatan {tanggal(day)} tercapai",
                        f"{dollars(value)} dari target {dollars(target)}.", now=now, mark="revenue_target:" + day, force=True)
            reached.add(day)
            made += [item] if item else []
        before = [totals[d] for d in complete[max(0, i - 7):i]]
        if len(before) >= 3 and day not in dropped:
            average = sum(before) / len(before)
            if average > 0 and value < average * (1 - rules["revenue_drop"]["threshold"] / 100):
                item = push(redis, cfg, state, "revenue_drop", f"Pendapatan {tanggal(day)} turun tajam",
                            f"{dollars(value)}, {100 * (1 - value / average):.0f}% di bawah rata-rata 7 hari ({dollars(average)}).",
                            now=now, mark="revenue_drop:" + day, force=True)
                dropped.add(day)
                made += [item] if item else []
    state["revenue_target_days"] = sorted(reached)[-90:]
    state["revenue_drop_days"] = sorted(dropped)[-90:]
    save_state(redis, state)
    return made


def payout_changed(redis, old_status, payout, *, now=None):
    if not old_status or old_status == payout["status"]:
        return None
    cfg = load_config(redis)
    state = load_state(redis)
    item = push(redis, cfg, state, "payout_status", f"Payout {payout['payout_id']}: {old_status} → {payout['status']}",
                f"Net {dollars(payout['net_amount'])[1:]} {payout['currency']}.", now=int(now or time.time()),
                mark=f"payout:{payout['payout_id']}:{payout['status']}", force=True)
    save_state(redis, state)
    return item


def overview(redis):
    items, count, read = redis([["LRANGE", NS + "notif", 0, 99], ["GET", NS + "notif:count"],
                                ["GET", NS + "notif:read_count"]], pipeline=True)
    cfg = load_config(redis)
    items = items or []
    unread = unread_count(count, read, len(items))
    history = [dict(json.loads(item), unread=i < unread) for i, item in enumerate(items)]
    return {"items": history, "unread": unread, "rules": cfg["notifications"]["rules"],
            "labels": RULES, "cooldown_minutes": cfg["notifications"]["cooldown_minutes"],
            "telegram": telegram_configured()}


def unread_count(count, read, available):
    return max(0, min(available, int(count or 0) - int(read or 0)))


def mark_read(redis):
    redis(["SET", NS + "notif:read_count", redis(["GET", NS + "notif:count"]) or 0])


def send_test(redis, *, now=None):
    cfg = load_config(redis)
    state = load_state(redis)
    item = push(redis, cfg, state, "test", "Tes notifikasi Voice Intelligence",
                "Kalau pesan ini sampai, notifikasi udah nyambung.", now=int(now or time.time()), force=True)
    save_state(redis, state)
    return item
