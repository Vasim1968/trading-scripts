# smallcap_sim.py  v1.2  (24 Dec 2026)
# v1.2: (1) SETUP A STOP FIX. The written rule is "stop = lowest low of the 5 bars before entry", but for an entry in the first
#       five minutes the script only looked at bars since 9:30, and for an entry on the 9:30 bar it used that bar's own low,
#       which nobody can know at entry (lookahead), and could stop the trade on the spot. It now uses the 5 one-minute bars
#       before entry, pre-market bars included, as the rule says.
#       (2) PROVEN now needs a day-clustered t of 3.0 (was 2.0). The verdict is re-read every week, and with repeated looks
#       2.0 calls a no-edge setup PROVEN about 1 time in 10; 3.0 does so under 1 time in 100. No other rule changed.
# v1.1, asked for by the owner: no trade size and no dollars. Results are in R only. Entries, stops, targets, costs in R and
# the verdict rule are the same as v1.0, so earlier R results stay comparable.
# Research Lab idea 9: small-cap momentum, Ross Cameron style, two fixed setups.
# What it does: reads one IBKR get_price_history file (1-minute bars, outside_rth true,
# period TWO_DAYS) for one stock and one date, and simulates two paper trades by fixed rules:
#   A  break of the pre-market high (9:30-10:29 entry)
#   B  first new-high candle after the first pullback that holds VWAP (9:31-10:29 entry)
# Both: stop clamped to 1%-10% of entry, target 2R, flat at 11:00, worst case when stop and
# target sit in the same bar, cost 1% of entry per round trip (small-cap spread and slippage).
# Usage: python3 smallcap_sim.py BARS.json YYYY-MM-DD   -> prints one JSON line.
#        python3 smallcap_sim.py --weekly TRADES.json  -> verdict rows per setup and cut.
# Fails loudly: missing bars or a bad file print an "error" field, never a silent blank.
import json, sys
from datetime import datetime, time
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
COST = 0.01
MIN_RISK, MAX_RISK = 0.01, 0.10
PROVEN_T = 3.0


def load(path, day):
    d = json.load(open(path))
    need = ("time", "open", "high", "low", "close", "volume")
    if not all(k in d for k in need):
        raise ValueError("bars file missing fields: " + ",".join(k for k in need if k not in d))
    bars = []
    for i, t in enumerate(d["time"]):
        ts = datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(NY)
        if ts.date().isoformat() == day:
            bars.append(dict(t=ts.time(), o=d["open"][i], h=d["high"][i], l=d["low"][i],
                             c=d["close"][i], v=d["volume"][i] or 0))
    return bars


def manage(rth, k, entry, stop):
    """Walk bars from the entry bar k. Returns (exit_reason, exit_price, exit_time)."""
    risk = entry - stop
    target = entry + 2 * risk
    for j in range(k, len(rth)):
        b = rth[j]
        if b["t"] >= time(11, 0):
            p = rth[j - 1]["c"]
            return "time 11:00", p, str(rth[j - 1]["t"])[:5]
        if b["l"] <= stop:
            p = min(stop, b["o"]) if j > k else stop      # gap through the stop fills at the open
            return "stop", p, str(b["t"])[:5]
        if j > k and b["h"] >= target:
            return "target", target, str(b["t"])[:5]
    last = rth[-1]
    return "time 11:00", last["c"], str(last["t"])[:5]


def result(rth, k, trig, stop_raw, setup):
    b = rth[k]
    entry = max(trig, b["o"])
    risk = min(max(entry - stop_raw, MIN_RISK * entry), MAX_RISK * entry)
    stop = entry - risk
    reason, px, t_exit = manage(rth, k, entry, stop)
    r_gross = (px - entry) / risk
    r_net = r_gross - COST * entry / risk
    return {"setup": setup, "entry_time": str(b["t"])[:5], "entry": round(entry, 4),
            "stop": round(stop, 4), "target": round(entry + 2 * risk, 4), "exit_reason": reason,
            "exit": round(px, 4), "exit_time": t_exit, "r_gross": round(r_gross, 3),
            "r_net": round(r_net, 3)}


def setup_a(pre, rth, pmh):
    trig = round(pmh + 0.01, 4)
    for k, b in enumerate(rth):
        if b["t"] >= time(10, 30):
            break
        if b["h"] >= trig:
            stop_raw = min(x["l"] for x in (pre + rth[:k])[-5:])
            return result(rth, k, trig, stop_raw, "A")
    return {"setup": "A", "exit_reason": "no trigger"}


def setup_b(rth):
    pv = vol = 0.0
    vwap = []
    for b in rth:
        pv += (b["h"] + b["l"] + b["c"]) / 3 * b["v"]
        vol += b["v"]
        vwap.append(pv / vol if vol else b["c"])
    for k in range(2, len(rth)):
        b = rth[k]
        if b["t"] >= time(10, 30):
            break
        hod_i = max(range(k), key=lambda i: rth[i]["h"])
        since = rth[hod_i + 1:k]
        if not since or not any(x["c"] < x["o"] for x in since):
            continue                                   # no pullback yet
        pb_low = min(x["l"] for x in since)
        if pb_low < vwap[k - 1]:
            continue                                   # pullback lost VWAP: not a clean setup
        trig = round(rth[k - 1]["h"] + 0.01, 4)
        if b["h"] >= trig and max(trig, b["o"]) > vwap[k - 1]:
            return result(rth, k, trig, pb_low, "B")
    return {"setup": "B", "exit_reason": "no trigger"}


def weekly(path):
    """--weekly: reads the Trades tab (Sheets get_values JSON or a plain list of rows, header
    first) and prints verdict rows per setup and cut. Only rows with qualifies = Y count."""
    d = json.load(open(path))
    rows = d.get("values", d) if isinstance(d, dict) else d
    head, body = rows[0], rows[1:]
    col = {h: i for i, h in enumerate(head)}
    get = lambda r, h: r[col[h]] if col[h] < len(r) else ""
    trades = []
    for r in body:
        if get(r, "qualifies") != "Y":
            continue
        for s in ("A", "B"):
            rn = get(r, s + "_R_net")
            if rn in ("", None):
                continue
            g = float(get(r, "gap_pct") or 0)
            trades.append(dict(day=get(r, "date"), setup=s, r=float(rn),
                               float20=get(r, "float_under_20m") == "Y",
                               news=get(r, "has_news") == "Y", big=g > 30))
    cuts = [("all", lambda t: True), ("float under 20M", lambda t: t["float20"]),
            ("float 20M+ or unknown", lambda t: not t["float20"]),
            ("with news", lambda t: t["news"]), ("no news", lambda t: not t["news"]),
            ("gap 10-30%", lambda t: not t["big"]), ("gap over 30%", lambda t: t["big"])]
    out = []
    for s in ("A", "B"):
        for name, f in cuts:
            ts = [t for t in trades if t["setup"] == s and f(t)]
            n = len(ts)
            if n == 0:
                out.append({"setup": s, "group": name, "trades": 0, "verdict": "no trades yet"})
                continue
            avg = sum(t["r"] for t in ts) / n
            byday = {}
            for t in ts:
                byday.setdefault(t["day"], []).append(t["r"])
            dm = [sum(v) / len(v) for v in byday.values()]
            if len(dm) > 1:
                m = sum(dm) / len(dm)
                sd = (sum((x - m) ** 2 for x in dm) / (len(dm) - 1)) ** 0.5
                tstat = m / (sd / len(dm) ** 0.5) if sd > 0 else float("nan")
            else:
                tstat = float("nan")
            if avg <= 0:
                v = "NOTHING THERE"
            elif tstat == tstat and tstat >= PROVEN_T:
                v = "PROVEN"
            else:
                v = "PROMISING"
            if name == "all" and n < 60:
                v = "TOO EARLY - %d of 60 (leans %s)" % (n, "up" if avg > 0 else "down")
            elif name != "all" and n < 60:
                v = "small sample (%d) - %s" % (n, v)
            out.append({"setup": s, "group": name, "trades": n,
                        "win_pct": round(100 * sum(t["r"] > 0 for t in ts) / n, 1),
                        "avg_R_net": round(avg, 3),
                        "t_day_clustered": None if tstat != tstat else round(tstat, 2),
                        "total_R_net": round(sum(t["r"] for t in ts), 2), "verdict": v})
    print(json.dumps({"qualifying_trades": len(trades), "rows": out}))


def main():
    if sys.argv[1] == "--weekly":
        return weekly(sys.argv[2])
    path, day = sys.argv[1], sys.argv[2]
    out = {"date": day}
    try:
        bars = load(path, day)
        pre = [b for b in bars if time(4, 0) <= b["t"] < time(9, 30)]
        rth = [b for b in bars if time(9, 30) <= b["t"] < time(16, 0)]
        out["pre_bars"], out["rth_bars"] = len(pre), len(rth)
        if not pre or len(rth) < 30:
            out["error"] = "not enough bars (pre %d, rth %d)" % (len(pre), len(rth))
        else:
            out["pm_vol_to_0852"] = int(sum(b["v"] for b in pre if b["t"] < time(8, 53)))
            out["pmh"] = max(b["h"] for b in pre)
            out["open"] = rth[0]["o"]
            out["A"] = setup_a(pre, rth, out["pmh"])
            out["B"] = setup_b(rth)
    except Exception as e:                             # fail loudly
        out["error"] = "%s: %s" % (type(e).__name__, e)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
