# BTC Multi-Signal Information Research

Source SHA-256: `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`; rows=233760; coverage=2020-01-01T00:00:00+00:00 through 2026-08-31T23:45:00+00:00.
Methodology SHA-256: `045808c0f6d164d1a60f7ec2dd11bf010f09a31dd2c0cc601290430d9ba6fa11`. Walk-forward rows: 88132.
Reserved extension read: false. Portfolio evaluation: false.

## Pooled results

See `metrics.csv` for every fold and condition. Higher balanced accuracy and macro-F1 are better; lower Brier is better.

| Task | Horizon | Model | N | Balanced accuracy | Macro-F1 | Brier |
|---|---:|---|---:|---:|---:|---:|
| direction | 1d | M | 1338 | 0.5060105796929788 | 0.4960423130201834 | 0.25038564246484474 |
| direction | 1d | V | 1338 | 0.5068788117847142 | 0.4785512794500807 | 0.25012773882976175 |
| direction | 1d | S | 1338 | 0.5129966633963631 | 0.5103922716627635 | 0.24990730915162204 |
| direction | 1d | M+V | 1338 | 0.5063692701710317 | 0.5041833416462219 | 0.25043874571875774 |
| direction | 1d | M+S | 1338 | 0.5068374673993934 | 0.5032387512639029 | 0.25007314731389624 |
| direction | 1d | V+S | 1338 | 0.5144917657628263 | 0.5118987569807242 | 0.24999595065630908 |
| direction | 1d | M+V+S | 1338 | 0.5124614212188325 | 0.5107745656558509 | 0.2501038604581665 |
| direction | 1d | base_rate | 1338 | 0.5 | 0.33663857213683684 | 0.25002678180459365 |
| direction | 1d | persistence_baseline | 1338 | 0.482694581203725 | 0.482694581203725 | None |
| direction | 1d | train_selected_single | 1338 | 0.5115674885632491 | 0.5045862167224149 | 0.2503940325269432 |
| direction | 1d | full_vs_train_best_single | 1338 | 0.5124614212188325 | 0.5107745656558509 | 0.2501038604581665 |
| persistence | 1d | M | 1338 | 0.49796440956705157 | 0.49747040609874693 | 0.2500047503908949 |
| persistence | 1d | V | 1338 | 0.5161931107218191 | 0.5137786929925505 | 0.2523881737686092 |
| persistence | 1d | S | 1338 | 0.4919380787243931 | 0.4322544651871033 | 0.25074077751630447 |
| persistence | 1d | M+V | 1338 | 0.5133598190983519 | 0.5092670304325814 | 0.2526021977117045 |
| persistence | 1d | M+S | 1338 | 0.4950260984591184 | 0.4852146970452126 | 0.25036609073905314 |
| persistence | 1d | V+S | 1338 | 0.522880840870902 | 0.5208346059972595 | 0.25245004474402954 |
| persistence | 1d | M+V+S | 1338 | 0.5089199528082657 | 0.504233479967835 | 0.25237052555209183 |
| persistence | 1d | base_rate | 1338 | 0.5 | 0.3316683316683317 | 0.25000026284031546 |
| persistence | 1d | persistence_baseline | 1338 | 0.48951369275320866 | 0.4895135247460706 | None |
| persistence | 1d | train_selected_single | 1338 | 0.5161931107218191 | 0.5137786929925505 | 0.2523881737686092 |
| persistence | 1d | full_vs_train_best_single | 1338 | 0.5089199528082657 | 0.504233479967835 | 0.25237052555209183 |
| direction | 3d | M | 1336 | 0.500139823867032 | 0.4445096787244655 | 0.24786035957031421 |
| direction | 3d | V | 1336 | 0.4996650992862217 | 0.3545792486863775 | 0.24892393398977095 |
| direction | 3d | S | 1336 | 0.4977729666339659 | 0.4329249946271223 | 0.24851363247438968 |
| direction | 3d | M+V | 1336 | 0.5001623761036501 | 0.46489941304628035 | 0.2482299239424451 |
| direction | 3d | M+S | 1336 | 0.5006156760596732 | 0.47724799124896916 | 0.24759677887259207 |
| direction | 3d | V+S | 1336 | 0.49495168183304583 | 0.4216450216450216 | 0.2488685733529071 |
| direction | 3d | M+V+S | 1336 | 0.5075741686681776 | 0.48530688279642253 | 0.24793646470827405 |
| direction | 3d | base_rate | 1336 | 0.5 | 0.3505104521147302 | 0.2485288199420452 |
| direction | 3d | persistence_baseline | 1336 | 0.4854741043943033 | 0.48547207782358315 | None |
| direction | 3d | train_selected_single | 1336 | 0.49848900014658953 | 0.4561869981820332 | 0.2483836042679952 |
| direction | 3d | full_vs_train_best_single | 1336 | 0.5075741686681776 | 0.48530688279642253 | 0.24793646470827405 |
| persistence | 3d | M | 1336 | 0.5165115897795236 | 0.5111005431803962 | 0.25055830353766506 |
| persistence | 3d | V | 1336 | 0.5290390173897225 | 0.5255593984835862 | 0.2496400832835658 |
| persistence | 3d | S | 1336 | 0.5077628278118774 | 0.4894555706074031 | 0.25118662544953246 |
| persistence | 3d | M+V | 1336 | 0.510251244769945 | 0.5068484543855241 | 0.2503421497259224 |
| persistence | 3d | M+S | 1336 | 0.5140995321865953 | 0.5030074281181365 | 0.25101896298776527 |
| persistence | 3d | V+S | 1336 | 0.5071811491186108 | 0.5039028932341624 | 0.2508415558812447 |
| persistence | 3d | M+V+S | 1336 | 0.5199679739839151 | 0.5166173310289468 | 0.25088702745785735 |
| persistence | 3d | base_rate | 1336 | 0.5 | 0.3228585909782058 | 0.2500048448265799 |
| persistence | 3d | persistence_baseline | 1336 | 0.5026366439609848 | 0.5026365482695249 | None |
| persistence | 3d | train_selected_single | 1336 | 0.522474357851427 | 0.5133546239273522 | 0.2496784181889467 |
| persistence | 3d | full_vs_train_best_single | 1336 | 0.5199679739839151 | 0.5166173310289468 | 0.25088702745785735 |
| direction | 7d | M | 1332 | 0.5318618164162207 | 0.5137912942055419 | 0.24727133873264104 |
| direction | 7d | V | 1332 | 0.5026806762156066 | 0.4904166795779096 | 0.2502413472008146 |
| direction | 7d | S | 1332 | 0.5009030123857905 | 0.48630806186067854 | 0.24745537009022014 |
| direction | 7d | M+V | 1332 | 0.5101362005867311 | 0.5084328373652298 | 0.24871367244278128 |
| direction | 7d | M+S | 1332 | 0.5311028776145952 | 0.5304190169218372 | 0.24571959794463535 |
| direction | 7d | V+S | 1332 | 0.503642679360268 | 0.49333447091696353 | 0.248193608214707 |
| direction | 7d | M+V+S | 1332 | 0.5288283300850601 | 0.5286508713017186 | 0.24659149273405956 |
| direction | 7d | base_rate | 1332 | 0.5 | 0.3505607020965382 | 0.24880823177693887 |
| direction | 7d | persistence_baseline | 1332 | 0.48623586774271865 | 0.48623586774271865 | None |
| direction | 7d | train_selected_single | 1332 | 0.5092059616968465 | 0.4982305617283217 | 0.24762794381924624 |
| direction | 7d | full_vs_train_best_single | 1332 | 0.5288283300850601 | 0.5286508713017186 | 0.24659149273405956 |
| persistence | 7d | M | 1332 | 0.4823612714677442 | 0.48181375334902976 | 0.2523232374664088 |
| persistence | 7d | V | 1332 | 0.5221081685668928 | 0.46425481793223466 | 0.24879550550876117 |
| persistence | 7d | S | 1332 | 0.5107428921922355 | 0.45430365276902657 | 0.24996384859566387 |
| persistence | 7d | M+V | 1332 | 0.5214767643238563 | 0.47853913805857695 | 0.25077100338184044 |
| persistence | 7d | M+S | 1332 | 0.5077347019771973 | 0.46851063187600916 | 0.2508207972932272 |
| persistence | 7d | V+S | 1332 | 0.5172192957136672 | 0.4683465364984849 | 0.2499962210909419 |
| persistence | 7d | M+V+S | 1332 | 0.5061201111271467 | 0.469069069069069 | 0.25086137043028384 |
| persistence | 7d | base_rate | 1332 | 0.5 | 0.3299798792756539 | 0.2500025550816581 |
| persistence | 7d | persistence_baseline | 1332 | 0.5104001298888728 | 0.5104001298888728 | None |
| persistence | 7d | train_selected_single | 1332 | 0.5069770168855535 | 0.45043725882000796 | 0.24963657831272745 |
| persistence | 7d | full_vs_train_best_single | 1332 | 0.5061201111271467 | 0.469069069069069 | 0.25086137043028384 |

## Paired block bootstrap and Holm correction

`paired_block_bootstrap.csv` contains the three preregistered comparisons per task/horizon/metric, paired by origin and sampled in 14-origin circular blocks within folds for 1,000 replicates. `p_holm` is the Holm step-down corrected p-value within task × horizon × metric. Brier deltas are oriented positive when candidate is better.

## Interpretation

Feature family selection for the full-versus-single comparator is made using training-fold balanced accuracy only and stored in `fold_configurations.csv`; test results do not affect selection. The M/V/S model rows are ablations. The persistence baseline is trailing return sign for direction and training-median trailing path efficiency for persistence.

Conditions are origin-time descriptive strata, not ground truth or outputs of Athena's regime detector. Groups under 100 are inconclusive; empty groups are represented in metrics. Walk-forward periods were examined in previous research and are not independent validation. No result implies trading profitability.

## Reproduction

`python -m tools.run_btc_multisignal_research --source "G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv"`

Read the frozen methodology before interpreting any score.

## Readiness

**Not ready.** No combined model demonstrates Holm-adjusted incremental improvement on two horizons. The largest apparent gain is M+V over M for 7d persistence (balanced-accuracy delta 0.039; raw 95% block CI 0.004 to 0.073), but its Holm-adjusted p is 0.078 and corrected interval includes zero. Full M+V+S is below the training-selected single family for persistence at all three horizons and its direction gains are small with intervals containing zero. This development-only evidence does not establish useful complementarity or independent validation.
