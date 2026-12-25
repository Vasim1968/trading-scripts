# pack_bars.py  v1.0  (24 Dec 2026)
# Builds paper_input.json for ipp_paper.py from IBKR replies that were saved straight to files, so price bars are never
# read or retyped by Claude. Fetches nothing and changes no number.
# Usage: python3 pack_bars.py map.json YYYY-MM-DD paper_input.json
# map.json: {"SYM": {"from": "HH:MM", "list": "...", "daily": "<file>", "m15": "<file>", "m1": "<file, optional>"}}
# A stock is left out, by name, if a file is missing, cut short, used twice, has no bar for the day, or if its files
# disagree on that day's close (a sign that two stocks' files were mixed up).
import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
FIELDS = ('time', 'open', 'high', 'low', 'close', 'volume')
MAX_GAP = 0.025                                          # last traded bar against the official close


def load(path):
  d = json.load(open(path))
  for k in FIELDS:
    if not isinstance(d.get(k), list) or not d['time'] or len(d[k]) != len(d['time']):
      raise ValueError(f'file is not a complete price reply ({k})')
  return d


def close_on(d, day):
  c = [d['close'][i] for i, t in enumerate(d['time'])
       if datetime.fromisoformat(t.replace('Z', '+00:00')).astimezone(NY).date().isoformat() == day]
  if not c:
    raise ValueError(f'no bar for {day}')
  return float(c[-1])


def main(src, day, dst):
  m = json.load(open(src))
  used, out, bad = {}, {}, []
  for sym, x in m.items():
    try:
      s = {'from': x['from'], 'list': x['list']}
      for k in ('daily', 'm15', 'm1'):
        if not x.get(k):
          if k == 'm1':
            continue
          raise ValueError(f'no {k} file')
        if x[k] in used:
          raise ValueError(f'{k} file is also used for {used[x[k]]}')
        used[x[k]] = sym
        s[k] = load(x[k])
      ref = close_on(s['daily'], day)
      for k in ('m15', 'm1'):
        if k in s:
          c = close_on(s[k], day)
          if abs(c / ref - 1) > MAX_GAP:
            raise ValueError(f'{k} closes at {c}, daily at {ref}: files may be mixed up')
      out[sym] = s
    except Exception as e:
      bad.append(f'{sym} left out: {e}')
  json.dump({'date': day, 'stocks': out}, open(dst, 'w'))
  print(f'{len(out)} of {len(m)} stocks packed for {day}')
  for b in bad:
    print('PROBLEM', b)


if __name__ == '__main__':
  if len(sys.argv) != 4:
    sys.exit('usage: python3 pack_bars.py map.json YYYY-MM-DD paper_input.json')
  main(*sys.argv[1:])
