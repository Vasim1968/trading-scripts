# swing_day.py  v1.0  (26 Dec 2026)
# Paper-trades two setups on saved IBKR bars and adds their section to the daily paper-test email. Places no orders,
# fetches and sends nothing. Results in percent, after costs. Every run replays from START, so there is no log to break.
# SWING, "DIP BUY", 20 ETFs, daily bars: close in the bottom 10% of the day's range = buy next open; sell the next open
#   after a close above the previous day's high or after 5 days; safety stop 5 x ATR14 under the entry. Cost 0.04%.
#   A fresh weak close on the last day keeps the trade open and restarts the 5 days.
# DAY, "NOISE BREAKOUT v1.1", QQQ SMH TSLA, 30-minute bars: band = 14-day average move from the open at that time of day,
#   around the open and yesterday's close. A bar that closes outside the band and beyond VWAP = trade that way at the next
#   bar's open; out when a bar closes back inside the band or VWAP; flat at the close. Cost 0.04%. Half days not traded.
# Usage: python3 swing_day.py bars.json YYYY-MM-DD digest.json
# bars.json: {"daily": {"SYM": "<file>"}, "m30": {"SYM": "<file>"}}   the date is the last trading day.
# digest.json (from paper_digest.py) is updated in place; if it is missing, an email with this section alone is made.
import html
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
START, DAY_START = '2026-12-24', '2026-12-28'            # first swing signal day, first day-trade day
WEAK, HOLD, STOP, COST = 0.10, 5, 5, 0.0004
# close on 24 Dec 2026: proves that each file belongs to its ticker
CHECK = {'QQQ': 680.84, 'SPY': 740.23, 'SMH': 448.65, 'IWM': 268.07, 'XLK': 167.56, 'XLF': 56.10, 'XLY': 119.01, 'XLI': 169.66,
         'DIA': 504.53, 'EEM': 57.11, 'GLD': 332.44, 'TLT': 79.67, 'XLE': 62.08, 'XBI': 157.14, 'FXI': 31.77, 'EWZ': 30.32,
         'EWJ': 89.87, 'EWY': 126.69, 'KWEB': 22.57, 'XLV': 181.48, 'TSLA': 393.37}
DAYSYM = ('QQQ', 'SMH', 'TSLA')
NEED = {'swing': 60, 'day': 100}                         # trades before a verdict
HIST = {'swing': 0.29, 'day': 0.05}                      # average % a trade in the 26 Dec 2026 test
GREEN, RED, NAVY, GREY = '#1e6b45', '#a4262c', '#14284b', '#5f6675'
esc = lambda x: html.escape(str(x))


def load(path, sym):
  d = json.load(open(path))
  n = len(d.get('time') or [])
  if not n or any(len(d.get(k) or []) != n for k in ('open', 'high', 'low', 'close', 'volume')):
    raise ValueError('file is not a complete price reply')
  b = []
  for i, t in enumerate(d['time']):
    w = datetime.fromisoformat(t.replace('Z', '+00:00')).astimezone(NY)
    b.append((w.date().isoformat(), w.hour * 60 + w.minute) + tuple(float(d[k][i]) for k in ('open', 'high', 'low', 'close', 'volume')))
  ref = [x[5] for x in b if x[0] == '2026-12-24']
  if not ref:
    raise ValueError('no bar for 24 Dec 2026, so the ticker cannot be checked')
  if abs(ref[-1] / CHECK[sym] - 1) > 0.006:
    raise ValueError(f'close on 24 Dec 2026 is {ref[-1]}, not {CHECK[sym]}: wrong file or a split')
  return b


def swing(b, day):
  """-> closed trades, open trade or None, action for the next open"""
  b = [x for x in b if x[0] <= day]
  if b[-1][0] != day:
    raise ValueError(f'last bar is {b[-1][0]}, not {day}')
  atr, done, tr, sell, buy = None, [], None, False, False
  for i, (d, _, o, h, l, c, _) in enumerate(b):
    pc, ph = (b[i - 1][5], b[i - 1][3]) if i else (o, h)
    if sell:
      done.append(dict(tr, exit=o, out=d, why=why))
      tr = None
    if buy:
      tr = dict(entry=o, date=d, stop=o - STOP * atr, n=0)
    buy = sell = False
    if tr:
      tr['n'] += 1
      if l <= tr['stop']:
        done.append(dict(tr, exit=min(o, tr['stop']), out=d, why='safety stop'))
        tr = None
    r = max(h, pc) - min(l, pc)
    atr = r if atr is None else atr + (r - atr) / 14
    weak = h > l and (c - l) / (h - l) < WEAK and d >= START
    if tr and (c > ph or tr['n'] >= HOLD):
      if weak:
        tr['n'] = 0
      else:
        sell, why = True, 'bounce' if c > ph else 'time up'
    elif not tr:
      buy = weak
  for t in done:
    t['r'] = 100 * (t['exit'] / t['entry'] - 1 - COST)
  return done, tr, 'SELL' if sell else 'BUY' if buy else None, b[-1][5], b[-1][3], b[-1][5] - STOP * atr


def daytrades(b, day):
  s = {}
  for x in b:
    if x[0] <= day:
      s.setdefault(x[0], []).append(x)
  ds = sorted(s)
  if ds[-1] != day:
    raise ValueError(f'last 30-minute bar is {ds[-1]}, not {day}')
  full = lambda g: g[0][1] == 570
  move = {d: {x[1]: abs(x[5] / s[d][0][2] - 1) for x in s[d]} if full(s[d]) else {} for d in ds}
  out = []
  for i, d in enumerate(ds):
    g = s[d]
    if d < DAY_START or not full(g) or len(g) != 13:
      continue
    if i < 15:
      raise ValueError(f'only {i} earlier days in the file, needs 15')
    o0, pc, pos, v, pv = g[0][2], s[ds[i - 1]][-1][5], 0, 0, 0
    for k in range(12):
      _, m, _, h, l, c, vol = g[k]
      v, pv = v + vol, pv + vol * (h + l + c) / 3
      z = [move[q][m] for q in ds[i - 14:i] if m in move[q]]
      a, vw = sum(z) / len(z), pv / v
      up, dn = max(o0, pc) * (1 + a), min(o0, pc) * (1 - a)
      want = pos
      if (pos == 1 and c < max(up, vw)) or (pos == -1 and c > min(dn, vw)):
        want = 0
      if want == 0:
        want = 1 if c > up and c > vw else -1 if c < dn and c < vw else 0
      if want != pos:
        px, t = g[k + 1][2], g[k + 1][1]
        if pos:
          out.append(dict(date=d, side=pos, entry=e, exit=px, at=et))
        pos, e, et = want, px, t
    if pos:
      out.append(dict(date=d, side=pos, entry=e, exit=g[12][5], at=et))
  for t in out:
    t['r'] = 100 * (t['side'] * (t['exit'] / t['entry'] - 1) - COST)
  return out


def record(ts, kind):
  n = len(ts)
  if not n:
    return dict(n=0, verdict=f'TOO EARLY, 0 of {NEED[kind]}')
  days = {}
  for t in ts:
    days.setdefault(t['date'], []).append(t['r'])
  m = [sum(x) / len(x) for x in days.values()]
  a = sum(m) / len(m)
  sd = (sum((x - a) ** 2 for x in m) / (len(m) - 1)) ** .5 if len(m) > 1 else 0
  avg, t = sum(x['r'] for x in ts) / n, a / (sd / len(m) ** .5) if sd else 0
  v = f'TOO EARLY, {n} of {NEED[kind]}' if n < NEED[kind] else 'NOTHING THERE' if avg <= 0 else 'PROVEN' if n >= 100 and t >= 3 else 'PROMISING'
  return dict(n=n, win=100 * sum(x['r'] > 0 for x in ts) / n, avg=avg, total=sum(x['r'] for x in ts), verdict=v)


def main(src, day, dst):
  m, prob, act, hold, sw, dy, seen = json.load(open(src)), [], [], [], [], [], {}
  def get(kind, sym):
    p = (m.get(kind) or {}).get(sym)
    if not p:
      raise ValueError('no file')
    if p in seen:
      raise ValueError(f'same file as {seen[p]}')
    seen[p] = f'{sym} {kind}'
    return load(p, sym)
  for sym in CHECK:
    if sym == 'TSLA':
      continue
    try:
      done, tr, a, close, high, stop = swing(get('daily', sym), day)
      sw += [dict(t, sym=sym) for t in done]
      if a == 'BUY':
        act.append(('BUY', sym, f'closed weak at {close:.2f}, safety stop about {stop:.2f}'))
      elif a == 'SELL':
        act.append(('SELL', sym, f"{'bounced' if close > tr['entry'] else 'exit rule'}, bought at {tr['entry']:.2f}, closed at {close:.2f}"))
      elif tr:
        hold.append(f"{sym} from {tr['entry']:.2f}, now {100 * (close / tr['entry'] - 1):+.1f}%, sell after a close above {high:.2f}")
    except Exception as e:
      prob.append(f'Swing {sym}: {e}')
  for sym in DAYSYM:
    try:
      dy += [dict(t, sym=sym) for t in daytrades(get('m30', sym), day)]
    except Exception as e:
      prob.append(f'Day trade {sym}: {e}')
  pc = lambda x: f'<b style="color:{GREEN if x > 0 else RED}">{x:+.2f}%</b>'
  ln = lambda s: f'<a href="https://www.tradingview.com/chart/?symbol={s}">{s}</a>'
  ul = lambda z: '<ul style="margin:0;padding-left:18px">' + ''.join(f'<li>{q}</li>' for q in z) + '</ul>'
  hd = lambda t: f'<p style="margin:10px 0 2px"><b>{t}</b></p>'
  b = [f'<h2 style="font-size:17px;color:{NAVY};border-bottom:2px solid #c9a227;padding-bottom:3px;margin:20px 0 8px">Swing and day setups (paper)</h2>']
  if prob:
    b.append(f'<p style="color:{RED}"><b>Not checked</b><br>' + '<br>'.join(esc(p) for p in prob) + '</p>')
  act.sort()
  b.append(hd("Swing: at this morning's open"))
  b.append(ul(f'<b style="color:{GREEN if a == "BUY" else RED}">{a}</b> {ln(s)}: {esc(w)}' for a, s, w in act) if act else '<p style="margin:0">Nothing to buy or sell.</p>')
  if hold:
    b.append(hd('Swing: holding') + ul(esc(h) for h in hold))
  z = [t for t in sw if t['out'] == day]
  if z:
    b.append(hd(f'Swing: closed {day}') + ul(f"{ln(t['sym'])} {t['entry']:.2f} to {t['exit']:.2f}, {t['why']}: {pc(t['r'])}" for t in z))
  z = [t for t in dy if t['date'] == day]
  b.append(hd(f'Day trades, {day}'))
  b.append(ul(f"{ln(t['sym'])} {'BUY' if t['side'] > 0 else 'SELL SHORT'} {t['at'] // 60}:{t['at'] % 60:02d}, {t['entry']:.2f} to {t['exit']:.2f}: {pc(t['r'])}" for t in z) if z else '<p style="margin:0">None.</p>')
  cell = 'style="padding:5px 6px;border-bottom:1px solid #d5dae3;text-align:%s"'
  b.append(hd('Record since 28 Dec 2026') + '<table style="border-collapse:collapse;width:100%;font-size:14px"><tr>' + ''.join(
    f'<th {cell % a}>{t}</th>' for t, a in (('Setup', 'left'), ('Trades', 'right'), ('Won', 'right'), ('Average', 'right'), ('In the test', 'right'))) + '</tr>')
  rec = {}
  for nm, kind, ts in (('Swing, 20 ETFs', 'swing', sw), ('Day, QQQ SMH TSLA', 'day', dy)):
    r = rec[kind] = record(ts, kind)
    c = GREEN if r['verdict'] in ('PROVEN', 'PROMISING') else RED if r['verdict'] == 'NOTHING THERE' else GREY
    f = [str(r['n'])] + ([f"{r['win']:.0f}%", pc(r['avg'])] if r['n'] else ['', '']) + [f'{HIST[kind]:+.2f}%']
    b.append(f'<tr><td {cell % "left"}>{nm}<br><span style="color:{c};font-size:12px">{r["verdict"]}</span></td>' + ''.join(f'<td {cell % "right"}>{q}</td>' for q in f) + '</tr>')
  b.append('</table><p style="font-size:12px;color:#5f6675">Percent of the trade, after costs, at market prices: real fills can differ. Paper only, no orders placed.</p>')
  sec = ''.join(b)
  tag = ', '.join(f"{a} {' '.join(s for q, s, _ in act if q == a)}" for a in ('BUY', 'SELL') if any(q == a for q, _, _ in act))
  if os.path.exists(dst):
    d = json.load(open(dst))
    if 'Swing and day setups (paper)' in d['html']:
      sys.exit('digest.json already has this section')
    cut = d['html'].find('<h2')
    cut = cut if cut > 0 else d['html'].rfind('</div>')
    d['html'] = d['html'][:cut] + sec + d['html'][cut:]
  else:
    d = dict(subject=f'PAPER TESTS {day}', line='swing and day setups only', problems=[], html=f'<div style="font-family:Arial,sans-serif;font-size:15px;color:#17202f;max-width:620px"><h1 style="font-size:20px;color:{NAVY};margin:0 0 4px">Paper tests, {day}</h1>{sec}</div>')
  d['problems'] = list(d.get('problems') or []) + prob
  if prob and not d['subject'].startswith('DATA ISSUE'):
    d['subject'] = 'DATA ISSUE - ' + d['subject']
  if tag:
    d['subject'] += ' - ' + tag
  json.dump(d, open(dst, 'w'))
  print(d['subject'])
  for k, r in rec.items():
    print(f"  {k}: {r['n']} trades" + (f", avg {r['avg']:+.3f}%" if r['n'] else '') + f" - {r['verdict']}")
  print(f'  holding {len(hold)}')
  for p in prob:
    print('  PROBLEM', p)


if __name__ == '__main__':
  if len(sys.argv) != 4:
    sys.exit('usage: python3 swing_day.py bars.json YYYY-MM-DD digest.json')
  main(*sys.argv[1:])
