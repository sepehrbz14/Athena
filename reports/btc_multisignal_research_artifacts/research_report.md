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
| direction | 1d | S | 1338 | 0.5137106921050103 | 0.5109481117119086 | 0.24986633239285427 |
| direction | 1d | M+V | 1338 | 0.5063692701710317 | 0.5041833416462219 | 0.25043874571875774 |
| direction | 1d | M+S | 1338 | 0.5060787420579671 | 0.502408269888754 | 0.25005104107532733 |
| direction | 1d | V+S | 1338 | 0.5121708931057679 | 0.5091690103622242 | 0.24995006842071305 |
| direction | 1d | M+V+S | 1338 | 0.510876925586811 | 0.5088169238164038 | 0.250074953900327 |
| direction | 1d | base_rate | 1338 | 0.5 | 0.33663857213683684 | 0.25002678180459365 |
| direction | 1d | persistence_baseline | 1338 | 0.482694581203725 | 0.482694581203725 | None |
| direction | 1d | train_selected_single | 1338 | 0.5115674885632491 | 0.5045862167224149 | 0.2504257989522939 |
| direction | 1d | full_vs_train_best_single | 1338 | 0.510876925586811 | 0.5088169238164038 | 0.250074953900327 |
| persistence | 1d | M | 1338 | 0.49796440956705157 | 0.49747040609874693 | 0.2500047503908949 |
| persistence | 1d | V | 1338 | 0.5161931107218191 | 0.5137786929925505 | 0.2523881737686092 |
| persistence | 1d | S | 1338 | 0.4920162847234636 | 0.4279556538466113 | 0.25078220053424216 |
| persistence | 1d | M+V | 1338 | 0.5133598190983519 | 0.5092670304325814 | 0.2526021977117045 |
| persistence | 1d | M+S | 1338 | 0.4988358478424082 | 0.4876426007179897 | 0.2504211352753308 |
| persistence | 1d | V+S | 1338 | 0.5214195059168425 | 0.5190761233742021 | 0.2525124376434979 |
| persistence | 1d | M+V+S | 1338 | 0.5089087805226842 | 0.5043663303909206 | 0.2524630674463251 |
| persistence | 1d | base_rate | 1338 | 0.5 | 0.3316683316683317 | 0.25000026284031546 |
| persistence | 1d | persistence_baseline | 1338 | 0.48951369275320866 | 0.4895135247460706 | None |
| persistence | 1d | train_selected_single | 1338 | 0.5161931107218191 | 0.5137786929925505 | 0.2523881737686092 |
| persistence | 1d | full_vs_train_best_single | 1338 | 0.5089087805226842 | 0.5043663303909206 | 0.2524630674463251 |
| direction | 3d | M | 1336 | 0.500139823867032 | 0.4445096787244655 | 0.24786035957031421 |
| direction | 3d | V | 1336 | 0.4996650992862217 | 0.3545792486863775 | 0.24892393398977095 |
| direction | 3d | S | 1336 | 0.49731853906611184 | 0.4340858218318695 | 0.24857764137066418 |
| direction | 3d | M+V | 1336 | 0.5001623761036501 | 0.46489941304628035 | 0.2482299239424451 |
| direction | 3d | M+S | 1336 | 0.500735202913749 | 0.4777351218337109 | 0.2476624095120346 |
| direction | 3d | V+S | 1336 | 0.4966972249472842 | 0.4252402229464989 | 0.24893213454103474 |
| direction | 3d | M+V+S | 1336 | 0.5052546711320095 | 0.48262371663713954 | 0.24800693827663703 |
| direction | 3d | base_rate | 1336 | 0.5 | 0.3505104521147302 | 0.2485288199420452 |
| direction | 3d | persistence_baseline | 1336 | 0.4854741043943033 | 0.48547207782358315 | None |
| direction | 3d | train_selected_single | 1336 | 0.500139823867032 | 0.4445096787244655 | 0.24786035957031421 |
| direction | 3d | full_vs_train_best_single | 1336 | 0.5052546711320095 | 0.48262371663713954 | 0.24800693827663703 |
| persistence | 3d | M | 1336 | 0.5165115897795236 | 0.5111005431803962 | 0.25055830353766506 |
| persistence | 3d | V | 1336 | 0.5290390173897225 | 0.5255593984835862 | 0.2496400832835658 |
| persistence | 3d | S | 1336 | 0.5089654878128208 | 0.488710294680444 | 0.25129385893788986 |
| persistence | 3d | M+V | 1336 | 0.510251244769945 | 0.5068484543855241 | 0.2503421497259224 |
| persistence | 3d | M+S | 1336 | 0.5119536094398143 | 0.5005030317861707 | 0.25117973317592956 |
| persistence | 3d | V+S | 1336 | 0.5084534308936516 | 0.5042059314778167 | 0.2509467984539899 |
| persistence | 3d | M+V+S | 1336 | 0.5172459872030688 | 0.5133968732865622 | 0.2510421482473581 |
| persistence | 3d | base_rate | 1336 | 0.5 | 0.3228585909782058 | 0.2500048448265799 |
| persistence | 3d | persistence_baseline | 1336 | 0.5026366439609848 | 0.5026365482695249 | None |
| persistence | 3d | train_selected_single | 1336 | 0.5241138383382405 | 0.5145982493740702 | 0.2498139741156749 |
| persistence | 3d | full_vs_train_best_single | 1336 | 0.5172459872030688 | 0.5133968732865622 | 0.2510421482473581 |
| direction | 7d | M | 1332 | 0.5318618164162207 | 0.5137912942055419 | 0.24727133873264104 |
| direction | 7d | V | 1332 | 0.5026806762156066 | 0.4904166795779096 | 0.2502413472008146 |
| direction | 7d | S | 1332 | 0.4991775326888215 | 0.48570199031737493 | 0.24745257763912512 |
| direction | 7d | M+V | 1332 | 0.5101362005867311 | 0.5084328373652298 | 0.24871367244278128 |
| direction | 7d | M+S | 1332 | 0.5299264657501923 | 0.5290246380623765 | 0.24576666015193893 |
| direction | 7d | V+S | 1332 | 0.5064504125949808 | 0.4972542807172361 | 0.2481749784240541 |
| direction | 7d | M+V+S | 1332 | 0.5274375095009155 | 0.5272815309990857 | 0.24661387496695 |
| direction | 7d | base_rate | 1332 | 0.5 | 0.3505607020965382 | 0.24880823177693887 |
| direction | 7d | persistence_baseline | 1332 | 0.48623586774271865 | 0.48623586774271865 | None |
| direction | 7d | train_selected_single | 1332 | 0.5203166442426154 | 0.5133317669172932 | 0.24804083692189272 |
| direction | 7d | full_vs_train_best_single | 1332 | 0.5274375095009155 | 0.5272815309990857 | 0.24661387496695 |
| persistence | 7d | M | 1332 | 0.4823612714677442 | 0.48181375334902976 | 0.2523232374664088 |
| persistence | 7d | V | 1332 | 0.5221081685668928 | 0.46425481793223466 | 0.24879550550876117 |
| persistence | 7d | S | 1332 | 0.5138142228315774 | 0.45594216222157824 | 0.24982787094525388 |
| persistence | 7d | M+V | 1332 | 0.5214767643238563 | 0.47853913805857695 | 0.25077100338184044 |
| persistence | 7d | M+S | 1332 | 0.5091914417664887 | 0.47098992769855785 | 0.2507162835429303 |
| persistence | 7d | V+S | 1332 | 0.5157851060759128 | 0.4651767084447893 | 0.24986577976082472 |
| persistence | 7d | M+V+S | 1332 | 0.5039011762159041 | 0.46602236283262544 | 0.2507594756705493 |
| persistence | 7d | base_rate | 1332 | 0.5 | 0.3299798792756539 | 0.2500025550816581 |
| persistence | 7d | persistence_baseline | 1332 | 0.5104001298888728 | 0.5104001298888728 | None |
| persistence | 7d | train_selected_single | 1332 | 0.5144862173473805 | 0.4587262896070365 | 0.24952135918976326 |
| persistence | 7d | full_vs_train_best_single | 1332 | 0.5039011762159041 | 0.46602236283262544 | 0.2507594756705493 |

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
