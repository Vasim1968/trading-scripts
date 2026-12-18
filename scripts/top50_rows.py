# top50_rows.py v1.0 - turns IBKR daily bars into the rows top50_scan.py reads. Fetches nothing.
# Same maths as TradingView: SMA incl. today, RSI(14) and ATR(14) on Wilder's average, 52-week high over the last
# 365 days incl. today, relative volume = today's volume / its 10-day average incl. today (as TradingView's
# relative_volume_10d_calc). Checked 16 Dec 2026 on NVDA, JPM, MU, GEV, XOM, LRCX: SMA, RSI and the 52-week high match
# TradingView to the cent, ATR within 0.3%; relative volume reads 0.0-0.1x lower (IBKR counts a little less volume).
# Usage: python3 top50_rows.py bars.json rows.json
# bars.json: {"today": "YYYY-MM-DD" (New York), "stocks": {"NVDA": <IBKR get_price_history reply>, ...}}
import json
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
NEED = 201          # completed sessions needed for the 200-day average (plus the previous close)


def rma(values, n):
    """TradingView ta.rma: seeded with the simple average of the first n values."""
    if len(values) < n:
        return None
    avg = sum(values[:n]) / n
    for v in values[n:]:
        avg += (v - avg) / n
    return avg


def bars(reply):
    if not reply or not reply.get('time'):
        raise ValueError('no bars in the IBKR reply')
    n = len(reply['time'])
    for k in ('open', 'high', 'low', 'close', 'volume'):
        if len(reply.get(k) or []) != n:
            raise ValueError(f'IBKR reply is cut short: {len(reply.get(k) or [])} {k} values for {n} times')
    out = {}
    for i, t in enumerate(reply['time']):
        d = datetime.fromisoformat(str(t).replace('Z', '+00:00')).astimezone(NY).date()
        out[d] = (float(reply['high'][i]), float(reply['low'][i]), float(reply['close'][i]), float(reply['volume'][i]))
    return [(d, *out[d]) for d in sorted(out)]          # one bar per day, oldest first


def row(sym, reply, today):
    b = bars(reply)
    if b[-1][0] != today:
        raise ValueError(f'no bar for {today} (last bar {b[-1][0]}): halted or data late')
    if len(b) < NEED:
        raise ValueError(f'only {len(b)} daily bars (needs {NEED})')
    hi = [x[1] for x in b]
    lo = [x[2] for x in b]
    c = [x[3] for x in b]
    v = [x[4] for x in b]
    gains = [max(c[i] - c[i - 1], 0.0) for i in range(1, len(c))]
    losses = [max(c[i - 1] - c[i], 0.0) for i in range(1, len(c))]
    ag, al = rma(gains, 14), rma(losses, 14)
    rsi = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    tr = [hi[0] - lo[0]] + [max(hi[i] - lo[i], abs(hi[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(1, len(c))]
    year_ago = today - timedelta(days=365)
    last10 = v[-10:]
    return dict(symbol=sym, close=c[-1], low=lo[-1], high=hi[-1],
                chg_pct=round((c[-1] / c[-2] - 1) * 100, 4),
                sma20=round(sum(c[-20:]) / 20, 4), sma50=round(sum(c[-50:]) / 50, 4),
                sma200=round(sum(c[-200:]) / 200, 4), rsi=round(rsi, 2), atr=round(rma(tr, 14), 4),
                high52=max(x[1] for x in b if x[0] > year_ago),
                rel_vol=round(v[-1] / (sum(last10) / 10), 3) if sum(last10) > 0 else None)


def main(src, dst):
    data = json.load(open(src))
    today = date.fromisoformat(data['today'])
    rows, health = [], []
    for sym, reply in data['stocks'].items():
        try:
            rows.append(row(sym, reply, today))
        except Exception as e:
            health.append(f'{sym}: {type(e).__name__}: {e}')
    json.dump(dict(rows=rows, health=health, source='IBKR daily bars'), open(dst, 'w'), indent=1)
    print(f'{len(rows)} rows from IBKR daily bars, {len(health)} problems')
    for h in health:
        print('PROBLEM', h)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('usage: python3 top50_rows.py bars.json rows.json')
    main(sys.argv[1], sys.argv[2])
