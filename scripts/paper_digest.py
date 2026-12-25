# paper_digest.py  v1.1  (25 Dec 2026)
# v1.1: digest.json also has "table", one row per test, best average first, for the Sunday scorecard. Email unchanged.
# One email for every paper test. Reads the saved Google Sheets replies of the logs, scores them by the rule each test
# fixed before it started, and writes the finished email. Fetches and sends nothing. Results in R only.
# Usage: python3 paper_digest.py digest_input.json digest.json
# digest_input.json: {"day": "YYYY-MM-DD", "ipp": "<file>", "orb": "<file>", "gap": "<file>", "small": "<file>",
#                     "ipp_result": "<paper.json, optional>", "problems": ["..."]}
# A log that cannot be read is named in the email, never skipped silently.
# digest.json: {"subject", "html", "line", "problems", "table"}
import html
import json
import sys

LOG = 'https://docs.google.com/spreadsheets/d/'
IDS = dict(ipp='1TzHpQsb6_uFSTRnRlB0xX6avJ8-vg5EcPfRBnVb7tZU', orb='1SWd1E74D5Ejog2XBQfWvgAf6oV2FzEdrFXliPwEymzg',
           gap='1nfaCx8KMun_ph0jdXISngcaC2jEMXrzv-Z96V3K9-To', small='1Xua3pfC1sBEwiSRaZmEe8T-ehCgCZJJtSLg1EWA_B_I')
GREEN, RED, NAVY, GREY = '#1e6b45', '#a4262c', '#14284b', '#5f6675'
esc = lambda x: html.escape(str(x))


def num(x):
  try:
    return float(str(x).strip())
  except ValueError:
    return None


def rows(path, need):
  v = json.load(open(path)).get('values') or []
  if not v:
    raise ValueError('the sheet reply had no rows')
  miss = [k for k in need if k not in v[0]]
  if miss:
    raise ValueError('column missing: ' + ', '.join(miss))
  return [dict(zip(v[0], list(r) + [''] * (len(v[0]) - len(r)))) for r in v[1:]]


def ipp(path):
  out, seen = [], set()
  for r in rows(path, ('date', 'symbol', 'side', 'entry_time', 'R_net')):
    k = (r['date'], r['symbol'], r['entry_time'])
    if num(r['R_net']) is not None and k not in seen:
      seen.add(k)
      out.append((r['date'], r['date'], r['symbol'], f"{r['side']} {r['entry_time']} at {r.get('entry', '')}, {r.get('exit_reason', '')}", num(r['R_net'])))
  return out


def orb(path):
  return [(r['date'], r['date'], r['ticker'], f"{r.get('side', '')} at {r.get('entry_fill', '')}, {r.get('exit_reason', '')}", num(r['r_cost_adj']))
          for r in rows(path, ('date', 'ticker', 'filled', 'r_cost_adj')) if r['filled'] == 'yes' and num(r['r_cost_adj']) is not None]


def gap(path):
  # scored by entry day, reported on the day it closed
  return [(r['entry_date'], r['exit_date'], r['ticker'], f"BUY at {r.get('entry_fill', '')}, {r.get('exit_reason', '')}", num(r['r_cost_adj']))
          for r in rows(path, ('entry_date', 'exit_date', 'ticker', 'status', 'r_cost_adj')) if r['status'] == 'closed' and num(r['r_cost_adj']) is not None]


def small(s):
  def f(path):
    return [(r['date'], r['date'], r['ticker'], f"BUY {r[s + '_entry_time']} at {r[s + '_entry']}, {r[s + '_exit_reason']}", num(r[s + '_R_net']))
            for r in rows(path, ('date', 'ticker', 'qualifies', s + '_entry_time', s + '_entry', s + '_exit_reason', s + '_R_net'))
            if r['qualifies'] == 'Y' and num(r[s + '_R_net']) is not None]
  return f


def stats(ts):
  n = len(ts)
  if not n:
    return dict(n=0)
  r = [t[4] for t in ts]
  days = {}
  for t in ts:
    days.setdefault(t[0], []).append(t[4])
  m = [sum(x) / len(x) for x in days.values()]
  a = sum(m) / len(m)
  sd = (sum((x - a) ** 2 for x in m) / (len(m) - 1)) ** .5 if len(m) > 1 else 0
  w, l = sum(x for x in r if x > 0), -sum(x for x in r if x <= 0)
  return dict(n=n, win=100 * sum(x > 0 for x in r) / n, avg=sum(r) / n, total=sum(r), pf=w / l if l > 0 else float('inf'),
              t=a / (sd / len(m) ** .5) if sd > 0 else None)


std = lambda s: s['avg'] >= .20 and s['pf'] >= 1.30 and (s['t'] or 0) >= 2
TESTS = [('In Play Pullback, auto paper', 'ipp', ipp, 30, lambda s: s['n'] >= 100 and s['avg'] >= .10 and (s['t'] or 0) >= 3),
         ('Opening range breakout, 5 minutes', 'orb', orb, 30, std), ('Earnings gap', 'gap', gap, 30, std),
         ('Small-cap, pre-market high break', 'small', small('A'), 60, lambda s: (s['t'] or 0) >= 3),
         ('Small-cap, first pullback', 'small', small('B'), 60, lambda s: (s['t'] or 0) >= 3)]


def verdict(s, need, ok):
  if s['n'] < need:
    return f"TOO EARLY, {s['n']} of {need}"
  return 'NOTHING THERE' if s['avg'] <= 0 else 'PROVEN' if ok(s) else 'PROMISING'


def R(x):
  return f'<b style="color:{GREEN if x > 0 else RED}">{x:+.2f}R</b>'


def main(src, dst):
  x = json.load(open(src))
  day, prob, res = x['day'], list(x.get('problems') or []), []
  for name, key, read, need, ok in TESTS:
    try:
      ts = read(x[key])
      s = stats(ts)
      res.append((name, key, [t for t in ts if t[1] == day], s, verdict(s, need, ok)))
    except Exception as e:
      prob.append(f'{name}: log not read ({type(e).__name__}: {e})')
  today = [t for r in res for t in r[2]]
  tot = sum(t[4] for t in today)
  res.sort(key=lambda r: (r[3]['n'] == 0, -r[3].get('avg', 0)))
  h2 = lambda t: f'<h2 style="font-size:17px;color:{NAVY};border-bottom:2px solid #c9a227;padding-bottom:3px;margin:20px 0 8px">{t}</h2>'
  b = [f'<h1 style="font-size:20px;color:{NAVY};margin:0 0 4px">Paper tests, {esc(day)}</h1>',
       f'<p style="margin:0">{len(today)} trades finished, {R(tot)} in all.</p>' if today else '<p style="margin:0">No paper trades finished.</p>']
  if prob:
    b.append(f'<p style="color:{RED}"><b>Problems</b><br>' + '<br>'.join(esc(p) for p in prob) + '</p>')
  if today:
    b.append(h2('Trades'))
    for name, _, td, _, _ in res:
      if td:
        b.append(f'<p style="margin:8px 0 2px"><b>{name}</b></p><ul style="margin:0;padding-left:18px">' + ''.join(
          f'<li><a href="https://www.tradingview.com/chart/?symbol={esc(t[2])}">{esc(t[2])}</a> {esc(t[3])}: {R(t[4])}</li>' for t in td) + '</ul>')
  if x.get('ipp_result'):
    try:
      notes = json.load(open(x['ipp_result'])).get('notes') or {}
      if notes:
        b.append('<p style="margin:10px 0 2px"><b>In Play Pullback orders not filled or skipped</b></p><ul style="margin:0;padding-left:18px">' + ''.join(
          f"<li>{esc(k)}: {esc('; '.join(v))}</li>" for k, v in list(notes.items())[:8]) + '</ul>')
        if len(notes) > 8:
          b.append(f'<p style="margin:2px 0">and {len(notes) - 8} more</p>')
    except Exception as e:
      b.append(f'<p style="color:{RED}">Unfilled orders not read: {esc(e)}</p>')
  b.append(h2('Running record, best average first'))
  cell = 'style="padding:5px 6px;border-bottom:1px solid #d5dae3;text-align:%s"'
  b.append('<table style="border-collapse:collapse;width:100%;font-size:14px"><tr>' + ''.join(
    f'<th {cell % a}>{t}</th>' for t, a in (('Test', 'left'), ('Trades', 'right'), ('Won', 'right'), ('Average', 'right'), ('Total', 'right'))) + '</tr>')
  for name, key, _, s, v in res:
    c = GREEN if v in ('PROVEN', 'PROMISING') else RED if v == 'NOTHING THERE' else GREY
    f = [str(s['n'])] + ([f"{s['win']:.0f}%", R(s['avg']), R(s['total'])] if s['n'] else ['', '', ''])
    b.append(f'<tr><td {cell % "left"}><a href="{LOG}{IDS[key]}" style="color:{NAVY}">{name}</a><br><span style="color:{c};font-size:12px">{v}</span></td>'
             + ''.join(f'<td {cell % "right"}>{q}</td>' for q in f) + '</tr>')
  b.append('</table>')
  live = [r for r in res if r[3]['n']]
  if live and live[0][3]['avg'] > 0:
    b.append(f"<p><b>Working so far:</b> {live[0][0]}, {live[0][3]['avg']:+.2f}R a trade over {live[0][3]['n']}. <b>Watch:</b> whether that holds as the count grows.</p>")
  elif live:
    b.append(f"<p>Nothing is ahead yet. <b>Watch:</b> {live[0][0]}, the closest so far at {live[0][3]['avg']:+.2f}R a trade over {live[0][3]['n']}.</p>")
  b.append('<p style="font-size:12px;color:#5f6675">Automated note from your scheduled task IPP Auto Paper Trader, covering every paper test. Paper only, no orders '
           'placed. R is the result divided by the risk, after costs. Each verdict uses the rule that test fixed before it started.</p>')
  line = f"{len(today)} trades, {tot:+.2f}R"
  out = dict(subject=('DATA ISSUE - ' if prob else '') + f'PAPER TESTS {day} - {line}',
             html='<div style="font-family:Arial,sans-serif;font-size:15px;color:#17202f;max-width:620px">' + ''.join(b) + '</div>', line=line, problems=prob,
             table=[dict(test=n, trades=s['n'], win_pct=round(s['win']) if s['n'] else None, avg_R=round(s['avg'], 2) if s['n'] else None,
                         verdict=v) for n, _, _, s, v in res])
  json.dump(out, open(dst, 'w'))
  print(out['subject'])
  for name, _, _, s, v in res:
    print(f"  {name}: {s['n']} trades" + (f", avg {s['avg']:+.3f}R, total {s['total']:+.2f}R" if s['n'] else '') + f' - {v}')
  for p in prob:
    print('  PROBLEM', p)


if __name__ == '__main__':
  if len(sys.argv) != 3:
    sys.exit('usage: python3 paper_digest.py digest_input.json digest.json')
  main(*sys.argv[1:])
