# Backtest notes (hourly, ~3 months, 6 major pairs)

Grid: EMA (6/24, 8/32, 12/48, 20/72) x threshold (0.4/0.55/0.8/1.0/1.2)
x top-N (2/3/4) x rebalance (1h/4h/8h/24h) x deadband x scale,
costs 0.5/1/2/5 bp per trade, MPPM(gamma=10) on daily splits.

Findings:
- Fast EMA + hourly rebalance: turnover 25-50x equity/quarter,
  negative MPPM after 1 bp costs. Churn is the killer.
- EMA(20/72), threshold >= 0.8, top-2/3, 4h-24h rebalance, wide
  deadband: positive MPPM at 0.5-1 bp, near-flat at 2 bp, max
  drawdown roughly -0.3% to -0.6% at base scale.
- Scaling size up ~3x kept MPPM positive at 1 bp with drawdown
  ~-1.7% quarterly; 6-8x scale degraded MPPM (variance penalty).
- Chosen live parameters sit at the robust middle: EMA(20/72),
  threshold 1.0, top-3, 4h rebalance, 3.5% deadband, gross cap 65%.

Caveat: backtest is a parameter-robustness check, not a promise;
the live race is five trading days and spread/fee reality on
predicted.gg decides. Sizing and guards assume costs up to ~2 bp.
