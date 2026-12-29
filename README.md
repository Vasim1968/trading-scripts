# trading-scripts

Python helpers for Vasim's Claude scheduled tasks. Each task downloads its script from a pinned commit, checks the
copy-check code, then runs it. The scripts fetch nothing themselves and hold no keys, account numbers or email addresses.

| Script | Used by | Version | Copy check |
|---|---|---|---|
| scripts/ipp_shortlist.py | IPP Shortlist | v1.18 | 6775efb26eeb |
| scripts/ipp_shortlist.py (commit 5c06bee) | IPP Auto Paper Trader | v1.16 | aa7480d3369a |
| scripts/inplay_sync.py | IPP Shortlist, IN PLAY TODAY sync | v1.5 | f76f755afa34 |
| scripts/pack_json.py | IPP Shortlist, Trading Desk | v1.0 | d860578de889 |
| scripts/score_movers.py | Trading Desk (pre and post) | v1.8 | 5f376537ff9e |
| scripts/ipp_scorecard.py | Trading Desk (post and Sunday) | v1.5 | 6a035170b279 |
| scripts/market_regime.py | Trading Desk (post, market trend) | v1.0 | 1a93f8e4b703 |
| scripts/paper_digest.py | IPP Auto Paper Trader (daily email), Trading Desk (Sunday) | v1.1 | 519cec6f07f0 |
| scripts/ipp_paper.py | IPP Auto Paper Trader | v1.1 | 989e78abe6d5 |
| scripts/pack_bars.py | IPP Auto Paper Trader | v1.0 | c2e248b72431 |
| scripts/swing_day.py | IPP Auto Paper Trader (swing and day setups) | v1.0 | 5150f066539d |
| scripts/smallcap_sim.py | Small-Cap Momentum Paper Test | v1.2 | d7ef229422b9 |

Copy check = first 12 characters of the sha256 of the file with leading and trailing whitespace stripped.

A change to a script is a new commit plus an update to the tasks that point at it (commit id and copy check). Tasks never
run from `main`, so a push alone changes nothing live, and retired scripts stay available in the history.

Retired 25 Dec 2026: top50_rows.py and top50_scan.py (both TOP 50 setups tested "nothing there"), position_guard.py
(its early-exit rule did not raise the average when replayed over 351 real trades).
