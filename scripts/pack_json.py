# pack_json.py  v1.0  (25 Dec 2026)
# Fills a small JSON template from connector replies that were saved straight to files, so price bars and sheet rows are
# never read or retyped by Claude. Fetches nothing and changes no number.
# Usage: python3 pack_json.py template.json out.json
# In the template, "file:<path>" stands for the whole reply in that file and "file:<path>#values" for one key of it
# (a sheet reply with no rows gives []). Everything else is copied as it is.
# A file that is missing, not JSON, an error reply, cut short or used twice is put in as {} (or []) and named as a PROBLEM,
# so the script that reads it reports that stock instead of using wrong prices.
import json
import sys

BARS = ('open', 'high', 'low', 'close', 'volume')


def load(ref, where, used, bad):
  path, _, key = ref[5:].partition('#')
  empty = [] if key == 'values' else {}
  try:
    if path in used:
      raise ValueError(f'the same file is already used for {used[path]}')
    used[path] = where
    d = json.load(open(path))
    if not isinstance(d, dict):
      raise ValueError('not a connector reply')
    if key == 'values' and 'values' not in d and 'range' in d:
      return []
    if key:
      return d[key]
    if 'time' not in d:
      raise ValueError('no price bars in it: ' + json.dumps(d)[:120])
    for k in BARS:
      if not d['time'] or not isinstance(d.get(k), list) or len(d[k]) != len(d['time']):
        raise ValueError(f'price reply is empty or cut short ({k})')
    return d
  except Exception as e:
    bad.append(f'{where}: {type(e).__name__}: {e}')
    return empty


def fill(x, where, used, bad):
  if isinstance(x, dict):
    return {k: fill(v, f'{where}/{k}'.strip('/'), used, bad) for k, v in x.items()}
  if isinstance(x, list):
    return [fill(v, f'{where}/{i}', used, bad) for i, v in enumerate(x)]
  return load(x, where, used, bad) if isinstance(x, str) and x.startswith('file:') else x


def main(src, dst):
  used, bad = {}, []
  json.dump(fill(json.load(open(src)), '', used, bad), open(dst, 'w'))
  print(f'{len(used)} files packed into {dst}')
  for b in bad:
    print('PROBLEM', b)


if __name__ == '__main__':
  if len(sys.argv) != 3:
    sys.exit('usage: python3 pack_json.py template.json out.json')
  main(*sys.argv[1:])
