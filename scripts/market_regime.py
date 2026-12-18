# market_regime.py  v1.0 - daily market regime (SPY + QQQ) and, on a change, a quality watchlist.
# Usage:  python3 market_regime.py regime input.json regime.json
#         python3 market_regime.py watch  watch_input.json watch.json
# Fetches nothing. Rules are plain English in the task prompt; this file is the only place they are applied.
import json
import sys

import numpy as np
import pandas as pd

ET = 'America/New_York'
SMA_FAST, SMA_SLOW, SLOPE_LAG = 20, 50, 5
LOW_LOOK, LOW_HELD = 20, 3          # the 20-day low must be at least 3 sessions old to count as held
RS_LOOK, ATR_LEN = 20, 14
NEAR_LO_ATR, NEAR_HI_ATR = -0.5, 1.0  # watchlist: close within -0.5 to +1.0 daily ATR of its 20-day average
MAX_WATCH = 5


def frame(reply):
    if not reply or not reply.get('time'):
        raise ValueError('no bars in the IBKR reply')
    n = len(reply['time'])
    cols = {k: reply[k] for k in ('open', 'high', 'low', 'close')}
    for k, arr in cols.items():
        if len(arr) != n:
            raise ValueError(f'IBKR reply is cut short: {len(arr)} {k} values for {n} times')
    d = pd.DataFrame(cols, index=pd.to_datetime(reply['time'], utc=True).tz_convert(ET)).astype(float)
    d.index = d.index.normalize().date
    return d[~d.index.duplicated(keep='last')].sort_index()


RANK = {'DOWNTREND': 0, 'REPAIRING': 1, 'SIDEWAYS': 1, 'UPTREND': 2}


def raw_at(spy, qqq, t):
    """One day's raw reading (positional index t). Needs SMA_SLOW + SLOPE_LAG bars before it."""
    c, lo = spy['close'].values, spy['low'].values
    s20 = spy['close'].rolling(SMA_FAST).mean().values
    s50 = spy['close'].rolling(SMA_SLOW).mean().values
    q = qqq['close'].reindex(spy.index)
    q50 = q.rolling(SMA_SLOW).mean().values
    if t < SMA_SLOW + SLOPE_LAG or np.isnan(q50[t]) or np.isnan(q.values[t]):
        raise ValueError('not enough history for the regime')
    rising = s20[t] > s20[t - SLOPE_LAG]
    win = lo[t - LOW_LOOK + 1:t + 1]
    low_age = LOW_LOOK - 1 - int(np.argmin(win))
    two_above = c[t] > s20[t] and c[t - 1] > s20[t - 1]
    if c[t] > s50[t] and c[t] > s20[t] and rising and q.values[t] > q50[t]:
        st = 'UPTREND'
    elif c[t] < s50[t] and not rising and not two_above:
        st = 'DOWNTREND'
    elif two_above and low_age >= LOW_HELD and not rising:
        st = 'REPAIRING'
    else:
        st = 'SIDEWAYS'
    peak = float(spy['close'].values[max(0, t - 59):t + 1].max())
    return dict(state=st, date=str(spy.index[t]), spy_close=round(float(c[t]), 2),
                spy_sma20=round(float(s20[t]), 2), spy_sma50=round(float(s50[t]), 2),
                sma20_rising=bool(rising), qqq_close=round(float(q.values[t]), 2), qqq_sma50=round(float(q50[t]), 2),
                spy_from_60d_high_pct=round((float(c[t]) / peak - 1) * 100, 2),
                spy_20d_low=round(float(win.min()), 2), low_age_sessions=low_age)


def confirmed_series(spy, qqq):
    """A new regime counts only after two sessions in a row read the same (cuts one-day flips)."""
    t0 = SMA_SLOW + SLOPE_LAG
    raws = [raw_at(spy, qqq, t) for t in range(t0, len(spy))]
    conf, cur = [], raws[0]['state']
    for i, r in enumerate(raws):
        if i > 0 and r['state'] == raws[i - 1]['state'] and r['state'] != cur:
            cur = r['state']
        conf.append(cur)
    return raws, conf


def regime(src, dst):
    data = json.load(open(src))
    today = pd.Timestamp(data['now_et'], tz=ET).date()
    spy, qqq = frame(data['spy']), frame(data['qqq'])
    health = []
    if spy.index[-1] != today:
        out = dict(ok=False, why=f'SPY has no bar for {today} (last bar {spy.index[-1]}): holiday or late data')
        json.dump(out, open(dst, 'w'), indent=1)
        print(out['why'])
        return
    if qqq.index[-1] != today:
        health.append(f'QQQ has no bar for {today}; its last bar is {qqq.index[-1]}')
    raws, conf = confirmed_series(spy, qqq)
    if len(conf) < 15:
        health.append(f'only {len(conf)} sessions of regime history (send 120 daily bars)')
    now, prev = conf[-1], conf[-2]
    days = 1
    while days < len(conf) and conf[-1 - days] == now:
        days += 1
    out = dict(ok=True, regime=now, regime_yesterday=prev, changed=now != prev,
               better=now != prev and RANK[now] > RANK[prev], worse=now != prev and RANK[now] < RANK[prev],
               days_in_regime=days, days_counted_from=raws[0]['date'], reading_today=raws[-1],
               raw_yesterday=raws[-2]['state'], health=health,
               last_10=[dict(date=r['date'], raw=r['state'], regime=c) for r, c in zip(raws[-10:], conf[-10:])])
    json.dump(out, open(dst, 'w'), indent=1)
    r = raws[-1]
    print(f"{r['date']} {prev} -> {now} | changed={out['changed']} better={out['better']} | day {days} "
          f"| raw today {r['state']} | SPY {r['spy_close']} vs 20d {r['spy_sma20']} / 50d {r['spy_sma50']} "
          f"| {r['spy_from_60d_high_pct']}% from 60d high")
    for h in health:
        print('HEALTH', h)


def watch(src, dst):
    data = json.load(open(src))
    spy = frame(data['spy'])
    spy_rs = float(spy['close'].iloc[-1] / spy['close'].iloc[-1 - RS_LOOK] - 1) * 100
    rows, out_rows, failed = [], [], []
    for sym, x in data['stocks'].items():
        try:
            d = frame(x.get('daily'))
            if len(d) < SMA_SLOW + 1:
                raise ValueError(f'only {len(d)} daily bars (needs {SMA_SLOW + 1})')
            if d.index[-1] != spy.index[-1]:
                raise ValueError(f'last bar {d.index[-1]} is not the same session as SPY ({spy.index[-1]})')
            c, h, l = d['close'].values, d['high'].values, d['low'].values
            pc = np.r_[np.nan, c[:-1]]
            tr = np.where(np.isnan(pc), h - l, np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc))))
            atr = float(pd.Series(tr).ewm(alpha=1 / ATR_LEN, adjust=False).mean().iloc[-1])
            s20, s50 = float(np.mean(c[-SMA_FAST:])), float(np.mean(c[-SMA_SLOW:]))
            rs = float(c[-1] / c[-1 - RS_LOOK] - 1) * 100 - spy_rs
            dist = (float(c[-1]) - s20) / atr if atr > 0 else float('nan')
            r = dict(symbol=sym, name=x.get('name', ''), close=round(float(c[-1]), 2), sma20=round(s20, 2),
                     sma50=round(s50, 2), atr=round(atr, 2), rs_vs_spy_20d=round(rs, 1),
                     dist_sma20_atr=round(dist, 2))
            why = []
            if c[-1] <= s50:
                why.append('below its 50-day average')
            if rs <= 0:
                why.append(f'weaker than SPY over 20 days ({rs:+.1f} pts)')
            if not (NEAR_LO_ATR <= dist <= NEAR_HI_ATR):
                why.append(f'{dist:+.1f} ATR from its 20-day average (wants {NEAR_LO_ATR} to +{NEAR_HI_ATR})')
            if why:
                r['why'] = '; '.join(why)
                out_rows.append(r)
            else:
                r['why'] = (f'holding above its 50-day ({s50:.2f}), {rs:+.1f} pts stronger than SPY over 20 days, '
                            f'sitting {dist:+.1f} ATR from its 20-day average {s20:.2f}: the level to watch for a retest')
                rows.append(r)
        except Exception as e:
            failed.append(dict(symbol=sym, why=f'{type(e).__name__}: {e}'))
    rows.sort(key=lambda r: -r['rs_vs_spy_20d'])
    out = dict(spy_20d_pct=round(spy_rs, 2), watch=rows[:MAX_WATCH], also_passed=rows[MAX_WATCH:],
               not_listed=out_rows, failed=failed,
               counts=dict(checked=len(data['stocks']), passed=len(rows), out=len(out_rows), failed=len(failed)))
    json.dump(out, open(dst, 'w'), indent=1)
    print(json.dumps(out['counts']), '| SPY 20d', out['spy_20d_pct'])
    for r in rows[:MAX_WATCH]:
        print('WATCH', r['symbol'], r['why'])
    for r in out_rows:
        print('OUT  ', r['symbol'], r['why'])
    for r in failed:
        print('FAIL ', r['symbol'], r['why'])


if __name__ == '__main__':
    if len(sys.argv) != 4 or sys.argv[1] not in ('regime', 'watch'):
        sys.exit('usage: python3 market_regime.py regime input.json regime.json | watch watch_input.json watch.json')
    (regime if sys.argv[1] == 'regime' else watch)(sys.argv[2], sys.argv[3])
