# position_guard.py  v1.0 (23 Dec 2026) - open positions against the owner's own trade record.
# Usage: python3 position_guard.py guard_input.json guard.json
# Input: {"today": "YYYY-MM-DD", "account_usd": n, "positions": [{"symbol","position","market_price","average_price"}],
#         "trades": [IBKR trades, as returned: symbol, side, size, trade_time (UTC)], "chips": [symbols counted as one theme]}
# Rules (from a replay of 515 lots in 2026; PROMISING, one year of data, so a hint and never an order):
#   RED on the day it was bought ........ OUT BEFORE THE CLOSE
#   RED and already held overnight ...... OUT NOW
#   GREEN, up to 2 nights ............... HOLD
#   GREEN, 3 nights or more ............. TAKE PROFIT OR TIGHTEN THE STOP
# A position with no opening trade in the record is treated as held 3 nights or more, and says so.
import json
import sys
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
MAX_THEME, MAX_ALL = 50.0, 80.0      # % of the account held overnight before a warning


def open_date(sym, qty, trades):
  # walks back from today's position to the buys (or short sales) that are still open; the oldest one dates it
  need, first = abs(qty), None
  sign = 1 if qty > 0 else -1
  rows = [t for t in trades if t.get('symbol') == sym and t.get('side') in ('BUY', 'SELL')]
  lots = []
  for t in sorted(rows, key=lambda t: t['trade_time']):
    d, q = (1 if t['side'] == 'BUY' else -1), float(t['size'])
    day = datetime.fromisoformat(t['trade_time'].replace('Z', '+00:00')).astimezone(NY).date()
    if d == sign:
      lots.append([q, day])
    else:
      while q > 1e-9 and lots:
        k = min(q, lots[0][0])
        lots[0][0] -= k
        q -= k
        if lots[0][0] < 1e-9:
          lots.pop(0)
  if sum(q for q, _ in lots) + 1e-6 < need:
    return None
  for q, day in reversed(lots):
    if need <= 1e-9:
      break
    first, need = day, need - q
  return first


def nights(a, b):
  n, d = 0, a
  while d < b:
    d += timedelta(days=1)
    n += d.weekday() < 5
  return n


def main(src, dst):
  x = json.load(open(src))
  today, acct = date.fromisoformat(x['today']), float(x['account_usd'])
  if acct <= 0:
    raise ValueError('account_usd must be above 0')
  chips, rows, warn = set(x.get('chips', [])), [], []
  for p in x['positions']:
    q, px, avg = float(p['position']), float(p['market_price']), float(p['average_price'])
    if q == 0:
      continue
    sd = 1 if q > 0 else -1
    pnl, pct = q * (px - avg), sd * (px / avg - 1) * 100
    od = open_date(p['symbol'], q, x['trades'])
    n = nights(od, today) if od else None
    if pnl < 0:
      act = 'OUT BEFORE THE CLOSE' if n == 0 else 'OUT NOW'
    else:
      act = 'HOLD' if n is not None and n <= 2 else 'TAKE PROFIT OR TIGHTEN THE STOP'
    held = 'bought today' if n == 0 else f'{n} night{"s" if n != 1 else ""}' if n is not None else 'opening trade not in the record, treated as old'
    rows.append(dict(symbol=p['symbol'], shares=q, cost=round(avg, 2), price=round(px, 2), pnl=round(pnl, 2),
                     pct=round(pct, 1), held=held, nights=n, action=act, share_of_account=round(abs(q) * px / acct * 100, 1)))
  rows.sort(key=lambda r: r['pnl'])
  tot = sum(r['share_of_account'] for r in rows)
  th = sum(r['share_of_account'] for r in rows if r['symbol'] in chips)
  if th > MAX_THEME:
    warn.append(f'{th:.0f}% of the account is in chip and storage stocks: that is one bet, not several (limit {MAX_THEME:.0f}%)')
  if tot > MAX_ALL:
    warn.append(f'{tot:.0f}% of the account is in stocks going into the close (limit {MAX_ALL:.0f}%)')
  out = dict(today=x['today'], rows=rows, warnings=warn, total_pct=round(tot, 1), chips_pct=round(th, 1),
             open_pnl=round(sum(r['pnl'] for r in rows), 2), act_now=sum(r['action'].startswith('OUT') for r in rows))
  json.dump(out, open(dst, 'w'), indent=1)
  for r in rows:
    print(f"{r['symbol']:6} {r['action']:32} {r['pct']:+.1f}% (${r['pnl']:+.0f}) · {r['held']} · {r['share_of_account']}% of account")
  for w in warn:
    print('WARNING', w)
  print(json.dumps({k: out[k] for k in ('open_pnl', 'total_pct', 'chips_pct', 'act_now')}))


if __name__ == '__main__':
  if len(sys.argv) != 3:
    sys.exit('usage: python3 position_guard.py guard_input.json guard.json')
  main(sys.argv[1], sys.argv[2])
