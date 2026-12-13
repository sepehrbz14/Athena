# Synthetic acceptance financial output audit

## Scope and artifacts

Repository `sepehrbz14/Athena`, commit `3a1eb9bf70ec691d2d1bf9d4f1e5743f44d876d8`, Actions run `49120751617`; Ubuntu artifact `16679340224`; Windows artifact `16678777324`.

Both artifact sets passed all 11 report-file SHA-256 checks. Financial report files are byte-identical across platforms. Synthetic CSV inputs differ only in LF versus CRLF; normalized contents match.

## Trade reconstruction

The source records are `fills.csv` for prices/quantity/costs, `cash_ledger.csv` for fees and funding cash movements, `trade_history.csv` for final trade accounting, `account_history.csv` and `summary.json` for ending account values, and `event_history.jsonl` for event chronology.

| Component | Independent calculation | Result (USDT) |
|---|---|---:|
| Quantity | `fills.csv` fill quantity | 9.756002380464583 BTC |
| Entry | raw 100.00; executed 100.05 | — |
| Exit | raw 130.00; executed 129.935 | — |
| Raw gross | `9.756002380464583 × (130 − 100)` | 292.68007141393747 |
| Execution gross | `9.756002380464583 × (129.935 − 100.05)` | 291.55813114018406 |
| Entry slippage | `quantity × abs(100.05 − 100)` | 0.4878001190232014 |
| Exit slippage | `quantity × abs(129.935 − 130)` | 0.6341401547301757 |
| Total slippage | entry + exit | 1.1219402737533772 |
| Total fees | entry fee + exit fee from fills / ledger | 1.1218671037355734 |
| Funding | 0.00304875 + 0.00396338 from ledger | 0.00701212671095892 |
| Final net | `291.55813114018406 − 1.1218671037355734 − 0.00701212671095892` | 290.42925190973756 |

The independent raw-to-net identity also reconciles: `292.68007141393747 − 1.1219402737533772 − 1.1218671037355734 − 0.00701212671095892 = 290.42925190973756` (rounding at displayed precision). Initial equity is 10,000 USDT; final equity is `10,000 + 290.42925190973756 = 10,290.429251909738 USDT`.

Cash-ledger reconciliation: initial cash 10,000 plus execution gross 291.55813114018406 less fees 1.1218671037355734 less funding 0.00701212671095892 gives final cash/equity 10,290.429251909738 USDT with the position closed. This matches the final account snapshot and summary.

## Funding chronology and event P&L contract

At the pinned commit, `portfolio_simulator.py` detects/fills intrabar exits first and stores the exited position in `funding_targets`; the later funding phase applies elapsed-time funding through the candle close using `apply_funding_after_close`. This preserves the frozen Phase 1 elapsed-time convention. It is an explicit candle-level approximation: an exit detected within a candle still receives funding through that candle's close. It does not claim to reconstruct the exact intrabar exchange funding instant.

The `POSITION_CLOSED` event is emitted at exit decision/fill time before the post-close funding adjustment. Its P&L of 290.43321529 USDT is therefore provisional at that point in the event stream. The later 00:45 funding debit of 0.00396338 USDT finalizes the trade: `290.43321529 − 0.00396338 = 290.42925191 USDT`, as reported in `trade_history.csv` and `summary.json`. The event stream and final trade report represent different lifecycle stages; consumers must not treat the close-event P&L as final. Final trade accounting and ledger values are authoritative after funding finalization. This audit records that distinction without changing the frozen accrual convention.

## Fill slippage reporting defect and correction

At the pinned commit, the `POSITION_CLOSED` fill row was populated from `normalize_trade(...)["slippage_cost"]`, which is the combined trade slippage. Thus the exit row reported 1.1219402737533772 USDT instead of the exit fill's 0.6341401547301757 USDT. This repeats the 0.4878001190232014 USDT entry cost in the exit row and makes summing fill costs double-count entry slippage.

The exporter now calculates the exit row as `abs(exit fill price − exit raw price) × quantity`. Entry and exit `fills.csv.slippage_usdt` values are per-fill; trade-level `slippage_cost` in `trade_history.csv` and `trade_slippage_cost_usdt` in `summary.json` remain combined totals. A focused regression checks both fill calculations, their sum against trade slippage, and absence of duplicate cost.

## Provenance discrepancy

The outer manifest's `source_worktree_dirty=false` and nested ingestion manifest's `source_code.dirty=true` came from different scopes: the portfolio report checked its declared source file set, while ingestion marked dirty for any Git status entry in the repository. Generated/unrelated files could therefore make the nested flag true even when the ingestion module was unchanged. Separately, `ingestion_module_sha256` hashed raw module bytes, so Windows CRLF and Ubuntu LF produced different hashes despite equivalent source text.

The ingestion provenance now scopes its dirty check to `crypto_bot/frozen_signal_ingestion.py` and hashes module bytes after CRLF-to-LF normalization, matching the source hash policy documented by the outer manifest. The dirty status remains reported; actual changes to the ingestion module still set it true. Platform line-ending differences no longer change the module hash.

## Tests and disposition

Focused local validation on the clean pinned checkout: `python -m unittest tests.test_portfolio_cli tests.test_frozen_signal_ingestion -v` passed (22 tests). Full discovery on the local Windows sandbox encountered environment issues; CI below is authoritative and passed the complete suite on both platforms with declared dependencies.

GitHub Actions run [49124052632](https://github.com/sepehrbz14/Athena/actions/runs/49124052632) on commit `5cd130c429422a1c5f471abc1abf53f7fee70232` completed successfully on both `ubuntu-latest` and `windows-latest`. Each matrix job installed `python -m pip install -e ".[test]"`, prepared runner-local temporary storage, completed `python -m unittest discover -s tests -v`, and uploaded its synthetic acceptance artifacts. Windows `TEMP`, `TMP`, and `TMPDIR` are set to `$RUNNER_TEMP/athena-ci-temp`; the signed replay tests were not skipped.

Fresh artifact references from that run (available until 2027-03-13):

- Ubuntu: [synthetic-acceptance-ubuntu-latest, artifact 16679559082](https://github.com/sepehrbz14/Athena/actions/runs/49124052632)
- Windows: [synthetic-acceptance-windows-latest, artifact 16680416277](https://github.com/sepehrbz14/Athena/actions/runs/49124052632)
- Artifact archive digests: Ubuntu `sha256:0dfdc18c617762b45ec86a075e898c5938b10a84d834778bf46c28101608cd47`; Windows `sha256:d5c702839445bf31131412f8ce1ad713208bdf48e8a3fdb92e92b95e2b3f63d1`.

Both CI jobs reran the synthetic acceptance scenario and published the reports with the per-fill slippage and revised provenance implementation. The funding convention is retained. The confirmed fill-slippage defect and provenance scope/hash discrepancy were corrected with focused coverage. No historical evaluation, holdout access, frozen data/protocol change, exchange connection, or live trading was performed.
