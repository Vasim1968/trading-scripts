# score_movers.py  v1.8 - quality / move / data rules for the PRE and POST movers. Fetches nothing.
# v1.8 (29 Dec 2026), asked for by the owner: near misses are a CAUTION in the flags, not a removal, as in the shortlist
#       since v1.13. (1) A profitable company that misses only the ROE, free-cash-flow or debt test stays in. (2) A spread
#       of 1% to 3% stays in; over 3% is still out. Clean names are placed before names with a caution. Still out: losing
#       money, under $2B, figures that cannot be read, an old print, or a feed that is not real-time.
# v1.7: banks, insurers, brokers and asset managers (is_financial) skip the free-cash-flow test as well as the debt
#       test: a bank's free cash flow is n/a or negative by the nature of the business (JPM n/a, GS negative).
# v1.6: a company whose equity is negative (book value per share below zero, usually from buybacks) is no longer
#       failed on ROE, which has no meaning there - the scanner's and the shortlist's rule. Every other test stays.
# v1.5: wider net - $2B+ (was $10B), spread up to 1% (was 0.75%), 10 a side (was 8).
# Usage:  python3 score_movers.py candidates.json results.json
import json
import sys

MIN_MOVE_PCT = 2.0
WIDE_SPREAD_PCT = 1.0                   # above this a caution
MAX_SPREAD_PCT = 3.0                    # above this it is out
MAX_PRINT_AGE_MIN = 45
MIN_MKT_CAP_B = 2.0
MIN_ROE_PCT = 10.0
MIN_INT_COVERAGE = 4.0
MAX_DEBT_EBITDA = 2.5
MAX_REASON_AGE_H = 24
NEAR_HIGH_PCT = 3.0
NEAR_LOW_PCT = 3.0
MAX_PER_SIDE = 10

def num(x):
  if x is None:
    return None
  if isinstance(x, (int, float)):
    return float(x)
  s = str(x).strip().replace(",", "").replace("$", "").replace("%", "")
  s = s.replace("−", "-").replace("–", "-").replace("—", "-")
  s = s.rstrip("xX").strip()
  if s.lower() in ("", "n/a", "na", "none", "-", "--"):
    return None
  neg = s.startswith("(") and s.endswith(")")
  if neg:
    s = s[1:-1].strip()
  scale = {"T": 1000.0, "B": 1.0, "M": 0.001, "K": 0.000001}
  mult = 1.0
  if s[-1:].upper() in scale:
    mult = scale[s[-1:].upper()]
    s = s[:-1].strip()
  try:
    v = float(s) * mult
  except ValueError:
    raise ValueError(f"unreadable value {x!r}")
  return -v if neg else v

def quality_check(c):
  # returns (reasons to leave it out, near misses that are only a caution)
  fails, soft = [], []
  cap = num(c.get("mktcap_b"))
  if cap is None or cap < MIN_MKT_CAP_B:
    fails.append(f"market cap {cap}B < {MIN_MKT_CAP_B}B")
  pm = num(c.get("profit_margin_pct"))
  if pm is None or pm <= 0:
    fails.append(f"not profitable (margin {pm}%)")
  om = num(c.get("operating_margin_pct"))
  if om is None or om <= 0:
    fails.append("operating margin n/a" if om is None else f"operating loss (operating margin {om}%)")
  fcf = num(c.get("fcf_ttm_b"))
  if not c.get("is_financial", False) and (fcf is None or fcf <= 0):
    (fails if fcf is None else soft).append("free cash flow unknown" if fcf is None else f"free cash flow negative ({fcf}B)")
  roe = num(c.get("roe_pct"))
  bvps = num(c.get("book_value_per_share"))
  if bvps is not None and bvps < 0:
    c["equity_note"] = "ROE n/a (negative equity): ROE test not applied"
  elif roe is None or roe < MIN_ROE_PCT:
    (fails if roe is None else soft).append("ROE unknown" if roe is None else f"ROE {roe}%, under {MIN_ROE_PCT:.0f}%")
  if not c.get("is_financial", False):
    cov = num(c.get("interest_coverage"))
    de = num(c.get("debt_ebitda"))
    debt_ok = (cov is None and de is None) or \
              (cov is not None and cov >= MIN_INT_COVERAGE) or \
              (de is not None and 0 <= de <= MAX_DEBT_EBITDA)
    if not debt_ok:
      soft.append(f"debt load (coverage {cov}x, debt/EBITDA {de})")
  return fails, soft

def data_check(c, live):
  fails, soft = [], []
  move = num(c.get("move_pct"))
  if move is None or abs(move) < MIN_MOVE_PCT:
    fails.append(f"move {move}% under {MIN_MOVE_PCT}%")
  bid, ask = num(c.get("bid")), num(c.get("ask"))
  if bid and ask and ask > bid:
    spread = (ask - bid) / ((ask + bid) / 2) * 100
    c["spread_pct"] = round(spread, 2)
    if live and spread > MAX_SPREAD_PCT:
      fails.append(f"spread {spread:.2f}% too wide")
    elif live and spread > WIDE_SPREAD_PCT:
      soft.append(f"wide spread {spread:.2f}%: check it has tightened after the open")
  if live:
    age = num(c.get("print_age_min"))
    if age is None or age > MAX_PRINT_AGE_MIN:
      fails.append(f"last print {age} min old")
  status = str(c.get("data_status") or "").strip().upper()
  if not status:
    c["price_check"] = "IBKR (feed status not returned)"
  elif status == "REALTIME":
    c["price_check"] = "IBKR real-time"
  else:
    c["price_check"] = f"IBKR {status}"
    if live:
      fails.append(f"IBKR data is {status}, not real-time")
  return fails, soft

def flags(c):
  out = []
  last, move = num(c.get("last")), num(c.get("move_pct")) or 0
  hi, lo = num(c.get("hi52")), num(c.get("lo52"))
  ma50, ma200 = num(c.get("ma50")), num(c.get("ma200"))
  if move > 0 and hi and last and last >= hi * (1 - NEAR_HIGH_PCT / 100):
    out.append("CHASE RISK: within 3% of 52-week high - wait for a retest")
  if move < 0 and lo and last and last <= lo * (1 + NEAR_LOW_PCT / 100):
    out.append("Near 52-week low - no floor yet")
  if last and ma50 and ma200:
    if move > 0 and last < ma50 and last < ma200:
      out.append("Counter-trend bounce: still below 50- and 200-day averages")
    if move < 0 and last > ma50 and last > ma200:
      out.append("Pullback inside an uptrend: above 50- and 200-day averages")
  p5 = num(c.get("perf_5d_pct"))
  if p5 is not None and abs(p5) >= 25:
    out.append(f"Extended: {p5:+.0f}% in 5 days")
  return out

def main(src, dst):
  data = json.load(open(src))
  live = data.get("mode", "live") == "live"
  qualified, filtered, no_reason = [], [], []
  for c in data["candidates"]:
    try:
      q, q_soft = quality_check(c)
      d, d_soft = data_check(c, live)
      c["cautions"] = q_soft + d_soft
      if q or d:
        c["why_filtered"] = q + d
        filtered.append(c)
        continue
      age = num(c.get("reason_age_h"))
      if not c.get("reason") or age is None or age > MAX_REASON_AGE_H:
        no_reason.append(c)
        continue
      c["flags"] = [f"CAUTION: {x}" for x in c["cautions"]] + flags(c)
      qualified.append(c)
    except ValueError as e:
      c["why_filtered"] = [f"data error: {e}"]
      filtered.append(c)
  up = sorted([c for c in qualified if num(c["move_pct"]) > 0],
              key=lambda c: (bool(c["cautions"]), -num(c["move_pct"])))[:MAX_PER_SIDE]
  down = sorted([c for c in qualified if num(c["move_pct"]) < 0],
                key=lambda c: (bool(c["cautions"]), num(c["move_pct"])))[:MAX_PER_SIDE]
  out = {"mode": data.get("mode"), "session": data.get("session"),
         "up": up, "down": down, "filtered_out": filtered,
         "no_clear_reason": no_reason,
         "counts": {"candidates": len(data["candidates"]), "up": len(up),
                    "down": len(down), "filtered": len(filtered),
                    "no_reason": len(no_reason),
                    "with_caution": sum(1 for c in up + down if c["cautions"])}}
  json.dump(out, open(dst, "w"), indent=2)
  print(json.dumps(out["counts"]))
  for side in ("up", "down"):
    for c in out[side]:
      print(f"{side.upper():4} {c['symbol']:6} {num(c['move_pct']):+6.2f}%  {c['price_check']}  {c.get('flags')}")
  for c in filtered:
    print(f"OUT  {c['symbol']:6} {c['why_filtered']}")
  for c in no_reason:
    print(f"NOREASON {c['symbol']} {c['cautions']}")

if __name__ == "__main__":
  if len(sys.argv) != 3:
    sys.exit("usage: python3 score_movers.py candidates.json results.json")
  main(sys.argv[1], sys.argv[2])
