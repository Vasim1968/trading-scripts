# trading-scripts

Python helpers used by Vasim's Claude scheduled tasks. Each task downloads its script from a pinned commit,
checks the copy-check code below, then runs it. The scripts fetch nothing themselves and hold no keys,
account numbers, sheet IDs or email addresses.

| Script | Used by | Version | Copy check |
|---|---|---|---|
| scripts/ipp_shortlist.py | IPP Shortlist | v1.15 | 187f75ccc4d5 |
| scripts/inplay_sync.py | IPP Shortlist (v1.4, 79a8fe5757a1), IN PLAY TODAY sync (v1.5) | v1.5 | f76f755afa34 |
| scripts/score_movers.py | Trading Desk (pre / post) | v1.7 | 300341ab6341 |
| scripts/ipp_scorecard.py | Trading Desk (post / Sunday) | v1.4 | d36616af7763 |
| scripts/market_regime.py | Trading Desk (post: market trend) | v1.0 | 1a93f8e4b703 |
| scripts/top50_rows.py | TOP 50 Daily Watch | v1.0 | 2990e37d4cf9 |
| scripts/top50_scan.py | TOP 50 Daily Watch | v1.1 | a676eeb8d35a |
| scripts/smallcap_sim.py | Small-Cap Momentum Paper Test | v1.0 | 90424995abe7 |
| scripts/position_guard.py | Position Guard | v1.0 | 68e13fc3bb40 |

Copy check = first 12 characters of sha256 of the file with leading and trailing whitespace stripped.

A change to a script is a new commit plus an update to the task prompts that point at it (new commit id and
new copy check). Tasks never run from `main` directly, so a push alone changes nothing that is live.
