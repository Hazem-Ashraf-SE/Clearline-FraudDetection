# AI model Phase 6: closing the Phase 5 gaps

**Recommendation, 19 November 2026: Shadow Mode. Keep the serving model `3c63142a5991` making every real decision.** The Phase 6 candidate is `ab42fcb1bd97`: the Phase 5 model plus decision guard v2 and a sequence-aware specialist. It now runs **inside the app in shadow mode**: off by default, logging decisions only, with results identical to the serving path (tested).

On fresh data it:

- **blocks 75/75 of both original unauthorized stress scenarios** and 293 of 300 fresh unauthorized variants (the other 7 go to review);
- **blocks 0 legitimate stress payments**;
- has the **fewest false blocks of any bundle on the fresh synthetic cohort** (18, against 30 for the serving model);
- has **2 false blocks on 190,308 fresh legitimate TabFormer payments**, against 381 for the serving model.

It is **not yet a staging candidate**. Handbook detection stays below Phase 4's, its synthetic block recall is slightly below the serving model's (interval includes no change), and two unseen simulated scenarios expose new weaknesses (§5). **All results are synthetic or simulated, not real-world fraud reduction.**

Evidence: [development](../models/research/phase6-20261119/development.json) · [frozen lock](../models/research/phase6-20261119/frozen.json) · [final evaluation](../models/research/phase6-20261119/evaluation.json) · [superseded dev v1](../models/research/phase6-20261119-dev-v1-superseded/) · [candidate manifest](../models/research/phase6-20261119/candidate/artifact_hashes.json)

## 1. Problems carried over and what was found

| Open problem (Phase 5) | Root cause (development data only) | Phase 6 fix |
| --- | --- | --- |
| **Defect: the scalar guard rejected numpy float32 probabilities as "missing"** | `isinstance(np.float32, float)` is false. Called live, every decision would have gone to REVIEW. Phase 5 offline results were unaffected because they used the vectorized path. | Numeric check accepts any real or numpy number; regression test added. |
| **Defect: fan-out counted attempts, not payees** | Repeated transfers to one new payee looked like fan-out. | Counts distinct other new payees; test added. |
| Combined-signal stress 72/75 | Three cases scored .659, just under the .66 threshold. | S5: new-payee transfer from a new device with at least two of {new country, unverified session, failed authentication} → BLOCK. |
| Legitimate "small purchases, then pay a new person" blocked | S1 counted purchases at the wallet's *own* merchants as probes. | S1 counts only probes to unknown targets. |
| Legitimate split bills blocked | Score-only blocks of ordinary new-payee transfers in a familiar, verified session. | R2: such blocks become REVIEW, unless probes or spending spikes are present. |
| Known-payee escalation allowed | No rule. | S6: same-payee *transfer* escalation of at least 1.5× and at least 2× the usual amount → REVIEW. |
| Handbook strength lost (5 vs 42) | Its frauds score .26 median. A lower threshold would add over 1,200 TabFormer false blocks. | Sustained-spike features and a **specialist detector**, an XGBoost on the 23 contract features plus 18 sequence features. A specialist block needs corroboration (main risk ≥ .45, or a spike in the last 72 h); without it, the specialist only REVIEWs. S7: a spike that the specialist scores at least .3 → REVIEW. |
| Shadow mode missing (T-007) | — | `app/shadow.py`, enabled by `FRAUD_SHADOW_GUARD_DIR`. |

**Development iterations.** Both happened before any Phase 6 final data existed, and both records are kept.

- **v1:** the specialist restored Handbook (58 blocks against Phase 4's 56), but every variant failed the false-block gate. Rule attribution found the causes:
  - an uncorroborated specialist: 14 synthetic false blocks;
  - S5 on any single signal: 6;
  - S7 spikes on TabFormer: **4,174 legitimate reviews for 27 frauds**;
  - S6 firing on card purchases.
- **v2:** applied the four tightenings in the table above. The security, false-block and synthetic gates then passed; the Handbook gate failed (25 vs 56 on development data). I stopped iterating at that point, because more tuning on the same validation data would overfit it.

## 2. Data and protocol

- **Development:** the Phase 3 synthetic development cohort, Handbook development customers, TabFormer development customers (hash groups 1–2), and a new 3,400-wallet simulation (seed 61027). The Phase 5 final-only scenario types have now been observed, so they moved into development.
- **Main model:** reused from Phase 5 (development-trained); no retraining.
- **Specialist:** fitted on development data with domain weights synthetic 1, Handbook .5, TabFormer .25, simulation .25.
- **Selection:** the Phase 5 predeclared gates (G0 contract compatibility, G1 security, G2 false blocks, G3 Handbook, G4 synthetic recall), now with **Phase 5 added as a reference bundle**, which tightens G1 and G2. Main threshold searched on .50–.80; specialist threshold on {off, .5–.95}.
- **Final, generated after freezing, and scored once:**
  - a new synthetic cohort (seed 990127): 39,204 rows, 747 fraud;
  - an amount ×1.6 shift of that cohort;
  - **187 TabFormer customers never used before** (hash group 3, 2019): 190,568 rows, 260 fraud;
  - a new simulation (seed 93301) with **four Phase 6 final-only types**: 9,875 episode rows, 5,358 fraud;
  - 600 fresh stress variants (seed 20280110), including new combined-signal and new-phone-to-known-payee variants.
- **Previously observed sets, labelled as such:** the original 600 stress fixtures and the Handbook Phase 4 test customers.

## 3. Security results (final)

| Unauthorized cases | Serving | Phase 3 | Phase 4 | Phase 5 | **Phase 6** |
| --- | --- | --- | --- | --- | --- |
| Original repeated ordinary amount (75) | 75 | 75 | 0 | 75 | **75** |
| Original combined moderate signals (75) | 75 | 75 | 75 | 72 (+3 reviewed) | **75** |
| Fresh unauthorized repeat variants (150) | 139 | 134 | 47 | 147 | 143 (+7 reviewed) |
| **Fresh combined-signal takeover variants (150)** | 32 | 17 | 0 | 4 (+37) | **150** |
| Fresh sim: fan-out (347) | 11 | 71 | 8 | 168 | **205** |
| Fresh sim: slow drip (361) | 2 | 9 | 1 | 163 | **173** |
| Fresh sim: escalation (409) | 107 | 123 | 108 | 139 | **192** |
| Fresh sim: known-payee abuse (393) | 114 | 116 | 117 | 90 | **159** |
| Fresh sim: micro-probe (532) | 309 | 364 | 146 | 435 | **472** |
| Fresh sim: probe then transfer (551) | 267 | **381** | 141 | 248 | 311 (+108) |
| Fresh sim: single large new-payee transfer, unseen (100) | 0 | 2 | 1 | 5 | **16 (+16)** |
| **Fresh sim: card testing at a known merchant, unseen (711)** | **521** | 609 | 461 | 33 (+510) | 11 (+583) |
| Original familiar-session and gradual shift (150) | 0 | 0 | 0 | 0 | 0 |

Blocks, with reviews in brackets where they matter. The card-testing-at-a-known-merchant case is a **remaining weakness**. It looks exactly like a legitimate repeat (familiar device, known merchant, small amounts), so relief R1 routes it to review: 594 of 711 are intercepted, but only 11 are blocked. Familiar-session fraud and gradual spend shifts remain undetectable in the available features.

## 4. Legitimate-payment results (final)

| Legitimate cases | Serving | Phase 3 | Phase 4 | Phase 5 | **Phase 6** |
| --- | --- | --- | --- | --- | --- |
| Original repeated small (75) | 49 | 75 | 75 | 0 (75 reviewed) | **0 (75 reviewed)** |
| Fresh legitimate repeat variants (150) | 40 | 65 | 9 | 0 (104) | **0 (104)** |
| Fresh new phone, known payee (150) | 0 | 0 | 0 | 0 | **0** |
| Fresh sim: small repeats (1,240) | 141 | 332 | 67 | 6 | **2** |
| Fresh sim: small purchases then new payee (300) | 59 | 97 | **10** | 91 | **11** (+145) |
| Fresh sim: split bill (300) | 0 | 17 | 0 | 70 | **6** (+103) |
| Fresh sim: payday transfers incl. new landlord, unseen (374) | 103 | 112 | 80 | 115 | **78** (+85) |
| **Fresh sim: donation burst to new charities, unseen (441)** | **42** | 195 | 0 (+24) | 254 | 328 (+19) |
| Fresh sim: ordinary history (129,688) | 3,232 | 12,424 | 2,546 | 20 | **5** |

False blocks are counted per scenario. **Donations to several new payees within minutes** match the fan-out signature that S2 blocks. This is the clearest remaining false-positive weakness. It probably needs a payee-category signal or customer confirmation, neither of which the wallet has.

## 5. Overall final metrics

Block metrics count only BLOCK as positive. Intercept counts BLOCK or REVIEW. False blocks are counted per 10,000 legitimate payments. Review rate is all reviews over all payments.

| Set (rows; fraud) | Model | TP / FP / FN / TN | Reviewed (fraud / legit) | Block precision | Block recall | Intercept | False blocks /10k | F1 | AP | ROC-AUC | Review rate |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetic fresh (39,204; 747) | Serving | 626 / 30 / 121 / 38,427 | 0 / 38 | 95.4% | 83.8% | 83.8% | 7.8 | .892 | .942 | .995 | .10% |
| | Phase 3 | 697 / 39 / 50 / 38,418 | 12 / 49 | 94.7% | **93.3%** | 94.9% | 10.1 | **.940** | **.976** | .999 | .16% |
| | Phase 4 | 630 / 25 / 117 / 38,432 | 84 / 132 | 96.2% | 84.3% | **95.6%** | 6.5 | .899 | .972 | .999 | .55% |
| | Phase 5 | 636 / 30 / 111 / 38,427 | 52 / 107 | 95.5% | 85.1% | 92.1% | 7.8 | .900 | .961 | .998 | .41% |
| | **Phase 6** | 607 / **18** / 140 / 38,439 | 95 / 133 | **97.1%** | 81.3% | 94.0% | **4.7** | .885 | .968 | .998 | .58% |
| TabFormer fresh customers (190,568; 260) | Serving | 5 / 381 / 255 / 189,927 | 0 / 10 | 1.3% | 1.9% | 1.9% | 20.0 | .015 | .0026 | .532 | .01% |
| | Phase 5 | 1 / 143 / 259 / 190,165 | 5 / 578 | 0.7% | 0.4% | 2.3% | 7.5 | .005 | .0028 | .551 | .31% |
| | **Phase 6** | 0 / **2** / 260 / 190,306 | 6 / 725 | — | 0% | 2.3% | **0.1** | .000 | .0029 | .559 | .38% |
| Simulation fresh episodes (9,875; 5,358) | Serving | 2,986 / 465 / 2,372 / 4,052 | 9 / 23 | 86.5% | 55.7% | 55.9% | 1,029 | .678 | .813 | .736 | .3% |
| | Phase 3 | 3,472 / 993 / 1,886 / 3,524 | 59 / 24 | 77.8% | **64.8%** | 65.9% | 2,198 | .707 | .813 | .736 | .8% |
| | **Phase 6** | 3,337 / 436 / 2,021 / 4,081 | 952 / 751 | 88.4% | 62.3% | **80.1%** | 965 | **.731** | .837 | **.832** | 17.3% |
| Amount ×1.6 shift (39,204; 747) | Serving | 594 / 42 / 153 / 38,415 | 5 / 38 | 93.4% | 79.5% | 80.2% | 10.9 | .859 | .910 | .992 | .11% |
| | Phase 5 | 607 / 54 / 140 / 38,403 | 46 / 137 | 91.8% | 81.3% | 87.4% | 14.0 | .862 | .923 | .997 | .47% |
| | **Phase 6** | 600 / **36** / 147 / 38,421 | 75 / 166 | 94.3% | 80.3% | 90.4% | 9.4 | .868 | .946 | .998 | .61% |
| Handbook (previously observed; 95,646; 206) | Phase 4 | **42** / 0 / 164 / 95,440 | 59 / 10 | 100% | **20.4%** | **49.0%** | 0 | **.339** | **.647** | .917 | .07% |
| | **Phase 6** | 11 / 0 / 195 / 95,440 | 43 / 13 | 100% | 5.3% | 26.2% | 0 | .101 | .455 | .910 | .06% |

Phase 6's hybrid-score AP is the main model's (shared with Phase 5); the specialist alone reaches AP .970 on synthetic and .829 on Handbook. Phase 6 has the lowest proxy cost on fresh simulation ($100,927 against $146,194–$175,896 for the others). On synthetic data its proxy cost is higher than Phase 3–5, because more fraud is reviewed instead of blocked and the proxy counts reviews as missed. TabFormer fraud remains undetectable within the wallet contract for every model (AP about .003, near its 0.14% prevalence).

Paired customer-cluster bootstrap, 200 draws, 95% intervals for Phase 6 minus serving:

| Set | AP | Block recall | False blocks /10k |
| --- | --- | --- | --- |
| Synthetic fresh | **+.013 to +.040** | −5.9 to +0.3 pp | **−6.2 to −0.3** |
| TabFormer fresh | −.0004 to +.0038 | −3.5 to −0.5 pp | **−23.4 to −16.5** |
| Simulation fresh | **+.005 to +.040** | **+3.7 to +9.0 pp** | −247 to +127 |
| Amount shift | **+.019 to +.054** | −2.0 to +3.8 pp | −5.4 to +3.1 |

Against Phase 3 on synthetic data, block recall is significantly lower (−16.4 to −9.0 pp) and there are fewer false blocks (−8.5 to −1.8 per 10k). Against Phase 5 there are significantly fewer false blocks on synthetic, TabFormer and simulation data, but lower synthetic block recall (−6.7 to −1.1 pp).

## 6. Calibration, latency, integration

- **Calibration.** On fresh synthetic data the main probability has Brier .00243 / ECE .00161 and the specialist .00281 / .00262. On TabFormer the specialist is better calibrated (Brier .00138 / ECE .00070) than the main model (.00280 / .00580). Calibration on burst-heavy simulation stays poor (Brier about .18–.26 for every model), so probabilities must not be read as burst fraud rates.
- **Latency.** On the Windows development host, sequence state, both models, rules and guard take 6.6 ms at the median and 8.6 ms at p95 per event (300 events).
- **Shadow mode (new).** `app/shadow.py` loads only from manifest-verified bytes and checks the specialist's SHA-256. It is skipped while the serving model is unavailable, keeps per-wallet sequence state in memory (reset on restart), and logs only `audit_record()` fields (action, rule IDs, scores, threshold, version). Shadow failures are logged and ignored. With it enabled, **responses are byte-identical** to the serving path except for the random alert ID (tested). Every scored payment gets one shadow record.

## 7. Tests

| Configuration | Result |
| --- | --- |
| Serving `3c63142a5991`, `models/candidate`, `models/ci-candidate`, Phase 3, Phase 4, Phase 5, Phase 6 bundles | **109 passed each, 763 in total, 0 failed** |
| Serving + shadow guard (Phase 6 bundle) | 109 passed |
| Phase 6 bundle + shadow guard | 109 passed |

The 17 new tests:

- `tests/test_phase6.py` (15):
  - float32 inputs accepted and NaN routed to review;
  - known-merchant purchases are not probes;
  - S5 two-signal truth table (6 cases);
  - R2 relief, and its exclusion when spikes are present;
  - S7 needs the specialist;
  - specialist corroboration;
  - distinct-payee fan-out;
  - same-payee escalation;
  - scalar–vectorized parity at three threshold pairs;
  - label-blind v2 replay with exact stress rebuild;
  - final-only types absent from development.
- `tests/test_shadow.py` (2):
  - identical decisions and audit-only records;
  - a tampered shadow bundle or a shadow exception never affects serving.

One shadow-on failure found during testing: shadow loaded while the serving bundle had failed its integrity check. It was fixed by skipping shadow when serving is unavailable.

## 8. Changes and artifacts

| File | Change |
| --- | --- |
| `src/phase6/sequence.py`, `decision.py`, `simulation.py`, `study.py` | New Phase 6 pipeline. |
| `app/shadow.py` (new), `app/main.py` | Shadow-mode load and observe (two call sites). Default off; no change to serving decisions. |
| `tests/test_phase6.py`, `tests/test_shadow.py` | 17 new tests. |
| `models/research/phase6-20261119/` | Frozen state, evidence and candidate `ab42fcb1bd97`: main XGBoost `ae1b09ab…d2d9` (the Phase 5 model), Isolation Forest `fb94692c…4686`, policy threshold .80, `phase6_guard.json` `5da31e75…`, specialist `a470222f1ed14151…`. |
| `models/research/phase6-20261119-dev-v1-superseded/` | Development v1 record. |

The serving files and the Phase 3–5 research directories are byte-identical, and all four study source locks verify.

## 9. Reproduction and shadow use

```powershell
$env:OMP_NUM_THREADS = '6'
.\.venv\Scripts\python.exe -m src.phase6.study develop --output models/research/phase6-replication
.\.venv\Scripts\python.exe -m src.phase6.study evaluate --output models/research/phase6-replication
$env:FRAUD_SHADOW_GUARD_DIR = 'models/research/phase6-20261119/candidate'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1
Remove-Item Env:FRAUD_SHADOW_GUARD_DIR
```

This needs the Phase 4 and Phase 5 external data (see those reports). Development takes about 8 minutes on a cold cache and evaluation about 3 minutes. Shadow records are emitted on the `fraud.shadow` logger.

## 10. Remaining limitations

- No real wallet traffic or authentication telemetry. TabFormer, Handbook and the simulation are synthetic, and Kaggle real data is still unavailable (T-005).
- Handbook detection: 11 blocked plus 43 reviewed, against Phase 4's 42 plus 59.
- Synthetic block recall is 81.3%, against 83.8% for serving. Not significant, but not an improvement; it is offset by more reviews (intercept 94.0%).
- Unseen weaknesses: donation bursts to new payees (328/441 falsely blocked) and card testing at a known merchant (mostly reviewed, not blocked).
- Review load rises (0.58% of synthetic payments, 17% of simulated episodes).
- Shadow sequence state does not survive restarts.
- Rule constants are reasoned and tuned on development data, not validated on real traffic.

## 11. Recommendation

**Shadow Mode.** Run `FRAUD_SHADOW_GUARD_DIR=models/research/phase6-20261119/candidate` beside the unchanged serving model, and compare shadow actions with mature outcome labels for at least one business cycle. Promote to staging only after these are re-verified on fresh real or labelled data:

- Handbook-style trusted-session fraud recovered;
- donation-burst collateral reduced;
- known-merchant card testing blocked;
- synthetic block recall at least the serving model's.

The serving model `3c63142a5991` remains the only model that authorizes payments.
