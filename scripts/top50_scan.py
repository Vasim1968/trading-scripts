# top50_scan.py v1.1 - daily rule scan of the TOP 50 watchlist. Fetches nothing.
# v1.1: an email goes out only for a setup (PULLBACK, NEW HIGH or BIG MOVE). WEAKENING alone no longer sends one.
# Usage: python3 top50_scan.py rows.json results.json
# rows.json: {"rows": [{"symbol", "close", "low", "high", "chg_pct", "sma20", "sma50", "sma200", "rsi", "atr",
#                      "high52", "rel_vol"}, ...]}  (null where the source has no value)
import json
import sys

RSI_LO, RSI_HI = 35, 55      # pullback zone for RSI(14)
NEAR_ATR = 0.25              # low within this many daily ATRs above the average counts as a touch
VOL_X = 1.5                  # relative volume needed with a new 52-week high
BIG_MOVE = 4.0               # % day change that asks for the news
ORDER = {'PULLBACK': 0, 'NEW HIGH': 1, 'BIG MOVE': 2, 'WEAKENING': 3}


def f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def scan(r):
    c, lo, hi, chg = f(r.get('close')), f(r.get('low')), f(r.get('high')), f(r.get('chg_pct'))
    s20, s50, s200 = f(r.get('sma20')), f(r.get('sma50')), f(r.get('sma200'))
    rsi, atr, h52, rv = f(r.get('rsi')), f(r.get('atr')), f(r.get('high52')), f(r.get('rel_vol'))
    if c is None:
        raise ValueError('no close')
    flags, skipped = [], []
    up = None if None in (s50, s200) else (c > s200 and s50 > s200)
    if None in (up, rsi, atr, lo, s20):
        skipped.append('pullback (missing sma/rsi/atr/low)')
    elif up and RSI_LO <= rsi <= RSI_HI:
        for name, ma in (('20-day', s20), ('50-day', s50)):
            if c > ma and lo <= ma + NEAR_ATR * atr:
                flags.append(['PULLBACK', f'uptrend pullback holding its {name} average {ma:.2f} (low {lo:.2f}, '
                                          f'close {c:.2f}), RSI {rsi:.0f}: the level to watch for a retest buy'])
                break
    if None in (hi, h52, rv):
        skipped.append('new high (missing high/52w high/rel volume)')
    elif hi >= h52 * 0.999 and rv >= VOL_X:
        flags.append(['NEW HIGH', f'at its 52-week high {h52:.2f} on {rv:.1f}x normal volume: strength, but do '
                                  f'not chase - wait for a retest of the breakout level'])
    if None not in (s50, s200) and c < s200 and s50 > s200:
        flags.append(['WEAKENING', f'closed below its 200-day average {s200:.2f} while the 50-day is still above it: '
                                   f'trend at risk'])
    if chg is None:
        skipped.append('big move (missing change %)')
    elif abs(chg) >= BIG_MOVE:
        flags.append(['BIG MOVE', f'{chg:+.1f}% today: check the news'])
    return dict(symbol=r['symbol'], close=c, chg_pct=chg, uptrend=up, rsi=rsi, flags=flags, skipped=skipped)


def main(src, dst):
    data = json.load(open(src))
    rows, failed = [], []
    for r in data['rows']:
        try:
            rows.append(scan(r))
        except Exception as e:
            failed.append(dict(symbol=r.get('symbol'), why=f'{type(e).__name__}: {e}'))
    hits = sorted([r for r in rows if r['flags']], key=lambda r: min(ORDER[x[0]] for x in r['flags']))
    opp = [r for r in hits if any(x[0] != 'WEAKENING' for x in r['flags'])]
    out = dict(hits=hits, quiet=[r['symbol'] for r in rows if not r['flags']], failed=failed,
               skipped={r['symbol']: r['skipped'] for r in rows if r['skipped']},
               counts=dict(checked=len(data['rows']), scanned=len(rows), hits=len(hits), opportunities=len(opp),
                           weakening=sum(1 for r in hits if any(x[0] == 'WEAKENING' for x in r['flags'])),
                           failed=len(failed), in_uptrend=sum(1 for r in rows if r['uptrend'])),
               send=bool(opp) or len(failed) > 5)
    json.dump(out, open(dst, 'w'), indent=1)
    print(json.dumps(out['counts']), '| send', out['send'])
    for r in hits:
        for x in r['flags']:
            print(f"{x[0]:9} {r['symbol']:6} {x[1]}")
    for x in failed:
        print('FAILED   ', x['symbol'], x['why'])
    if out['skipped']:
        print('SKIPPED RULES', json.dumps(out['skipped']))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('usage: python3 top50_scan.py rows.json results.json')
    main(sys.argv[1], sys.argv[2])
