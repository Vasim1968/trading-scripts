# ipp_shortlist.py  v1.20 - Colab SCANNER v1.35 rules on IBKR bars.
# v1.20 (30 Dec 2026), asked for by the owner: a READY row also says how much ROOM is usually left before 15:45, in dollars and in
#   R, the same figures as the chart's strategy v1.37. It says how far, never which way. No rule, rank or listed stock changed.
# v1.19 (29 Dec 2026), asked for by the owner: VOLUME BACKUP, the same sum as the Best Today app. A stock without a TradingView
#   figure uses IBKR's live quote volume ("ibq": {"file", "at"}) for the money traded today, and that volume against normal
#   ("vol_file", real daily volumes) for the volume test. Such a row says so. TradingView's figure always comes first.
# v1.18 (29 Dec 2026): a label only, no rule changed. A DEVELOPING stock carries the caution "smaller move, 1.2x its daily range".
#   Also: before a BUY or SELL exists the trading cost is an estimate, so it is a caution and never removes the stock. The
#   estimate uses a 0.96 ATR stop (was 0.6), the median of 111 real signals. With an order, the 15% limit is unchanged.
# v1.17 (29 Dec 2026): data checks only, no rule changed. (1) A stock left out in stage 1 for too little money traded, while
#        TradingView gave no volume for it, is named in "health": IBKR's part-volume may be the only reason it is out.
#        (2) A stock whose newest bar is late (halted?) carries that caution on its own row and sorts below current rows.
# v1.16 (24 Dec 2026), asked for by the owner: NO ACCOUNT SIZE ANYWHERE. The script finds the setup and gives the direction,
#        entry, stop, target and the risk per share. No share count, no $ risk, and no stock is left out for "too few
#        shares". "account_usd" and "risk_pct" in input.json are ignored. No price, trend, pullback or stop rule changed.
# v1.15 (23 Dec 2026): under 1.5x volume a stock in play carries the caution "light volume", as the chart does.
# v1.14 (23 Dec 2026): (1) SHARES FIT THE REAL ACCOUNT. The plan used a fixed account and a fixed $ risk. It now uses
#        "account_usd" and "risk_pct" from input.json (read live by the task). Missing: a $10,000 example, said in "health".
#        (2) VOLUME BAR 1.5x -> 1.2x. Replay on 15m bars, Oct 2024 - Dec 2026: 365 orders, +0.136R each, against 296 at
#        +0.059R with 1.5x. On the older bars alone the two were level (+0.125R and +0.119R): promising, not proven.
# v1.13 (23 Dec 2026): (1) VOLUME FIX. IBKR reports only about 25-65% of TODAY's volume in its bars and corrects it
#        overnight, so today's volume read far too low against past days and hid stocks that were in play. Today's
#        volume is now set from TradingView's "relative volume at time" ("tv" in stage1.json and input.json). A stock
#        without that figure is still checked on IBKR's volume and named in "health".
#        (2) A profitable company that misses only the return-on-equity, free-cash-flow or debt test stays on the
#        list with a QUALITY caution. Losing money, under $2B or no figures is still out.
# v1.12: a financial skips the free-cash-flow test (scanner v1.30).
# v1.11: the part-session at the start of IBKR's bars is left out.
# Usage:  python3 ipp_shortlist.py stage1 stage1.json picks.json  |  stage2 input.json results.json
import json
import sys

import numpy as np
import pandas as pd

ET = 'America/New_York'

MP = dict(ema=9, atr_len=14, rvol_len=10, gain_atr=1.5, min_day_rvol=1.2, trend_marg_atr=0.10, touch_atr=0.10,
          stop_buf_atr=0.15, min_risk_atr=0.30, target_r=2.0, entry_slip_atr=0.10, spread_bps=5.0, spread_bps_mid=3.0,
          spread_bps_hi=1.5, develop_frac=2 / 3, near_atr=0.5)
GATES = dict(min_price=10.0, min_adv_dollar=20e6, min_today_dollar=10e6, min_gain_pct=4.0, max_cost_pct=15.0,
             min_atr_pct=1.0, max_atr_pct=12.0, min_sessions=60, extreme_bar_pct=8.0)
WEIGHTS = dict(play=40, strength=25, cost=15, ready=20)
CATALYST_WEIGHT = 15
FILTERS = dict(day_trend=False, day_ma=50, max_stop_atr=0, max_runs=0)
CAUTION = dict(stop_atr=1.5, runs=2, light_vol=1.5)
TF_MIN = 15
COMMISSION_PS, TYPICAL_RISK_ATR = 0.005, 0.96
EARLY_CLOSE_DAYS = ('2024-07-03', '2024-11-29', '2024-12-24', '2025-07-03', '2025-11-28', '2025-12-24', '2026-11-27',
                    '2026-12-24', '2027-11-26', '2028-07-03', '2028-11-24')
EXTENDED_ATR = 1.5

Q_MIN_MKTCAP_B, Q_MIN_ROE_PCT, Q_MIN_INT_COVERAGE, Q_MAX_DEBT_EBITDA = 2.0, 10.0, 4.0, 2.5

PRE_FRAC = 0.50
MAX_DEEP = 10

LISTED_ORDER = {'READY': 0, 'NEAR': 1, 'EXPIRED': 1}
STATE_NAME = {'NOTREND': 'NO TREND', 'DEVELOP': 'DEVELOPING'}

def num(x):
  if x is None or isinstance(x, bool):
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

def quality_check(q):
  # returns (reasons to leave it out, reasons for a caution, one-line summary)
  if not q:
    return ['quality not verified: no figures supplied'], [], 'not verified'
  try:
    cap, pm, om = num(q.get('mktcap_b')), num(q.get('profit_margin_pct')), num(q.get('operating_margin_pct'))
    fcf, roe = num(q.get('fcf_ttm_b')), num(q.get('roe_pct'))
    de, cov = num(q.get('debt_ebitda')), num(q.get('interest_coverage'))
    bvps = num(q.get('book_value_per_share'))
  except ValueError as e:
    return [f'quality not verified: {e}'], [], 'not verified'
  neg_eq = bvps is not None and bvps < 0
  f, soft = [], []
  if cap is None or cap < Q_MIN_MKTCAP_B:
    f.append('market value unknown' if cap is None else f'market value ${cap:.1f}B, under ${Q_MIN_MKTCAP_B:.0f}B')
  if pm is None or pm <= 0:
    f.append('net margin unknown' if pm is None else f'not profitable (net margin {pm:.1f}%)')
  if om is None or om <= 0:
    f.append('operating margin unknown' if om is None else f'operating loss (operating margin {om:.1f}%)')
  if not q.get('is_financial') and (fcf is None or fcf <= 0):
    (f if fcf is None else soft).append('free cash flow unknown' if fcf is None else 'free cash flow negative')
  if roe is None:
    if not neg_eq:
      f.append('return on equity unknown')
  elif roe < Q_MIN_ROE_PCT and not neg_eq:
    soft.append(f'return on equity {roe:.1f}%, under {Q_MIN_ROE_PCT:.0f}%')
  if not q.get('is_financial'):
    debt_ok = (cov is None and de is None) or (cov is not None and cov >= Q_MIN_INT_COVERAGE) or \
              (de is not None and 0 <= de <= Q_MAX_DEBT_EBITDA)
    if not debt_ok:
      soft.append(f'debt load (debt/EBITDA {q.get("debt_ebitda")}, interest coverage {q.get("interest_coverage")})')
  txt = ' · '.join([f'${cap:,.1f}B' if cap is not None else '$?', f'net {pm:.0f}%' if pm is not None else 'net ?',
                    f'ROE {roe:.0f}%' if roe is not None else ('ROE n/a (negative equity)' if neg_eq else 'ROE ?'),
                    'FCF not tested' if q.get('is_financial') else
                    'FCF +' if (fcf or 0) > 0 else ('FCF -' if fcf is not None else 'FCF ?'),
                    'financial' if q.get('is_financial') else f'debt/EBITDA {q.get("debt_ebitda") or "n/a"}'])
  return f, soft, txt

def frame(reply):
  if not reply or 'time' not in reply or not reply['time']:
    raise ValueError('no bars in the IBKR reply')
  cols = {k: reply[src] for k, src in (('o', 'open'), ('h', 'high'), ('l', 'low'), ('c', 'close'), ('v', 'volume'))}
  n = len(reply['time'])
  for k, arr in cols.items():
    if len(arr) != n:
      raise ValueError(f'IBKR reply is cut short: {len(arr)} {k} values for {n} times')
  d = pd.DataFrame(cols, index=pd.to_datetime(reply['time'], utc=True).tz_convert(ET)).astype(float)
  return d[~d.index.duplicated(keep='last')].sort_index()

def _rma(x, n):
  out = np.full(len(x), np.nan)
  if len(x) < n:
    return out
  out[n - 1] = np.mean(x[:n])
  a = 1.0 / n
  for i in range(n, len(x)):
    out[i] = out[i - 1] + a * (x[i] - out[i - 1])
  return out

def _atr(h, l, c, n=14):
  pc = np.r_[np.nan, c[:-1]]
  tr = np.where(np.isnan(pc), h - l, np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc))))
  return _rma(tr, n)

def _ema(x, n):
  return pd.Series(x).ewm(span=n, adjust=False).mean().values

def session_vwap(b):
  day = b.index.normalize()
  tp = (b['h'].values + b['l'].values + b['c'].values) / 3.0
  pv = pd.Series(tp * b['v'].values, index=b.index).groupby(day).cumsum().values
  vv = pd.Series(b['v'].values, index=b.index).groupby(day).cumsum().values
  with np.errstate(divide='ignore', invalid='ignore'):
    return np.where(vv > 0, pv / vv, np.nan)

def tv_num(tv, sym, key):
  v = ((tv or {}).get(sym) or {}).get(key)
  return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v > 0 else None

def fix_today_volume(b, rvol):
  # v1.13: scales today's bars so that the volume ratio at the last closed bar equals TradingView's.
  day = b.index.normalize()
  now_rv = day_rvol(b, MP['rvol_len'])[-1]
  if not (now_rv == now_rv and now_rv > 0):
    return b, None
  k = rvol / now_rv
  b = b.copy()
  b.loc[day == day[-1], 'v'] *= k
  return b, k

def load_ibq(data, health=None):
  # v1.19: the saved IBKR quote reply, keyed "<contract id>@SMART". Returns {contract id: shares traded today}, minute of day.
  q = data.get('ibq')
  if not q:
    return {}, None
  try:
    raw = json.load(open(q['file']))
    vol = {}
    for k, x in raw.items():
      v = num(((x or {}).get('volume') or {}).get('volume'))
      if v and v > 0:
        vol[k.split('@')[0]] = v
    hh, mm = str(q['at']).split(':')
    if not vol:
      raise ValueError('no volume in the reply')
    return vol, int(hh) * 60 + int(mm)
  except Exception as e:
    if health is not None:
      health.append(f'VOLUME BACKUP: IBKR quote file not usable - {type(e).__name__}: {e}')
    return {}, None

def load_real_volume(data, health):
  # v1.19: sheet rows [ticker, "2026-12-28=322906|..."]. Returns {ticker: {date: consolidated shares}}.
  if not data.get('vol_file'):
    return {}
  try:
    out = {}
    for row in json.load(open(data['vol_file']))['values']:
      if len(row) > 1 and row[0]:
        pairs = [x.split('=') for x in str(row[1]).split('|') if x.count('=') == 1]
        out[norm_sym(row[0])] = {d: float(v) for d, v in pairs if len(d) == 10 and v.replace('.', '', 1).isdigit() and float(v) > 0}
    return out
  except Exception as e:
    health.append(f'VOLUME BACKUP: daily volume sheet not usable - {type(e).__name__}: {e}')
    return {}

def norm_sym(s):
  return str(s).upper().strip().replace(' ', '.').replace('-', '.').replace('/', '.')

def est_rvol(day, minute, real, snap, daily, m15):
  # v1.19: volume against normal from IBKR's quote. IBKR's bars miss part of every day's trading, so the quote's full volume is
  # first scaled to the bars: the median share, over the last 10 sessions, of the real daily volume that the bars carried.
  if not snap or not real or minute is None:
    return None
  d = daily[daily.index.date < day]
  sh = [v / real[str(t.date())] for t, v in zip(d.index, d['v']) if str(t.date()) in real][-10:]
  if len(sh) < 6:
    return None
  c = float(np.median(sh))
  if not 0.15 <= c <= 1.2:
    return None
  cum = []
  for _, g in m15[m15.index.date < day].groupby(m15.index[m15.index.date < day].date):
    mins = (g.index.hour * 60 + g.index.minute).values
    if mins[0] == 570:
      cum.append(float((g['v'].values * np.clip((minute - mins) / TF_MIN, 0, 1)).sum()))
  cum = cum[-10:]
  if len(cum) < 8 or np.mean(cum) <= 0:   # 5 sessions with a holiday week in them read up to 80% too high
    return None
  return snap * c / float(np.mean(cum))

def _slot_hist_ratio(values, slot, look=10, min_n=3):
  out = np.full(len(values), np.nan)
  hist = {}
  for i in range(len(values)):
    prior = hist.get(slot[i], [])
    if len(prior) >= min_n:
      m = float(np.mean(prior[-look:]))
      if m > 0:
        out[i] = values[i] / m
    hist.setdefault(slot[i], []).append(values[i])
  return out

def day_rvol(b, look=10):
  day = b.index.normalize()
  cum = pd.Series(b['v'].values.astype(float), index=b.index).groupby(day).cumsum().values
  return _slot_hist_ratio(cum, (b.index.hour * 60 + b.index.minute).values, look)

def spread_bps_for(adv_dollar):
  a = adv_dollar if adv_dollar == adv_dollar and adv_dollar is not None else 0.0
  return MP['spread_bps_hi'] if a >= 1e9 else MP['spread_bps_mid'] if a >= 2e8 else MP['spread_bps']

def assumed_spread(price, adv_dollar=None):
  return max(0.01, price * spread_bps_for(adv_dollar if adv_dollar is not None else 0.0) / 10000.0)

def gain_need(datr_pct):
  return max(GATES['min_gain_pct'], MP['gain_atr'] * (datr_pct if datr_pct == datr_pct else 0.0))

def session_close_min(day):
  return 780 if str(day) in EARLY_CLOSE_DAYS else 960

def last_arm_min(tf_min=TF_MIN, close_min=960):
  return 570 + ((close_min - 15 - 3 * tf_min - 570) // tf_min) * tf_min

def closed_rth(m15, now):
  b = m15[m15.index + pd.Timedelta(minutes=TF_MIN) <= now]
  mins = b.index.hour * 60 + b.index.minute
  return b[(mins >= 570) & (mins < 960)]

def whole_sessions(m15):
  # v1.11: IBKR's bar window starts part-way through a session. That part-day counted as a full day in the
  # time-of-day volume average and made today's volume read 12-21% too high from the 11:03 run on.
  if len(m15) and (m15.index[0].hour, m15.index[0].minute) != (9, 30):
    return m15[m15.index.normalize() > m15.index[0].normalize()]
  return m15

def data_check(prior, sessions, prev_sess):
  if not sessions:
    return 'exchange calendar unavailable: history not verified'
  if prior is None or not len(prior):
    return 'no daily history'
  have = set(prior.index.date)
  if prev_sess not in have:
    return f'no bar for {prev_sess:%a %d %b} (halt or new listing)'
  span = [d for d in sorted(sessions) if d <= prev_sess][-GATES['min_sessions']:]
  if len(prior) < GATES['min_sessions']:
    return f"only {len(prior)} sessions of history (needs {GATES['min_sessions']})"
  miss = [d for d in span if d not in have]
  if miss:
    return f"missing {len(miss)} of the last {GATES['min_sessions']} sessions: averages would differ from the chart"
  return ''

def ipp_state(b, prev_close, adv_dollar, datr_pct, close_min=960, day_ok=(True, True)):
  n = len(b)
  if n < 3:
    return None
  o, h, l, c, v = (b[k].values.astype(float) for k in 'ohlcv')
  ema = _ema(c, MP['ema'])
  vw = session_vwap(b)
  atr = _atr(h, l, c, MP['atr_len'])
  drv = day_rvol(b, MP['rvol_len'])
  mins = (b.index.hour * 60 + b.index.minute).values
  day = b.index.normalize().values
  today = day[-1]
  open_min = 585
  arm_to = last_arm_min(TF_MIN, close_min)
  need = gain_need(datr_pct)
  known = datr_pct == datr_pct and prev_close > 0
  atr_ok = datr_pct == datr_pct and GATES['min_atr_pct'] <= datr_pct <= GATES['max_atr_pct']
  cum_dol = 0.0
  max_runs = FILTERS['max_runs']
  sig_runs, run_seen, run_ok = 0, False, False
  trend, pb_prev, pull_lo, pull_hi, k = 0, 0, np.nan, np.nan, -1
  sigs, last, since, pulls = [], None, None, 0
  for i in range(n):
    if day[i] != today:
      continue
    k += 1
    cum_dol += (h[i] + l[i] + c[i]) / 3.0 * v[i]
    if not (atr[i] == atr[i]) or not (vw[i] == vw[i]):
      pb_prev = 0
      continue
    window = open_min <= mins[i] <= arm_to
    gain = (c[i] / prev_close - 1) * 100 if prev_close > 0 else np.nan
    base = (c[i] >= GATES['min_price'] and adv_dollar >= GATES['min_adv_dollar'] and atr_ok
            and cum_dol >= GATES['min_today_dollar'])
    play = drv[i] == drv[i] and drv[i] >= MP['min_day_rvol']
    in_l = known and gain >= need and play
    in_s = known and gain <= -need and play
    marg = MP['trend_marg_atr'] * atr[i]
    before = trend
    if c[i] > vw[i] + marg and c[i] > ema[i]:
      trend = 1
    elif c[i] < vw[i] - marg and c[i] < ema[i]:
      trend = -1
    elif (trend == 1 and c[i] < vw[i] - marg) or (trend == -1 and c[i] > vw[i] + marg):
      trend = 0
    if trend != before:
      since = b.index[i]
    touch = MP['touch_atr'] * atr[i]
    sup, res = max(ema[i], vw[i]), min(ema[i], vw[i])
    pb_l = k > 0 and trend == 1 and l[i] <= sup + touch and c[i] > vw[i]
    pb_s = k > 0 and trend == -1 and h[i] >= res - touch and c[i] < vw[i]
    pull_lo = (min(pull_lo, l[i]) if pb_prev == 1 else l[i]) if pb_l else np.nan
    pull_hi = (max(pull_hi, h[i]) if pb_prev == -1 else h[i]) if pb_s else np.nan
    run_start = (pb_l and pb_prev != 1) or (pb_s and pb_prev != -1)
    pb_prev = 1 if pb_l else (-1 if pb_s else 0)
    pulls += int(pb_l or pb_s)
    cand_l = window and base and day_ok[0] and in_l and pb_l
    cand_s = window and base and day_ok[1] and in_s and pb_s and not cand_l
    if run_start:
      run_seen, run_ok = False, False
    if (cand_l or cand_s) and not run_seen:
      run_seen, run_ok = True, (max_runs == 0 or sig_runs < max_runs)
      sig_runs += 1
    set_l = cand_l and (max_runs == 0 or run_ok)
    set_s = cand_s and (max_runs == 0 or run_ok)
    sig = None
    if set_l or set_s:
      sd = 1 if set_l else -1
      trig = round(h[i] + 0.01, 2) if sd > 0 else round(l[i] - 0.01, 2)
      ext = pull_lo if sd > 0 else pull_hi
      raw = ext - sd * MP['stop_buf_atr'] * atr[i]
      floor_ = trig - sd * MP['min_risk_atr'] * atr[i]
      stop = round(min(raw, floor_) if sd > 0 else max(raw, floor_), 2)
      sig = dict(t=b.index[i], side=sd, trig=trig, stop=stop, ext=ext, atr=atr[i],
                 limit=round(trig + sd * MP['entry_slip_atr'] * atr[i], 2))
      sigs.append(sig)
    last = dict(i=i, window=window, in_l=in_l, in_s=in_s, trend=trend, sig=sig)
  if last is None:
    return None
  j = n - 1
  g = (c[j] / prev_close - 1) * 100 if prev_close > 0 else np.nan
  day_side = 1 if (g == g and g >= 0) else -1
  in_side = last['in_l'] if day_side > 0 else last['in_s']
  if last['sig'] is not None and last['i'] == j:
    state, side = 'READY', last['sig']['side']
  elif not last['window'] and mins[j] > arm_to:
    state, side = 'CLOSED', day_side
  elif not in_side:
    state, side = 'QUIET', day_side
  elif last['trend'] == day_side:
    state, side = 'WAIT', day_side
  else:
    state, side = 'NOTREND', day_side
  return dict(state=state, side=side, close=c[j], high=h[j], low=l[j], ema=ema[j], vwap=vw[j], atr=atr[j],
              day_rvol=drv[j], gain=g, gain_need=need, trend=last['trend'], last_t=b.index[j],
              sig=last['sig'] if state == 'READY' else None, n_signals=len(sigs), since=since, pulls=pulls,
              runs_used=sig_runs,
              runs_left=(max_runs == 0 or sig_runs < max_runs or (run_seen and run_ok and pb_prev != 0)),
              line=max(ema[j], vw[j]) if side > 0 else min(ema[j], vw[j]),
              line_name=('EMA 9' if ema[j] >= vw[j] else 'VWAP') if side > 0 else ('EMA 9' if ema[j] <= vw[j] else 'VWAP'))

# v1.20 ROOM: usual and good-day distance still to go after a fill, as a share of the daily ATR, by the time of the fill.
# Learned on 2,330 filled labels, checked on 1,379 later ones: price passed the usual distance 49% of the time, the good day 19%.
ROOM = ((660, 0.482, 0.923), (720, 0.367, 0.718), (840, 0.215, 0.499), (960, 0.124, 0.252))

def room_left(fill_min, atr_usd, risk_ps, close_min=960):
  if TF_MIN != 15 or close_min != 960 or not (atr_usd > 0) or not (risk_ps > 0):
    return None
  usual, good = next(((u, g) for m, u, g in ROOM if fill_min < m), ROOM[-1][1:])
  return dict(usual=round(usual * atr_usd, 2), usual_r=round(usual * atr_usd / risk_ps, 1),
              good=round(good * atr_usd, 2), good_r=round(good * atr_usd / risk_ps, 1))

def plan_for(st, spread, adv_dollar=None):
  if st is None or st['state'] != 'READY' or not st.get('sig'):
    return None
  sg, sd = st['sig'], st['sig']['side']
  trig, stop = sg['trig'], sg['stop']
  risk_ps = sd * (trig - stop)
  if not (risk_ps > 0):
    return None
  cost_ps = (spread if spread == spread and spread > 0 else assumed_spread(trig, adv_dollar)) + 2 * COMMISSION_PS
  lapse = st['last_t'] + pd.Timedelta(minutes=2 * TF_MIN)
  return dict(trigger=trig, limit=sg['limit'], stop=stop, t1=round(trig + sd * MP['target_r'] * risk_ps, 2),
              risk_per_share=round(risk_ps, 2), cost_pct=cost_ps / risk_ps * 100.0,
              lapses=lapse.strftime('%H:%M'))

def room_txt(room):
  return '' if not room else (f" · room left today usually ${room['usual']:.2f} ({room['usual_r']:.1f}R), "
                              f"${room['good']:.2f} ({room['good_r']:.1f}R) on a good day")

def _band(x, lo, hi):
  if x is None or x != x:
    return 0.0
  return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0) * 100.0)

def score_row(r):
  s = dict(play=_band(r.get('day_rvol'), 1.5, 6.0),
           strength=_band(abs(r.get('gain') or 0) / max(r.get('gain_need') or 1e-9, 1e-9), 1.0, 3.0),
           cost=_band(-(r.get('cost_pct') if r.get('cost_pct') == r.get('cost_pct') else 15.0), -15.0, -3.0),
           ready={'READY': 100, 'NEAR': 90, 'EXPIRED': 85, 'WAIT': 70, 'DEVELOP': 50, 'NOTREND': 20, 'QUIET': 30,
                  'CLOSED': 40}.get(r.get('state'), 0))
  return round(sum(s[k] * WEIGHTS[k] for k in WEIGHTS) / sum(WEIGHTS.values()), 1)

def pre_check(daily, now, tv_volume=None):
  today = now.date()
  done = daily[daily.index.date < today]
  if len(done) < 21:
    raise ValueError(f'only {len(done)} completed daily bars (needs 21: new listing or bad reply)')
  c, h, l, v = (done[k].values for k in 'chlv')
  prev_close = float(c[-1])
  adv_usd = float(np.mean(c[-20:] * v[-20:]))
  need = gain_need(float(_atr(h, l, c)[-1] / c[-1] * 100))
  tb = daily[daily.index.date == today]
  if tb.empty:
    return dict(ok=True, passed=False, why='no daily bar today yet (halted, or IBKR has not printed it)')
  px = float(tb['c'].iloc[-1])
  move = (px / prev_close - 1) * 100
  today_usd = float(((tb['h'] + tb['l'] + tb['c']) / 3 * (tb['v'] if tv_volume is None else tv_volume)).sum())
  share = abs(move) / need
  if px < GATES['min_price']:
    why = f"price ${px:.2f} under ${GATES['min_price']:.0f}"
  elif adv_usd < GATES['min_adv_dollar']:
    why = f'20-day value ${adv_usd / 1e6:.1f}m under ${GATES["min_adv_dollar"] / 1e6:.0f}m'
  elif today_usd < GATES['min_today_dollar']:
    why = f'only ${today_usd / 1e6:.1f}m traded today'
  elif share < PRE_FRAC:
    why = f'{"up" if move >= 0 else "down"} {abs(move):.1f}%, needs about {need:.1f}% for its size'
  elif FILTERS['day_trend'] and len(c) < FILTERS['day_ma']:
    why = f"daily trend: {FILTERS['day_ma']}-day average unknown (only {len(c)} completed days sent)"
  elif FILTERS['day_trend'] and not (prev_close > float(np.mean(c[-FILTERS['day_ma']:])) if move >= 0
                                     else prev_close < float(np.mean(c[-FILTERS['day_ma']:]))):
    why = (f"daily trend: closed {'below' if move >= 0 else 'above'} its {FILTERS['day_ma']}-day average "
           f"{float(np.mean(c[-FILTERS['day_ma']:])):.2f}, so no {'longs' if move >= 0 else 'shorts'}")
  else:
    why = ''
  return dict(ok=True, passed=not why, why=why, side=1 if move >= 0 else -1, move=round(move, 2),
              need=round(need, 2), share=round(share, 2), price=round(px, 2))

def stage1(src, dst):
  data = json.load(open(src))
  now = pd.Timestamp(data['now_et'], tz=ET)
  passed, out, failed, notes = [], [], [], []
  ibq, _ = load_ibq(data, notes)
  for s, x in data['stocks'].items():
    try:
      tv_vol = tv_num(data.get('tv'), s, 'volume') or ibq.get(str(x.get('contract_id')))
      r = pre_check(frame(x.get('daily')), now, tv_vol)
      r['low_volume_unsure'] = tv_vol is None and 'traded today' in r['why']
    except Exception as e:
      r = dict(ok=False, passed=False, why=f'{type(e).__name__}: {e}')
    r.update(symbol=s, name=x.get('name', ''), contract_id=x.get('contract_id'))
    (passed if r['passed'] else failed if not r['ok'] else out).append(r)
  passed.sort(key=lambda r: -r['share'])
  picks, overflow = passed[:MAX_DEEP], passed[MAX_DEEP:]
  for r in overflow:
    r['why'] = (f'passed stage 1 ({r["move"]:+.1f}%, about {r["share"] * 100:.0f}% of the ±{r["need"]:.1f}% it needs) '
                f'but not bar-checked this run (limit {MAX_DEEP}): open it on TradingView or run the Colab scanner')
  sc = data.get('screener', {})
  res = dict(now_et=data['now_et'], screener=sc, notes=notes, picks=picks, overflow=overflow, out=out, failed=failed,
             counts=dict(screened=len(data['stocks']), picks=len(picks), overflow=len(overflow), out=len(out),
                         failed=len(failed)))
  json.dump(res, open(dst, 'w'), indent=1, ensure_ascii=False)
  print(json.dumps(res['counts']), '| screener matched', sc, '| picks', ' '.join(r['symbol'] for r in picks))
  for n in notes:
    print('PROBLEM', n)

def check(sym, daily, m15, now, sessions, spy_move, quote=None, quality=None, tv_rvol=None, estimated=False):
  ib = closed_rth(whole_sessions(m15), now)
  if len(ib) < 5:
    return dict(ok=False, why=f'no usable {TF_MIN}m bars')
  day_i = ib.index[-1].date()
  if day_i != now.date():
    return dict(ok=False, why=f'no {TF_MIN}m bar today: its last bar is {day_i:%a %d %b} (halted, or its data is late)')
  vol_k = None
  if tv_rvol is not None:
    ib, vol_k = fix_today_volume(ib, tv_rvol)
  prior = daily[daily.index.date < day_i]
  if len(prior) < 21:
    return dict(ok=False, why='not enough completed daily history')
  c, h, l, v = (prior[k].values.astype(float) for k in 'chlv')
  adv_dollar = float(np.mean(c[-20:] * v[-20:]))
  datr_pct = float(_atr(h, l, c, 14)[-1] / c[-1] * 100)
  prev_close = float(c[-1])
  fail = []
  prev_sess = next((d for d in reversed(sorted(sessions)) if d < day_i), None) if sessions else None
  dc = data_check(prior, sessions, prev_sess or prior.index[-1].date())
  if dc:
    fail.append(dc)
  today = ib[ib.index.date == day_i]
  ssr = float(today['l'].min()) <= prev_close * 0.9 or (len(c) >= 2 and float(l[-1]) <= float(c[-2]) * 0.9)
  day_dollar = float(((today['h'] + today['l'] + today['c']) / 3 * today['v']).sum())
  price = float(today['c'].iloc[-1])
  close_m = session_close_min(day_i)
  nma = FILTERS['day_ma']
  day_ma = float(np.mean(c[-nma:])) if len(c) >= nma else float('nan')
  up_ok = (not FILTERS['day_trend']) or (day_ma == day_ma and prev_close > day_ma)
  dn_ok = (not FILTERS['day_trend']) or (day_ma == day_ma and prev_close < day_ma)
  st = ipp_state(ib, prev_close, adv_dollar, datr_pct, close_m, (up_ok, dn_ok))
  if st is None:
    return dict(ok=False, why='state could not be formed')
  state, sd = st['state'], st['side']
  later = today.iloc[1:]
  extreme = float(((later['h'] - later['l']) / later['c']).max() * 100) if len(later) else 0.0
  bid, ask = (quote or {}).get('bid'), (quote or {}).get('ask')
  qs = (ask - bid) if (bid and ask and ask >= bid > 0) else np.nan
  quote_ok = qs == qs and 0 < qs < 0.05 * price
  spread = qs if quote_ok else assumed_spread(price, adv_dollar)
  spread_src = 'quote' if quote_ok else f'assumed {spread_bps_for(adv_dollar):g} bps'
  dist = sd * (st['close'] - st['line']) / st['atr'] if st['atr'] > 0 else float('nan')
  if state == 'WAIT' and 0 <= dist <= MP['near_atr']:
    state = 'NEAR'
  sig = st['sig']
  if state == 'READY' and now >= st['last_t'] + pd.Timedelta(minutes=2 * TF_MIN):
    state = 'EXPIRED'
  pl = plan_for(dict(st, state=state), spread, adv_dollar)
  if pl:
    pl['room'] = room_left(st['last_t'].hour * 60 + st['last_t'].minute + TF_MIN, datr_pct / 100 * prev_close, pl['risk_per_share'], close_m)
  cost_pct = pl['cost_pct'] if pl else ((spread + 2 * COMMISSION_PS) / (TYPICAL_RISK_ATR * st['atr']) * 100
                                        if st['atr'] > 0 else float('nan'))
  cost_basis = 'plan' if pl else 'typical stop'
  if price < GATES['min_price']:
    fail.append(f"price ${price:.2f} under ${GATES['min_price']:.0f}")
  if adv_dollar < GATES['min_adv_dollar']:
    fail.append(f'20-day value ${adv_dollar / 1e6:.1f}m under ${GATES["min_adv_dollar"] / 1e6:.0f}m')
  if day_dollar < GATES['min_today_dollar']:
    fail.append(f'only ${day_dollar / 1e6:.1f}m traded today')
  g, need, rv = st['gain'], st['gain_need'], st['day_rvol']
  if not (g == g and sd * g >= need):
    if (g == g and sd * g >= MP['develop_frac'] * need and st['trend'] == sd and rv == rv
            and rv >= MP['min_day_rvol'] and state == 'QUIET'):
      state = 'DEVELOP'
    else:
      fail.append(f"{'up' if g >= 0 else 'down'} {abs(g):.1f}%, needs {need:.1f}% for its size")
  if FILTERS['day_trend'] and not (up_ok if sd > 0 else dn_ok):
    fail.append(f'daily trend: {nma}-day average unknown' if day_ma != day_ma else
                f"daily trend: closed {'below' if sd > 0 else 'above'} its {nma}-day average {day_ma:.2f}, "
                f"so no {'longs' if sd > 0 else 'shorts'}")
  stop_atr = sd * (pl['trigger'] - pl['stop']) / st['atr'] if pl and st['atr'] > 0 else float('nan')
  if FILTERS['max_stop_atr'] > 0 and stop_atr == stop_atr and stop_atr > FILTERS['max_stop_atr']:
    fail.append(f"stop {stop_atr:.1f} ATR from the entry (limit {FILTERS['max_stop_atr']:g}): too wide to be a "
                f"pullback - the chart shows NO TRADE")
  if state in ('WAIT', 'NEAR', 'NOTREND', 'EXPIRED') and not st['runs_left']:
    fail.append(f"its first {FILTERS['max_runs']} pullbacks are used: no more orders today")
  caut = []
  if day_ma == day_ma and (prev_close <= day_ma if sd > 0 else prev_close >= day_ma):
    caut.append(f"{'below' if sd > 0 else 'above'} its {nma}-day average {day_ma:.2f}")
  if stop_atr == stop_atr and stop_atr > CAUTION['stop_atr']:
    caut.append(f'wide stop {stop_atr:.1f} ATR')
  if (st.get('runs_used') or 0) > CAUTION['runs']:
    caut.append(f"pullback no. {st['runs_used']} today" if state in ('READY', 'EXPIRED') else
                f"{st['runs_used']} pullbacks already today")
  _end = st['last_t'] + pd.Timedelta(minutes=TF_MIN)               # v1.10: the last bar closes after 11:00 (strategy v1.31)
  if _end.hour * 60 + _end.minute > 660:
    caut.append('late pullback (after 11:00)')
  if rv == rv and MP['min_day_rvol'] <= rv < CAUTION['light_vol']:
    caut.append(f'light volume {rv:.1f}x')                        # v1.15
  if estimated:
    caut.append("volume worked out from IBKR's live quote")       # v1.19
  if state == 'DEVELOP' and datr_pct > 0:
    caut.append(f'smaller move, {abs(g) / datr_pct:.1f}x its daily range'      # v1.18
                if MP['gain_atr'] * datr_pct >= GATES['min_gain_pct'] else 'smaller move, under the 4% minimum')
  if sd < 0 and ssr:
    fail.append('SSR: fell 10% from a prior close, so no short can hit the bid today')
  if state != 'DEVELOP' and not (rv == rv and rv >= MP['min_day_rvol']):
    fail.append('not in play: volume ' + ('unknown' if rv != rv else f'{rv:.1f}x normal'))
  if not (GATES['min_atr_pct'] <= datr_pct <= GATES['max_atr_pct']):
    fail.append(f'daily ATR {datr_pct:.1f}% outside {GATES["min_atr_pct"]}-{GATES["max_atr_pct"]}%')
  if not (cost_pct == cost_pct and cost_pct <= GATES['max_cost_pct']):
    if pl:
      fail.append(f"round trip {cost_pct:.0f}% of the {cost_basis} (limit {GATES['max_cost_pct']:.0f}%)")
    else:                                                                       # v1.18: an estimate never removes a stock
      caut.append(f'trading cost about {cost_pct:.0f}% of the risk, over 15% blocks the order' if cost_pct == cost_pct else 'trading cost unknown')
  qfail, qsoft, qtxt = ([], [], 'not checked') if fail or quality is None else quality_check(quality.get(sym))
  late = (now - st['last_t']).total_seconds() > 45 * 60 and now.hour * 60 + now.minute < close_m
  if late:
    caut.insert(0, f"no bar since {st['last_t'] + pd.Timedelta(minutes=TF_MIN):%H:%M}, halted or late data")
  if qsoft and not qfail:
    caut.insert(0, 'QUALITY: ' + '; '.join(qsoft))
  if qfail:
    fail.append('; '.join(qfail) if qfail[0].startswith('quality not verified') else 'quality: ' + '; '.join(qfail))
  row = dict(state=state, day_rvol=rv, gain=g, gain_need=need, cost_pct=cost_pct)
  score = score_row(row)
  name = STATE_NAME.get(state, state)
  arrow = '▲' if sd > 0 else '▼'
  lv = f"{st['line']:.2f} ({st['line_name']})"
  if state == 'READY':
    why = (f"pullback on the last closed bar: the strategy's {'buy' if sd > 0 else 'sell'} stop {pl['trigger']:.2f} "
           f"(limit {pl['limit']:.2f}), stop {pl['stop']:.2f}, half at {pl['t1']:.2f} (2R), risk "
           f"${pl['risk_per_share']:.2f} a share{room_txt(pl.get('room'))} · good for the next bar only: it lapses at {pl['lapses']}; the chart's alert is "
           f"the trigger") if pl else 'pullback on the last closed bar'
  elif state == 'EXPIRED':
    why = (f"{'pullback' if sd > 0 else 'bounce'} at the {st['last_t']:%H:%M} bar: its {'buy' if sd > 0 else 'sell'} "
           f"stop {sig['trig']:.2f} was good for one bar and has lapsed · watch the chart for the next one")
  elif state == 'NEAR':
    why = f'{dist:.2f} ATR from the line {lv}: a dip to it that closes beyond VWAP sets the order at the next close'
  elif state == 'WAIT':
    why = (f'already through the line ({dist:.2f} ATR) with the trend still on: a bar that closes back '
           f'{"above" if sd > 0 else "below"} VWAP {st["vwap"]:.2f} sets the order' if dist < 0 else
           f'{dist:.1f} ATR from the line {lv}: extended, let it come back' if dist > EXTENDED_ATR else
           f'{dist:.1f} ATR from the line {lv}: trending, waiting for the pullback')
  elif state == 'NOTREND':
    why = 'in play, but the trend is not with the day\'s move right now: no trade until it is'
  elif state == 'DEVELOP':
    why = (f'move is {abs(g) / need * 100:.0f}% of what it needs on {rv:.1f}x volume, trend with it: not in play '
           f'yet; in play at {prev_close * (1 + sd * need / 100):.2f}')
  elif state == 'CLOSED':
    why = 'after the last order bar: no new orders today'
  else:
    why = ''
  if fail:
    why = '; '.join(fail)
  elif extreme >= GATES['extreme_bar_pct']:
    why += f' · EXTREME BAR: a 15m bar spanned {extreme:.1f}% of price today (trading pause risk; a warning only)'
  if caut and not fail:
    why += ' · CAUTION (information, not a block): ' + ', '.join(caut)
  hod, lod, day_open = float(today['h'].max()), float(today['l'].min()), float(today['o'].iloc[0])
  rng = hod - lod
  pos = (st['close'] - lod) / rng if rng > 0 else float('nan')
  trend_txt = (f"TREND {arrow} since {st['since']:%H:%M}" if st['trend'] == sd and st['since'] is not None
               else 'no trend with the move')
  hint = (f"{arrow} {g:+.1f}% (needs ±{need:.1f}%) · {trend_txt} · close {st['close']:.2f} at the {st['last_t']:%H:%M} "
          f"bar · line {lv}, {dist:+.2f} ATR · in play {rv:.1f}x normal for the time" if rv == rv else
          f"{arrow} {g:+.1f}% (needs ±{need:.1f}%) · {trend_txt} · volume history unknown")
  ctx = dict(spy=(f'SPY {spy_move:+.2f}% ({"with" if spy_move * sd > 0 else "against"} it)' if spy_move == spy_move
                  else 'SPY n/a (its bars failed)'),
             open=f'{"above" if st["close"] > day_open else "below"} today\'s open {day_open:.2f}',
             range=(f'{(pos if sd > 0 else 1 - pos) * 100:.0f}% of the way to the day\'s {"high" if sd > 0 else "low"}'
                    if pos == pos else 'n/a'),
             pulls=f"{st['pulls']} pullback bar(s) so far today")
  return dict(ok=True, listed=not fail, symbol=sym, side=sd, state=name, why=why, hint=hint, score=score,
              gain=round(g, 2), need=round(need, 2), share=round(abs(g) / need, 2), daily_atr_pct=round(datr_pct, 2),
              adv_usd_m=round(adv_dollar / 1e6, 1), today_usd_m=round(day_dollar / 1e6, 1),
              rvol=round(rv, 2) if rv == rv else None, trend=st['trend'],
              trend_since=st['since'].strftime('%H:%M') if st['since'] is not None else None,
              line=round(float(st['line']), 2), line_name=st['line_name'], vwap=round(float(st['vwap']), 2),
              ema9=round(float(st['ema']), 2), atr15=round(float(st['atr']), 3),
              dist_atr=round(float(dist), 2) if dist == dist else None, close=round(float(st['close']), 2),
              bar=st['last_t'].strftime('%H:%M'), ssr=bool(ssr), in_play_at=round(prev_close * (1 + sd * need / 100), 2),
              quality=qtxt, business=((quality or {}).get(sym) or {}).get('description', ''),
              pullbacks_today=st['pulls'], cost_pct=round(cost_pct, 1) if cost_pct == cost_pct else None,
              spread_src=spread_src, extreme_bar_pct=round(extreme, 1), plan=pl if state == 'READY' else None,
              context=ctx, quality_out=bool(qfail), caution=caut, late=late, vol_fix=round(vol_k, 2) if vol_k else None)

def stage2(src, dst):
  data = json.load(open(src))
  now = pd.Timestamp(data['now_et'], tz=ET)
  pk = json.load(open(data['picks_file']))
  health = []
  spy_move, sessions = float('nan'), []
  try:
    spy_d, spy_m = frame(data['spy']['daily']), closed_rth(frame(data['spy']['m15']), now)
    sessions = sorted(d for d in set(spy_d.index.date) if d < now.date())
    t = spy_m[spy_m.index.date == now.date()]
    spy_move = (float(t['c'].iloc[-1]) / float(spy_d[spy_d.index.date < now.date()]['c'].iloc[-1]) - 1) * 100
  except Exception as e:
    health.append(f'SPY bars failed: {type(e).__name__}: {e}')
  if len(sessions) < GATES['min_sessions']:
    health.append(f'SPY daily history has {len(sessions)} completed sessions (needs {GATES["min_sessions"]}): '
                  f'every stock fails the history check this run')
  cats = data.get('catalysts', {})
  quality = data.get('quality')
  if quality is None:
    health.append('quality test NOT applied in this pass (no "quality" figures in input.json)')
  bars = data.get('bars', {})
  ibq, ibq_min = load_ibq(data, health)
  real_vol = load_real_volume(data, health)
  rows, est = [], []
  for p in pk['picks']:
    s = p['symbol']
    try:
      x = bars.get(s)
      if not x:
        raise ValueError('no bars supplied for this pick')
      dly, m15, rvol = frame(x.get('daily')), frame(x.get('m15')), tv_num(data.get('tv'), s, 'rvol')
      guess = None if rvol else est_rvol(now.date(), ibq_min, real_vol.get(norm_sym(s)), ibq.get(str(p.get('contract_id'))), dly, m15)
      r = check(s, dly, m15, now, sessions, spy_move, x.get('quote'), quality, rvol or guess, bool(guess))
      if guess and r['ok']:
        est.append(s)
    except Exception as e:
      r = dict(ok=False, why=f'{type(e).__name__}: {e}')
    r['symbol'], r['name'], r['contract_id'] = s, p.get('name', ''), p.get('contract_id')
    if r['ok']:
      r['score'] = round((r['score'] * 100 + (100 * CATALYST_WEIGHT if s in cats else 0)) / (100 + CATALYST_WEIGHT), 1)
    if s in cats:
      r['catalyst'] = cats[s]
    if not r['ok']:
      health.append(f'{s}: check failed - {r["why"]}')
    rows.append(r)
  if est:
    health.append('VOLUME WORKED OUT FROM IBKR (no TradingView figure; check it on the chart before acting): ' + ', '.join(est))
  unfixed = [r['symbol'] for r in rows if r['ok'] and not r.get('vol_fix')]
  if unfixed:
    health.append('VOLUME NOT CORRECTED (no TradingView figure; IBKR shows only part of today\'s volume, so these can be '
                  'missed): ' + ', '.join(unfixed))
  live = [r for r in rows if r['ok'] and r['listed']]
  live.sort(key=lambda r: (r['late'], LISTED_ORDER.get(r['state'], 2), -r['score']))
  out_rows = [r for r in rows if r['ok'] and not r['listed']]
  bad = [r for r in rows if not r['ok']]
  stale = [r['symbol'] for r in rows if r['ok'] and (now - pd.Timestamp(f"{now.date()} {r['bar']}", tz=ET)).total_seconds() > 45 * 60]
  if stale:
    health.append('newest closed 15m bar started over 45 minutes before this run (stale data?): ' + ', '.join(stale))
  unsure = [r['symbol'] for r in pk.get('out', []) if r.get('low_volume_unsure')]
  if unsure:
    health.append('LEFT OUT ON IBKR PART-VOLUME (no TradingView figure, so the money traded today may be understated): '
                  + ', '.join(unsure))
  for r in pk.get('failed', []):
    health.append(f'{r["symbol"]}: stage 1 failed - {r["why"]}')
  not_listed = ([dict(symbol=r['symbol'], name=r.get('name', ''), move=r['gain'], why=r['why'], stage=2) for r in out_rows] +
                [dict(symbol=r['symbol'], name=r.get('name', ''), move=r.get('move'), why=r['why'], stage=1) for r in pk.get('out', [])])
  log_rows = [[str(now.date()), now.strftime('%H:%M'), r['symbol'], 'long' if r['side'] > 0 else 'short', r['state'],
               r['gain'], r['need'], r['rvol'], r['trend_since'] or '', r['close'], r['bar'], r['line'],
               r['line_name'], r['dist_atr'], r['atr15'], '' if spy_move != spy_move else round(spy_move, 2),
               r['context']['open'].startswith('above'), r['context']['range'].split('%')[0], r['pullbacks_today'],
               'yes' if r.get('catalyst') else 'no', r['why']] for r in live]
  out = dict(now_et=data['now_et'], spy_move=None if spy_move != spy_move else round(spy_move, 2), log_rows=log_rows,
             screener=pk.get('screener', {}), shortlist=live, not_listed=not_listed,
             overflow=pk.get('overflow', []), failed=bad, health=health,
             counts=dict(screened=pk['counts']['screened'], bar_checked=len(rows), shortlist=len(live),
                         out=len(not_listed), overflow=len(pk.get('overflow', [])),
                         failed=len(bad) + len(pk.get('failed', [])),
                         quality_out=sum(1 for r in out_rows if r.get('quality_out')),
                         quality_applied=quality is not None))
  json.dump(out, open(dst, 'w'), indent=1, ensure_ascii=False, default=str)
  print(json.dumps(out['counts']), '| SPY', out['spy_move'])
  for r in live + not_listed + bad:
    print(f"{r.get('state', 'OUT' if r.get('stage') else 'FAILED'):10} {r['symbol']:6} {r['why']}")
  for h in health:
    print('HEALTH', h)

if __name__ == '__main__':
  if len(sys.argv) != 4 or sys.argv[1] not in ('stage1', 'stage2'):
    sys.exit('usage: python3 ipp_shortlist.py stage1 stage1.json picks.json\n'
             '       python3 ipp_shortlist.py stage2 input.json results.json')
  (stage1 if sys.argv[1] == 'stage1' else stage2)(sys.argv[2], sys.argv[3])
