# inplay_sync.py v1.5 - works out today's IN PLAY TODAY watchlist. Fetches nothing.
# v1.5: the PRE phase loads the MOVING DOWN stocks as well as the MOVING UP ones (up to 10 a side), so SELL alerts are
#       live from the open like BUY alerts; asked for by Vasim 23 Dec 2026. The DAY phase is unchanged.
# v1.4: a DEVELOPING stock with the trend goes on the list at 75% of its bar (was 90%), approved by Vasim 23 Dec 2026.
# v1.3: the pre-market email's date check accepts "21 December 2026", "December 21, 2026", "Dec 21, 2026",
#       "Monday, December 21" style dates and 2026-12-21 (it only knew the first, so on 21 Dec 2026 the list
#       started the day empty).
# v1.2: (1) PRE phase (the 9:17 run): the list is the MOVING UP stocks of today's pre-market email, so the alert is
#       live from the open; (2) a DEVELOPING stock with the trend and at 90% or more of its bar goes on the list.
# v1.1: reads the Runs tab too, so a run that listed nothing empties the list at once and a missed run is reported;
#       a share-class symbol matches with a space or a dot (HEI A = HEI.A); says which problems are new today.
# Usage: python3 inplay_sync.py sync_input.json sync.json
# sync_input.json: {"today": "YYYY-MM-DD", "now": "HH:MM" (New York), "phase": "PRE" or "DAY", "clear": false,
#                   "tv_ok": true, "rows": <Sheets values of Untitled!A:G>, "runs": <Sheets values of Runs!A:H>,
#                   "current": ["NASDAQ:AAA", ...], "pre_file": "<file with the pre-market email>" (PRE only; "" if none)}
import json
import re
import sys
from datetime import date

IN_PLAY = {'READY', 'NEAR', 'WAIT', 'EXPIRED'}   # in play with the trend; NO TREND stays off
NEAR_MISS = 0.75                                 # DEVELOPING goes on at this share of its bar (gain / need)
FRESH_MIN = 75                                   # only the latest shortlist run, and only if it is this recent
MAX_PRE = 10                                     # a side
PRE_END = re.compile(r'^\W*(EARNINGS|COMPANY NEWS|MOVING WITH NO CLEAR NEWS|FILTERED OUT|DATA HEALTH)\b')
PRE_SYM = re.compile(r'tradingview\.com/chart/\?symbol(?:%3D|=)([A-Z]{1,5}(?:[.][A-Z])?)\b')


def minutes(hhmm):
    h, m = str(hhmm).split(':')[:2]
    return int(h) * 60 + int(m)


def norm(sym):
    return str(sym).split(':')[-1].upper().replace('.', ' ').strip()


def on_list(r):
    st = str(r[4]).strip().upper()
    if st in IN_PLAY:
        return True
    if st == 'DEVELOPING' and len(r) >= 7:
        try:
            gain, need = abs(float(r[5])), float(r[6])
        except (TypeError, ValueError):
            return False
        return need > 0 and gain >= NEAR_MISS * need
    return False


def email_text(raw):
    """The file is the email's plain text, or a saved Gmail reply (JSON) that holds it as plaintextBody."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == 'plaintextBody' and isinstance(v, str):
                    found.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and x.lstrip()[:1] in ('{', '['):
            try:
                walk(json.loads(x))
            except ValueError:
                pass

    walk(raw)
    return max(found, key=len) if found else raw


def dated(text, d):
    """True if the text carries date d in any usual English form (day-month or month-day, full or short month
    name, with or without the weekday, comma or year), or as YYYY-MM-DD."""
    if d.isoformat() in text:
        return True
    months = f'(?:{d:%B}|{d:%b})\\.?'
    day = rf'0?{d.day}(?:st|nd|rd|th)?'
    year = rf'(?:,?\s+{d.year})?'
    pats = [rf'\b{day}\s+{months}{year}\b', rf'\b{months}\s+{day}\b{year}']
    return any(re.search(p, text, re.IGNORECASE) for p in pats)


def premarket(path, today):
    """Tickers of the MOVING UP and MOVING DOWN cards in today's pre-market email. Returns (tickers, problem)."""
    if not path:
        return [], 'no pre-market email dated today was found'
    try:
        text = email_text(open(path, encoding='utf-8').read())
    except OSError as e:
        return [], f'the pre-market email could not be read ({e})'
    d = date.fromisoformat(today)
    if not dated(text, d):
        return [], f'the pre-market email is not dated {d:%B} {d.day}, {d.year}'
    sides, side = {}, None
    for line in text.splitlines():
        head = re.match(r'^\W*MOVING (UP|DOWN)\W*$', line)
        if head:
            side = sides.setdefault(head.group(1), [])
            continue
        if side is not None and PRE_END.match(line):
            break
        if side is not None and line.lstrip().startswith('|'):
            for s in PRE_SYM.findall(line.split('|')[1]):
                if norm(s) not in side:
                    side.append(norm(s))
    missing = [k for k in ('UP', 'DOWN') if k not in sides]
    out = list(dict.fromkeys(sides.get('UP', [])[:MAX_PRE] + sides.get('DOWN', [])[:MAX_PRE]))
    return out, (f"the pre-market email has no MOVING {' or MOVING '.join(missing)} section" if missing else '')


def main(src, dst):
    d = json.load(open(src))
    today, current, now = d['today'], d.get('current', []), minutes(d['now'])
    pre = str(d.get('phase', 'DAY')).upper() == 'PRE'
    rows = [r for r in d.get('rows', []) if len(r) >= 5 and str(r[0]) == today and ':' in str(r[1])]
    tab = [r for r in d.get('runs', []) if len(r) >= 3 and str(r[0]) == today and ':' in str(r[1])]
    runs = [r for r in tab if str(r[2]).strip().upper() != 'SYNC']
    told = {str(r[6]).strip() for r in tab if str(r[2]).strip().upper() == 'SYNC' and len(r) >= 7}
    times = [minutes(r[1]) for r in rows] + [minutes(r[1]) for r in runs]
    last = max(times, default=None)
    fresh = last is not None and 0 <= now - last <= FRESH_MIN
    newest = [r for r in rows if minutes(r[1]) == last]
    latest = {norm(r[2]): str(r[4]).strip().upper() for r in newest}
    keep = {norm(r[2]) for r in newest if on_list(r)}
    problems, pre_problem = {}, ''
    if d.get('clear'):
        target = []
    elif pre:
        target, pre_problem = premarket(d.get('pre_file'), today)
        target = sorted(target)
        if pre_problem:
            problems['PREMARKET'] = pre_problem + (': only the other side was loaded' if target else
                                                   ': IN PLAY TODAY starts the day empty')
    else:
        target = sorted(keep) if fresh else []
    cur = {norm(c): c for c in current}
    to_add = [s for s in target if s not in cur]
    to_remove = [full for bare, full in cur.items() if bare not in target]
    last_txt = None if last is None else f'{last // 60:02d}:{last % 60:02d}'
    if not d.get('clear') and not pre and not fresh:
        problems['MISSED'] = (f'the shortlist has logged no run since {last_txt}' if last_txt else
                              'the shortlist has logged no run today') + ': IN PLAY TODAY was emptied'
    if not d.get('tv_ok', True) and (target or d.get('clear')):
        want = ', '.join(target) if target else 'nothing (empty it)'
        problems['TV ' + want] = ('TradingView could not be reached, so its IN PLAY TODAY list was not updated; '
                                  'it should hold: ' + want)
    out = dict(phase='PRE' if pre else 'DAY', target=target, to_add=to_add, to_remove=to_remove, last_run=last_txt,
               fresh=fresh, near_miss=sorted(s for s in keep if latest.get(s) == 'DEVELOPING'),
               dropped={s: st for s, st in latest.items() if s not in keep}, changed=bool(to_add or to_remove),
               problems=problems, notify=[k for k in problems if k not in told])
    json.dump(out, open(dst, 'w'), indent=1)
    print(json.dumps(out))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('usage: python3 inplay_sync.py sync_input.json sync.json')
    main(sys.argv[1], sys.argv[2])
