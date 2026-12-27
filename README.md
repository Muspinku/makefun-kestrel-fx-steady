# Kestrel FX Steady — Low-Churn MPPM Trend Forex

[![make.fun](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/Muspinku/makefun-kestrel-fx-steady/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/Muspinku/makefun-kestrel-fx-steady/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

Live paper-trading bot for the make.fun Predicted Forex Week 01 race
on predicted.gg, scored by MPPM (gamma=10) over five forex
trading-day splits. Paid places need MPPM > 0, so the design centre
is survival with a real edge: slow trend, low churn, hard guards.

## Strategy
- Universe: six major USD-leg pairs on MASSIVE_FX (EUR, GBP, AUD,
  JPY, CAD, CHF) — USD notional exact, no cross-rate accounting.
- Signal: hourly EMA(20/72) trend + 24h momentum, vol-normalised.
- Selection: top-3 pairs by |score|, threshold |score| >= 1.0.
- Sizing: inverse-vol, max 27% equity per pair, gross cap ~65%,
  net-direction cap 45%, profit-lock shrink after +0.5%/+1% gains.
- Execution: rebalance every 4 hours, 3.5% deadband (anti-churn),
  $6k slices, every order tagged `mf1.<commit8>.<n>`.
- Guards every 5-minute step: halve at -0.45% day drawdown, flatten
  + 12h halt at -0.9% day / -2.5% peak, halve into the New Year
  weekend close, flatten in the final 45 minutes.
- Market-closed awareness via the instruments `tradable` flag
  (weekend / daily rollover pause): no orders while closed.

## Backtest
3 months hourly, parameter grid over EMA pairs, threshold, top-N,
rebalance interval, deadband and scale, with cost sensitivity at
0.5/1/2 bp. Slow trend (20/72) with wide deadband and 4-hour
rebalance was the robust winner; fast hourly variants were negative
after 1 bp costs. See BACKTEST.md.

## Layout
- `main.py` — sandbox entrypoint (copies PREDICTED.json bind receipt)
- `python/main.py` — the live daemon bot (stdlib only)
- `PREDICTED.json` — signed bind receipt for the fresh agent

Secrets are environment-only and never committed.
