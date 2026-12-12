# Temporal intelligence (Phase 17)

## Features tried (sequence of the wallet's own attempts, point in time)

| Feature | Meaning |
|---|---|
| `attempts_10m`, `attempts_1h` | prior observed attempts in the window |
| `interval_z` | log gap since the last attempt, against the wallet's usual gaps |
| `last_amount_ratio` | log amount minus the previous attempt's log amount |
| `value_24h_share` | (this amount + the last 24 h's amounts) ÷ balance |
| `rate_change` | attempts in 24 h ÷ the 30-day daily average |

## Results

| Comparison | Outcome |
|---|---|
| E (with temporal) vs D (without), held out | PR-AUC 0.999 vs 0.999; recall 1.000 vs 1.000; disruption 1.75% vs 1.69% |
| E minus temporal (development ablation) | PR-AUC 0.9975, identical to E; recall at a 0.25% budget 0.973 vs 0.964 |
| Hard-subset disruption | E 0.754 vs D 0.708: no friction benefit |

**Temporal features add no measurable value beyond behavioral and relationship features in this data.** Velocity and fan-out are already in production (`txns_last_*`, W5) and in `new_recipients_24h`.

## Methods considered and not built

**Sequence anomaly scoring (Isolation Forest).** This was tested as candidate F. It brought no gain (PR-AUC 0.999 vs 0.999) at 12 ms per row against 0.6 ms, and it was rejected.

**Neural sequence models (GRU, transformer).** These were not built. The development data has 557 fraud rows across 4 seeds. The simple models already saturate (PR-AUC above 0.99), and every remaining error is a case the visible data cannot separate (see `FAILURE-MODE-ANALYSIS.md`). A neural model could only fit the generator further. The task asked to start simple and add complexity only if it helps on valid held-out data, and there is no headroom to show such help.

## The temporal effect that does matter: history maturity

The study's evaluation window covers days 35–49, when every customer has at least five weeks of observed history. Applied to every week of the held-out seeds (`coldstart.json`), the frozen candidates flag:

| Week | Production | C | D1 | D | E | E-LR |
|---|---|---|---|---|---|---|
| 0 | 1.9% | 75.0% | 55.5% | 96.2% | 95.5% | 89.8% |
| 1 | 0.2% | 56.4% | 26.3% | 61.6% | 58.3% | 51.6% |
| 2 | 0.1% | 48.9% | 13.0% | 30.9% | 28.0% | 20.3% |
| 3 | 0.1% | 12.1% | 4.6% | 7.0% | 6.8% | 4.9% |
| 4 | 0.1% | 1.0% | 0.7% | 1.5% | 1.6% | 1.0% |
| 5–6 (study window) | 1.7–1.8% | 1.4–1.6% | 1.5–1.9% | 1.3–2.0% | 1.4–2.1% | 1.9–2.3% |

This is a temporal distribution shift that the one-shot protocol did not cover. It was found afterwards with the frozen models, not by tuning.

**Implications:**

- **Train across history lengths:** any future candidate must include short-history customers in training.
- **Gate by history:** any shadow comparison must report results by history maturity.
- **Same risk at deployment:** a wallet that deploys behavioral models without backfilling history would see the week-0 rate.
