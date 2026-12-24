# ipp_paper.py  v1.1  (24 Dec 2026)
# v1.1, checked line by line against the strategy's own code, before any trade was recorded. Four fixes:
#   1 the 2R target is measured from the order's trigger, as on the chart (it was measured from the fill);
#   2 after half is sold the stop moves to the entry from the NEXT 15-minute bar, as on the chart (it moved at once);
#   3 a signal at the very moment a trade is still open no longer counts as a new order;
#   4 slippage is at least 3 cents a side, as in the strategy report (only the assumed spread was taken before).
# AUTO PAPER for IN PLAY PULLBACK: buys and sells on paper every order the strategy would have set, with no hand on it.
# Fetches nothing and places nothing. Results in R (profit divided by risk), never a trade size or an account.
# The signals come from ipp_shortlist.py's own ipp_state(), called bar by bar on closed 15-minute bars only, so the paper
# trader cannot see a bar before it closes. Rules traded (the chart's, strategy v1.34):
#   ORDER   stop at the trigger, limit 0.10 ATR beyond it, good for the next 15-minute bar only.
#   STOP    0.15 ATR beyond the pullback, never closer than 0.30 ATR.
#   EXIT    half off at 2R, then, from the next 15-minute bar, the stop on the rest is the entry price; everything flat at 15:45 (12:45 early close).
#   LIMITS  per stock: one position at a time, 3 fills a day, done at -2R. No trade if costs are over 15% of the risk.
#           No short while SSR is on (down 10% from the prior close today, or yesterday).
#   LIST    a stock can trade only from the time it was put on a list ("from"), and then stays on for the day.
# Worst case is assumed: stop and target in the same bar = stop; the target never counts on the entry bar.
# Costs taken off every trade: the assumed spread or 6 cents, whichever is more, plus $0.005 a share each way.
# Usage: python3 ipp_paper.py paper_input.json paper.json      (ipp_shortlist.py must be in the same folder)
#        python3 ipp_paper.py --record trades.json record.json (Sheets values of the Trades tab, header first)
# paper_input.json: {"date": "YYYY-MM-DD", "stocks": {"SYM": {"from": "HH:MM", "list": "...", "daily": <IBKR ONE_DAY reply>,
#                    "m15": <FIFTEEN_MINS reply>, "m1": <ONE_MIN reply for that day, optional: finer fills>}}}
import json
import sys

import numpy as np
import pandas as pd

import ipp_shortlist as S

HEAD = ['date', 'symbol', 'side', 'signal_bar', 'entry_time', 'entry', 'stop', 'target_2R', 'exit_time', 'exit_reason',
        'R_gross', 'R_net', 'cost_R', 'in_first_3', 'cautions', 'fill_data', 'list']
MAX_FILLS, DAY_STOP_R = 3, -2.0
MIN_SLIP = 0.06                                          # 3 cents a side, the strategy report's slippage


def minutes(t):
  return t.hour * 60 + t.minute


def fill(sig, bars):
  """First fill of a stop-limit order inside its one 15-minute bar. Returns (index label, price) or None."""
  sd, trig, lim = sig['side'], sig['trig'], sig['limit']
  live = False
  for t, b in bars.iterrows():
    if not live:
      if (b['o'] - trig) * sd >= 0:                      # opens through the trigger
        live = True
        if (lim - b['o']) * sd >= 0:
          return t, float(b['o'])
      elif (b['h'] >= trig) if sd > 0 else (b['l'] <= trig):
        return t, float(trig)
    if live and ((b['l'] <= lim) if sd > 0 else (b['h'] >= lim)):
      return t, float(lim)                               # gapped past the limit, then traded back to it
  return None


def target_for(sig):
  return round(sig['trig'] + sig['side'] * 2 * abs(sig['trig'] - sig['stop']), 2)


def manage(sig, t_in, px, bars, flat_min):
  """Walks the bars from the entry bar. Returns (R before cost, exit time, reason)."""
  sd, stop, risk = sig['side'], sig['stop'], abs(sig['trig'] - sig['stop'])
  target, r, last, be_from = target_for(sig), 0.0, None, None      # be_from: when the stop moves to the entry
  for t, b in bars[bars.index >= t_in].iterrows():
    half = be_from is not None
    at_be = half and t >= be_from
    left, cur = (0.5 if half else 1.0), (px if at_be else stop)
    if minutes(t) >= flat_min:
      return r + left * sd * (float(b['o']) - px) / risk, t, 'half at 2R, rest flat' if half else 'flat at the close'
    if (b['l'] <= cur) if sd > 0 else (b['h'] >= cur):
      p = cur if t == t_in else (min(cur, b['o']) if sd > 0 else max(cur, b['o']))
      why = 'half at 2R, rest at breakeven' if at_be else 'half at 2R, rest stopped' if half else 'stop'
      return r + left * sd * (p - px) / risk, t, why
    if not half and t != t_in and ((b['h'] >= target) if sd > 0 else (b['l'] <= target)):
      r, be_from = 0.5 * sd * (target - px) / risk, t.floor('15min') + pd.Timedelta(minutes=15)
    last = (t, float(b['c']))
  if last is None:
    raise ValueError('no bars after the entry')
  return r + (0.5 if be_from is not None else 1.0) * sd * (last[1] - px) / risk, last[0], 'last bar in the data'


def trade_day(sym, x, day):
  daily, m15 = S.frame(x.get('daily')), S.whole_sessions(S.frame(x.get('m15')))
  mins = m15.index.hour * 60 + m15.index.minute
  m15 = m15[(mins >= 570) & (mins < 960) & (m15.index.date <= day)]
  today = m15[m15.index.date == day]
  prior = daily[daily.index.date < day]
  if today.empty:
    raise ValueError(f'no 15-minute bars for {day}')
  if len(prior) < 21:
    raise ValueError(f'only {len(prior)} completed daily bars before {day}')
  if len({d for d in m15.index.date if d < day}) < 10:
    raise ValueError('fewer than 10 earlier sessions of 15-minute bars: the volume test would differ from the chart')
  close_min = S.session_close_min(day)
  whole = (close_min - 570) // 15
  c, h, l, v = (prior[k].values.astype(float) for k in 'chlv')
  prev_close, adv = float(c[-1]), float(np.mean(c[-20:] * v[-20:]))
  gap = abs(float(today['o'].iloc[0]) / prev_close - 1)
  if gap > 0.45:
    raise ValueError(f'opens {gap * 100:.0f}% away from the prior close: split or bad data, not traded')
  datr = float(S._atr(h, l, c, 14)[-1] / c[-1] * 100)
  ssr_carry = len(c) >= 2 and float(l[-1]) <= float(c[-2]) * 0.9
  flat_min = close_min - 15
  fine, src = today, '15-minute'
  if x.get('m1'):
    m1 = S.frame(x['m1'])
    m1 = m1[(m1.index.date == day) & (minutes_of(m1) >= 570) & (minutes_of(m1) < close_min)]
    if len(m1) >= 0.5 * (close_min - 570):
      fine, src = m1, '1-minute'
  start = S.pd.Timestamp(f"{day} {x.get('from') or '09:30'}", tz=S.ET)
  out, notes, busy, fills, dayR, signals = [], [], None, 0, 0.0, 0
  for t in today.index:
    t_end = t + pd.Timedelta(minutes=15)
    st = S.ipp_state(m15[m15.index <= t], prev_close, adv, datr, close_min)
    if not st or st['state'] != 'READY':
      continue
    signals += 1
    sg, tag = st['sig'], f"{t:%H:%M}"
    if t_end < start:
      notes.append(f'{tag} order came before the stock was on the list')
      continue
    if busy is not None and t_end <= busy:
      continue                                           # still in a trade
    if fills >= MAX_FILLS or dayR <= DAY_STOP_R:
      notes.append(f'{tag} order skipped: done for the day in this stock')
      continue
    if sg['side'] < 0 and (ssr_carry or float(today[today.index <= t]['l'].min()) <= prev_close * 0.9):
      notes.append(f'{tag} sell order skipped: SSR')
      continue
    risk = abs(sg['trig'] - sg['stop'])
    spread = S.assumed_spread(sg['trig'], adv)
    gate = (spread + 2 * S.COMMISSION_PS) / risk         # the chart's cost safeguard
    cost = (max(spread, MIN_SLIP) + 2 * S.COMMISSION_PS) / risk
    if gate * 100 > S.GATES['max_cost_pct']:
      notes.append(f'{tag} order skipped: costs {gate * 100:.0f}% of the risk')
      continue
    got = fill(sg, fine[(fine.index >= t_end) & (fine.index < t_end + pd.Timedelta(minutes=15))])
    if not got:
      notes.append(f'{tag} order lapsed, price never reached {sg["trig"]:.2f}')
      continue
    t_in, px = got
    r, t_out, why = manage(sg, t_in, px, fine, flat_min)
    net = r - cost
    fills, dayR, busy = fills + 1, dayR + net, t_out
    caut = []
    if st['day_rvol'] < S.CAUTION['light_vol']:
      caut.append('light volume')
    if minutes(t_end) > 660:
      caut.append('late pullback')
    if risk / sg['atr'] > S.CAUTION['stop_atr']:
      caut.append('wide stop')
    out.append(dict(date=str(day), symbol=sym, side='BUY' if sg['side'] > 0 else 'SELL', signal_bar=tag,
                    entry_time=f'{t_in:%H:%M}', entry=round(px, 2), stop=sg['stop'],
                    target_2R=target_for(sg), exit_time=f'{t_out:%H:%M}', exit_reason=why,
                    R_gross=round(r, 2), R_net=round(net, 2), cost_R=round(cost, 2), cautions=', '.join(caut),
                    fill_data=src, list=x.get('list', '')))
  if len(today) < whole:
    notes.append(f'only {len(today)} of {whole} bars in the data')
  return out, notes, signals


def minutes_of(d):
  return d.index.hour * 60 + d.index.minute


def summary(ts):
  n = len(ts)
  if not n:
    return dict(trades=0)
  r = [t['R_net'] for t in ts]
  w, l = sum(x for x in r if x > 0), -sum(x for x in r if x <= 0)
  days = {}
  for t in ts:
    days.setdefault(t['date'], []).append(t['R_net'])
  dm = [float(np.mean(x)) for x in days.values()]
  t = float(np.mean(dm) / (np.std(dm, ddof=1) / len(dm) ** 0.5)) if len(dm) > 1 and np.std(dm, ddof=1) > 0 else None
  return dict(trades=n, days=len(days), win_pct=round(100 * sum(x > 0 for x in r) / n), avg_R=round(sum(r) / n, 2),
              total_R=round(sum(r), 2), profit_factor=round(w / l, 2) if l > 0 else None, best_R=max(r), worst_R=min(r),
              t=None if t is None else round(t, 2))


def verdict(s):
  n = s['trades']
  if n < 30:
    return f'TOO EARLY - {n} of 30'
  if s['avg_R'] <= 0:
    return 'NOTHING THERE so far'
  return 'PROVEN' if s['avg_R'] >= 0.10 and n >= 100 and (s['t'] or 0) >= 3 else 'PROMISING'


def record(src, dst):
  v = json.load(open(src))
  v = v.get('values', v) if isinstance(v, dict) else v
  col = {h: i for i, h in enumerate(v[0])}
  ts, seen = [], set()
  for r in v[1:]:
    g = lambda k: r[col[k]] if col[k] < len(r) else ''
    if not str(g('R_net')).strip():
      continue
    key = (g('date'), g('symbol'), g('entry_time'))
    if key in seen:
      continue
    seen.add(key)
    ts.append(dict(date=g('date'), side=g('side'), R_net=float(g('R_net')), first3=g('in_first_3') == 'Y',
                   late='late' in g('cautions'), light='light' in g('cautions'), list=g('list')))
  cuts = dict(all=ts, first_3_a_day=[t for t in ts if t['first3']], buys=[t for t in ts if t['side'] == 'BUY'],
              sells=[t for t in ts if t['side'] == 'SELL'], early=[t for t in ts if not t['late']],
              late=[t for t in ts if t['late']], light_volume=[t for t in ts if t['light']])
  for name in sorted({t['list'] for t in ts if t['list']}):
    cuts['list: ' + name] = [t for t in ts if t['list'] == name]
  out = {k: summary(x) for k, x in cuts.items()}
  out['verdict'] = verdict(out['all'])
  json.dump(out, open(dst, 'w'), indent=1)
  print(json.dumps(out))


def main(src, dst):
  x = json.load(open(src))
  day = pd.Timestamp(x['date']).date()
  trades, notes, problems, sig = [], {}, [], 0
  for sym, s in x['stocks'].items():
    try:
      t, n, k = trade_day(sym, s, day)
      trades, sig = trades + t, sig + k
      if n:
        notes[sym] = n
    except Exception as e:
      problems.append(f'{sym}: {type(e).__name__}: {e}')
  trades.sort(key=lambda t: (t['entry_time'], t['symbol']))
  # his own day rule across every chart: the first 3 trades, none started once the closed ones add up to -2R
  taken = []
  for t in trades:
    done = sum(k['R_net'] for k in taken if k['exit_time'] <= t['entry_time'])
    ok = len(taken) < MAX_FILLS and done > DAY_STOP_R
    t['in_first_3'] = 'Y' if ok else 'N'
    if ok:
      taken.append(t)
  out = dict(date=str(day), stocks=len(x['stocks']), orders=sig, trades=trades, today=summary(trades),
             rows=[[t[h] for h in HEAD] for t in trades], header=HEAD, notes=notes, problems=problems)
  json.dump(out, open(dst, 'w'), indent=1)
  print(f"{day}: {len(x['stocks'])} stocks, {sig} orders, {len(trades)} trades, total {sum(t['R_net'] for t in trades):+.2f}R")
  for t in trades:
    print(f"  {t['symbol']:5} {t['side']:4} {t['entry_time']} @ {t['entry']} stop {t['stop']} -> {t['exit_time']} {t['exit_reason']} "
          f"{t['R_net']:+.2f}R {t['cautions']}")
  for k, n in notes.items():
    print('  NOTE', k, '; '.join(n))
  for p in problems:
    print('  PROBLEM', p)


if __name__ == '__main__':
  if len(sys.argv) == 4 and sys.argv[1] == '--record':
    record(sys.argv[2], sys.argv[3])
  elif len(sys.argv) == 3:
    main(sys.argv[1], sys.argv[2])
  else:
    sys.exit('usage: python3 ipp_paper.py paper_input.json paper.json | --record trades.json record.json')
