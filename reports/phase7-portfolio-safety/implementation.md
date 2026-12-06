# Phase 7 — Portfolio Safety and Forced Liquidation

## Implementation

Phase 7 extends the Phase 6 shared-account simulator. It does not read datasets or write to research inputs. Maintenance and liquidation remain internal simulator responsibilities; decision producers receive only immutable snapshots and cannot override safety state or liquidation actions.

## Margin model

For each open position *i*, maintenance margin is `quantity_i × current_mark_i × maintenance_rate_i`. The account requirement is the sum across positions. `maintenance_margin_rate` defaults to 0.005 (0.5%) and can be overridden with an immutable, instrument-sorted `instrument_maintenance_margin_rates` tuple. Rates are validated in [0, 1]. An account is in breach when equity is nonpositive, equity is at or below maintenance, free collateral is below its configured minimum while risk is open, or used plus reserved initial margin exceeds the configured fraction of equity.

Snapshots distinguish used initial margin, reserved margin, reserved collateral, free collateral, maintenance requirement, maintenance utilization (`maintenance / equity`), and initial margin utilization (`(used + reserved) / equity`). Utilization is `None` when equity is nonpositive. Each position exposes maintenance contribution and stop-risk contribution fraction.

## Liquidation policy

An unsafe account immediately cancels pending reservations and rejects new allocations. Positions are ordered by descending maintenance contribution (the largest maintenance requirement is released first), then instrument ID and position ID. At an opening check, liquidation uses the observed open and prior contiguous candle volume; at a close check, it uses the observed close and completed-candle volume. Both use `BarExecutionModel` for slippage and fees. Per timestamp and phase, consumed liquidation participation is tracked so repeated checks cannot spend the same volume twice.

For solvent accounts, the engine uses a deterministic 52-step binary search to find the smallest quantity that restores strict maintenance safety, free-collateral headroom, and the initial-margin cap after modeled costs. If available liquidity cannot restore safety, it consumes that available amount and continues by risk priority. Insolvent accounts are reduced as much as available liquidity permits. No mark-only close or direct equity mutation is used. Each fill is an atomic shared-ledger operation and is reconciled before the next liquidation decision.

The simulator preserves Phase 1's full-candle elapsed funding convention. A liquidation at the open still receives the frozen full-bar funding accrual through candle close; a liquidation at close occurs after that bar's funding and close mark. Partial opening liquidations allocate the current candle's funding to both the exited quantity and the remaining position without double charging.

## Safety lifecycle

- `NORMAL`: entry admission permitted under Phase 6 controls.
- `MARGIN_WARNING`: utilization reached the configured warning threshold; admission remains governed by all hard limits.
- `LIQUIDATION_REQUIRED`: margin, collateral, or insolvency breach; new entries are blocked.
- `LIQUIDATION_IN_PROGRESS`: an auditable forced-reduction transaction is underway; new entries remain blocked.
- `LIQUIDATED_SOLVENT`: costs and reductions restored safety; the current account stays blocked for the rest of the run.
- `INSOLVENT`: equity is nonpositive and exposure remains or executable liquidity is not available.
- `PERMANENTLY_HALTED`: the insolvent account has no positions left to reduce, or no positions can restore solvency. This state cannot be reset. Explicit recovery creates a separately named and funded account linked to the prior account and requires a nonempty authorization ID; the old ledger and history remain intact.

## Test scope and limitations

Synthetic tests cover maintenance rates and warning thresholds, funding-triggered breaches, simultaneous positions and priority, partial liquidations, gap-open pricing, slippage/fees, insufficient liquidity, repeated attempts, blocked entries, insolvency, permanent halt, explicit new-account recovery, deterministic replay, and atomic rollback. No historical selected-signal evaluation, prospective holdout access, paper integration, or exchange execution occurred.

Forced liquidation remains an OHLC-bar approximation using the canonical execution model and its participation assumptions. This is not an exchange liquidation guarantee. Mark-to-market checks occur at observed opens and closes; intrabar liquidation path ordering is not inferred from OHLC extrema.
