# ipp_scorecard.py  v1.5 - scores logged picks: WIN = +1 ATR(15m) before -1 ATR from the logged close, by 15:45.
# v1.5: the shortlist runs at 10:03 and 11:03 only (from 28 Dec 2026), so the run check expects those two.
# v1.4: the shortlist runs at 10:03, 11:03 and 12:03 only (19 Dec 2026), so the run check expects those three.
# v1.3: (1) back-fill - with "today" and "already" (the Scores tab) it also scores picks from the last 10 days that
#       were never scored, and never scores a pick twice; "need_bars" says which bars to fetch. (2) run check - with
#       "runs" (the Runs tab) it says which of today's hourly shortlist runs are on record and which are not.
# Usage:  python3 ipp_scorecard.py score_input.json score_results.json
import json
import sys

import pandas as pd

ET = 'America/New_York'
FLAT_MIN = 15 * 60 + 45
EARLY_FLAT_MIN = 12 * 60 + 45
EARLY_CLOSE_DAYS = ('2026-11-27', '2026-12-24', '2027-11-26', '2028-07-03', '2028-11-24')
MIN_DECIDED = 40
STATES = ['READY', 'NEAR', 'EXPIRED', 'WAIT', 'NO TREND', 'DEVELOPING']
BACKFILL_DAYS = 10                     # an unscored pick up to this many calendar days old is still scored
RUN_HOURS, EARLY_RUN_HOURS = (10, 11), (10, 11)   # the shortlist runs at :03 (from 28 Dec 2026)
RUNS_TAB_FROM = ('2026-12-16', 14)     # the Runs tab began with the 14:03 run that day

def frame(reply):
  if not reply or 'time' not in reply or not reply['time']:
    raise ValueError('no bars in the IBKR reply')
  cols = {k: reply[src] for k, src in (('o', 'open'), ('h', 'high'), ('l', 'low'), ('c', 'close'))}
  n = len(reply['time'])
  for k, arr in cols.items():
    if len(arr) != n:
      raise ValueError(f'IBKR reply is cut short: {len(arr)} {k} values for {n} times')
  d = pd.DataFrame(cols, index=pd.to_datetime(reply['time'], utc=True).tz_convert(ET)).astype(float)
  return d[~d.index.duplicated(keep='last')].sort_index()

def wilson(w, n, z=1.96):
  if n == 0:
    return 0.0, 100.0
  p = w / n
  c = (p + z * z / (2 * n)) / (1 + z * z / n)
  h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
  return 100 * (c - h), 100 * (c + h)

def score(row, bars):
  date, sym, side, state = str(row[0]), row[2], row[3], row[4]
  start, bar_hhmm, atr = float(row[9]), str(row[10]), float(row[14])
  if atr <= 0:
    raise ValueError('ATR is zero')
  s = 1 if side == 'long' else -1
  t0 = pd.Timestamp(f'{date} {bar_hhmm}', tz=ET) + pd.Timedelta(minutes=15)
  day = bars[(bars.index >= t0) & (bars.index.date == t0.date())]
  flat = EARLY_FLAT_MIN if str(t0.date()) in EARLY_CLOSE_DAYS else FLAT_MIN
  day = day[(day.index.hour * 60 + day.index.minute) < flat]
  if day.empty:
    return 'NO BARS', 0.0, 0.0
  up_lvl, dn_lvl = start + s * atr, start - s * atr
  mfe = mae = 0.0
  for _, b in day.iterrows():
    fav = (b['h'] - start) * s if s > 0 else (start - b['l'])
    adv = (start - b['l']) if s > 0 else (b['h'] - start)
    mfe, mae = max(mfe, fav / atr), max(mae, adv / atr)
    hit_good = b['h'] >= up_lvl if s > 0 else b['l'] <= up_lvl
    hit_bad = b['l'] <= dn_lvl if s > 0 else b['h'] >= dn_lvl
    if hit_bad:
      return 'LOSS', mfe, mae
    if hit_good:
      return 'WIN', mfe, mae
  return 'FLAT', mfe, mae

def run_check(today, runs, rows):
  hours = EARLY_RUN_HOURS if today in EARLY_CLOSE_DAYS else RUN_HOURS
  if today == RUNS_TAB_FROM[0]:
    hours = tuple(h for h in hours if h >= RUNS_TAB_FROM[1])

  def hour(r):
    try:
      return int(str(r[1]).split(':')[0])
    except ValueError:
      return None

  logged, picked = {}, set()
  for r in runs:
    if r and len(r) >= 3 and str(r[0]) == today and str(r[2]).strip().upper() != 'SYNC' and hour(r) is not None:
      logged[hour(r)] = (str(r[6]).strip() if len(r) >= 7 else '') or 'logged'
  for r in rows:
    if r and len(r) >= 5 and str(r[0]) == today and hour(r) is not None:
      picked.add(hour(r))
  slot = lambda h: f'{h}:03'
  missing = [slot(h) for h in hours if h not in logged and h not in picked]
  unfinished = [slot(h) for h in hours if h not in logged and h in picked]
  failed = [slot(h) for h in hours if 'FAILED' in logged.get(h, '').upper()]
  kinds = [logged[h] for h in hours if h in logged]
  n_ok = len(kinds)
  line = f'Shortlist runs today: {n_ok} of {len(hours)} on record'
  if kinds:
    line += ' (' + ', '.join(f'{kinds.count(k)} {k}' for k in sorted(set(kinds))) + ')'
  for label, lst in (('NO RECORD', missing), ('STARTED BUT DID NOT FINISH', unfinished), ('EMAIL FAILED', failed)):
    if lst:
      line += f' · {label}: ' + ', '.join(lst)
  if today == RUNS_TAB_FROM[0]:
    line += ' · run logging began at 14:03 today, so the earlier runs are not checked'
  return dict(line=line, expected=len(hours), on_record=n_ok, missing=missing, unfinished=unfinished,
              email_failed=failed, ok=not (missing or unfinished or failed))

def main(src, dst):
  data = json.load(open(src))
  today = data.get('today')
  cutoff = str((pd.Timestamp(today) - pd.Timedelta(days=BACKFILL_DAYS)).date()) if today else None
  already = {(str(r[0]), r[2], r[4]): list(r) + [''] * 3 for r in data.get('already', [])
             if r and len(r) >= 5 and str(r[0]).lower() not in ('date', '', 'test')}
  bars, bad_bars = {}, {}
  for sym, reply in data.get('bars', {}).items():
    try:
      bars[sym] = frame(reply)
    except Exception as e:
      bad_bars[sym] = f'{type(e).__name__}: {e}'
  seen, picks, problems, need_bars = set(), [], [], {}
  for row in data.get('rows', []):
    if not row or len(row) < 15 or str(row[0]).lower() in ('date', '', 'test'):
      continue
    key = (str(row[0]), row[2], row[4])
    if key in seen:
      continue
    seen.add(key)
    sym = row[2]
    if today and not (cutoff <= key[0] <= today):
      continue
    if key in already:
      if key[0] == today:
        r = already[key]
        picks.append(dict(date=key[0], run=r[1], symbol=sym, side=r[3], state=r[4], result=r[5],
                          best_atr=float(r[6] or 0), worst_atr=float(r[7] or 0), earlier=True))
      continue
    if sym not in bars and sym not in bad_bars:
      need_bars[sym] = 'TWO_DAYS' if key[0] == today and need_bars.get(sym) != 'TWO_WEEKS' else 'TWO_WEEKS'
    try:
      if sym not in bars:
        raise ValueError(bad_bars.get(sym, 'no bars supplied'))
      res, mfe, mae = score(row, bars[sym])
    except Exception as e:
      problems.append(f'{row[0]} {sym}: {e}')
      continue
    if res == 'NO BARS' and today and key[0] != today:
      problems.append(f'{row[0]} {sym} {row[4]}: missed day not scored - no 15-minute bars after its {row[10]} bar')
    picks.append(dict(date=str(row[0]), run=row[1], symbol=sym, side=row[3], state=row[4], result=res,
                      best_atr=round(mfe, 2), worst_atr=round(mae, 2), backfill=bool(today and key[0] != today)))
  new_keys = {(x['date'], x['symbol'], x['state']) for x in picks}
  dup = 0
  for r in data.get('scored', []):
    if not r or len(r) < 8 or str(r[0]).lower() in ('date', '', 'test'):
      continue
    if (str(r[0]), r[2], r[4]) in new_keys:
      dup += 1
      continue
    new_keys.add((str(r[0]), r[2], r[4]))
    picks.append(dict(date=str(r[0]), run=r[1], symbol=r[2], side=r[3], state=r[4], result=r[5],
                      best_atr=float(r[6] or 0), worst_atr=float(r[7] or 0), earlier=True))
  table = []
  for st in STATES:
    p = [x for x in picks if x['state'] == st and x['result'] != 'NO BARS' and not x.get('backfill')]
    w = sum(x['result'] == 'WIN' for x in p)
    l = sum(x['result'] == 'LOSS' for x in p)
    f = sum(x['result'] == 'FLAT' for x in p)
    dec = w + l
    lo, hi = wilson(w, dec)
    verdict = ('too few to judge' if dec < MIN_DECIDED else 'better than a coin flip' if lo > 50 else
               'worse than a coin flip' if hi < 50 else 'no edge shown yet (50% is inside the range)')
    table.append(dict(state=st, picks=len(p), win=w, loss=l, flat=f,
                      win_pct_of_decided=round(100 * w / dec, 1) if dec else None,
                      range_95=f'{lo:.0f}-{hi:.0f}%' if dec else None, verdict=verdict))
  score_rows = [[x['date'], x['run'], x['symbol'], x['side'], x['state'], x['result'], x['best_atr'], x['worst_atr']]
                for x in picks if not x.get('earlier') and x['result'] != 'NO BARS']
  if dup:
    problems.append(f'{dup} Scores row(s) already counted were skipped (same date, stock and state)')
  back = [x for x in picks if x.get('backfill') and x['result'] != 'NO BARS']
  backfill_line = ''
  if back:
    days = sorted({x['date'] for x in back})
    backfill_line = (f"Back-filled {len(back)} pick(s) that were never scored, from {', '.join(days)}: " +
                     ', '.join(f"{x['symbol']} {x['state']} {x['result']}" for x in back))
  runs = run_check(today, data['runs'], data.get('rows', [])) if today and data.get('runs') is not None else None
  if runs and not runs['ok']:
    problems.append(runs['line'])
  out = dict(table=table, picks=picks, score_rows=score_rows, problems=problems, need_bars=need_bars,
             backfilled=back, backfill_line=backfill_line, runs=runs,
             test='WIN = +1 ATR(15m) before -1 ATR from the logged close, by 15:45; same-bar both = LOSS; '
                  'first log per stock per state per day only; a coin flip wins 50%, so only a range wholly '
                  'above 50% shows an edge')
  json.dump(out, open(dst, 'w'), indent=1)
  print(f"{'STATE':11}{'PICKS':>6}{'WIN':>5}{'LOSS':>6}{'FLAT':>6}{'WIN%':>7}{'95% RANGE':>11}  VERDICT")
  for r in table:
    wp = '-' if r['win_pct_of_decided'] is None else f"{r['win_pct_of_decided']:.0f}%"
    print(f"{r['state']:11}{r['picks']:>6}{r['win']:>5}{r['loss']:>6}{r['flat']:>6}{wp:>7}{r['range_95'] or '-':>11}  {r['verdict']}")
  for x in [x for x in picks if not x.get('earlier')]:
    print(f"  {x['date']} {x['run']} {x['symbol']:6} {x['side']:5} {x['state']:10} {x['result']:7} "
          f"best {x['best_atr']:+.2f} / worst {x['worst_atr']:.2f} ATR" + ('  BACK-FILL' if x.get('backfill') else ''))
  if need_bars:
    print('NEED BARS', json.dumps(need_bars))
  if backfill_line:
    print(backfill_line)
  if runs:
    print(runs['line'])
  for p in problems:
    print('PROBLEM', p)

if __name__ == '__main__':
  if len(sys.argv) != 3:
    sys.exit('usage: python3 ipp_scorecard.py score_input.json score_results.json')
  main(sys.argv[1], sys.argv[2])
