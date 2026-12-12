# Phase13 dataset research

Date: 2026-11-21. Local noncommercial university research; all Phase13 models are **OFFLINE_EXTERNAL_BENCHMARK_ONLY**. No serving decision, model, W1 setting or financial behavior changed.

## Publisher and access ledger

| Dataset | Provenance | Access/use | Target |
| --- | --- | --- | --- |
| [ulb](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud) | REAL_DERIVED | ACQUIRED_VALIDATED_LOCAL_ONLY | observed credit-card fraud, anonymized/PCA transformed |
| [elliptic](https://www.kaggle.com/datasets/ellipticco/elliptic-data-set) | REAL_DERIVED | ACQUIRED_VALIDATED_LOCAL_ONLY | Bitcoin transaction associated with illicit/licit entity; AML-like target, not wallet fraud |
| [baf](https://www.kaggle.com/datasets/sgpjesus/bank-account-fraud-dataset-neurips-2022) | SYNTHETIC | ACQUIRED_VALIDATED_LOCAL_ONLY | bank-account-opening application fraud |
| [paysim](https://www.kaggle.com/datasets/ealaxi/paysim1) | SIMULATED | ACQUIRED_VALIDATED_LOCAL_ONLY | simulated account-takeover transfer/cash-out |
| [aml_small](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml) | SIMULATED | ACQUIRED_VALIDATED_LOCAL_ONLY | money-laundering transaction, not unauthorized payment |
| [ieee_cis](https://www.kaggle.com/competitions/ieee-fraud-detection/data) | REAL_DERIVED | BLOCKED_AUTHORIZATION | card-not-present fraud |
| [amazon_fdb](https://github.com/amazon-science/fraud-dataset-benchmark) | UNVERIFIED | REFERENCE_COLLECTION_NOT_NEW_DATA | collection of nine heterogeneous fraud/abuse/default tasks, not one target |
| [handbook](https://github.com/Fraud-Detection-Handbook/simulated-data-raw) | SIMULATED | NEW_USE_LICENSE_UNRESOLVED | simulator card-fraud scenarios |
| [zenodo](https://zenodo.org/records/20030065) | UNVERIFIED | QUARANTINED_PROVENANCE | depositor claims live-cloud-bank fraud tests; collection/label lineage not independently established |
| [openml](https://www.openml.org/api/v1/json/data/1597) | REAL_DERIVED | DUPLICATE_SOURCE | same ULB fraud labels |
| [uci_default](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients) | REAL_OBSERVED | REJECTED_TARGET | next-month credit default, not fraud |
| [uci_retail](https://archive.ics.uci.edu/dataset/352/online+retail) | REAL_OBSERVED | REJECTED_NO_FRAUD_LABEL | sales/invoice records, no confirmed fraud target |

## ulb

Publisher: Worldline / Universite Libre de Bruxelles Machine Learning Group. [Canonical record](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud).

- **Labels:** Class 0/1; retrospective confirmed flag, maturity unavailable.
- **Transaction:** European credit cards, September 2013.
- **Features:** Time, Amount, 28 anonymous PCA values; original PCA fit scope unverified.
- **Time:** elapsed seconds across two days; no absolute clock anchor.
- **Identifiers:** no persistent customer, device or recipient IDs.
- **License:** ODbL-1.0 / DbCL-1.0; OpenML says Public, which does not supersede original publisher terms.
- **Use:** B external algorithm benchmark only; retrospective because whole ULB dataset was previously inspected.
- **Limitation:** 492 raw positives; no entity-disjoint test, no wallet auth/balances or causal PCA audit.

Verified raw rows 284,807; label counts `{"0": 284315, "1": 492}`; raw SHA-256 `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`. Sample probability 1.0, 283,726 retained rows. Raw full-label totals are acquisition QA, not a basis for selecting models. Full schemas, missing counts, extrema, UTC acquisition times, byte counts and individual file hashes are in the immutable validated manifests under `data/external/phase13-20261121/raw/ulb/`.

## elliptic

Publisher: Elliptic. [Canonical record](https://www.kaggle.com/datasets/ellipticco/elliptic-data-set).

- **Labels:** class 1 illicit, 2 licit, unknown excluded (never negatives).
- **Transaction:** Bitcoin transaction graph.
- **Features:** 93 local +72 aggregated anonymized attributes; benchmark local93 only.
- **Time:** 49 coarse steps; raw local features include decision-time-inaccessible transaction properties.
- **Identifiers:** transaction node IDs and directed spending edges, not reusable wallet customer IDs.
- **License:** CC-BY-NC-ND-4.0; private noncommercial analysis only; no derivative/data/weight distribution authorized here.
- **Use:** B external illicit-transaction benchmark; graph research feasible offline, no validated causal serving graph.
- **Limitation:** selective labels; all edges same timestep; anonymous local-feature observation times unknown; no monetary field mapping.

Verified raw rows 203,769; label counts `{"-1": 157205, "0": 42019, "1": 4545}`; raw SHA-256 `fd7f83573443c9e302e371d3f110e3b6224160f5d1ed8a287757936127800ff0`. Sample probability 1.0, 46,564 retained rows. Raw full-label totals are acquisition QA, not a basis for selecting models. Full schemas, missing counts, extrema, UTC acquisition times, byte counts and individual file hashes are in the immutable validated manifests under `data/external/phase13-20261121/raw/elliptic/`.

## baf

Publisher: Feedzai research / Sergio Jesus et al.. [Canonical record](https://www.kaggle.com/datasets/sgpjesus/bank-account-fraud-dataset-neurips-2022).

- **Labels:** fraud_bool binary; synthetic labels.
- **Transaction:** account application, not payment authorization.
- **Features:** 32 columns including target/month; demographic, credit, session and velocity variables.
- **Time:** months0..7; no within-month ordering.
- **Identifiers:** no persistent customer/recipient identifiers.
- **License:** Kaggle metadata CC-BY-NC-SA-4.0; publisher datasheet Q44 CC-BY-NC-ND-4.0 conflict: stricter local noncommercial/no distribution scope.
- **Use:** B synthetic algorithm and temporal-shift benchmark; Base fitted, five variants audited separately.
- **Limitation:** 6 x1M synthetic applications, DP/generative provenance does not make rows real observed; no wallet feature equivalence.

Verified raw rows 1,000,000; label counts `{"0": 988971, "1": 11029}`; raw SHA-256 `7bf10a37ce07e72e14c1b09e5efee3d27261baff4facc7da767b0474dcf9b809`. Sample probability 0.2, 200,001 retained rows. Raw full-label totals are acquisition QA, not a basis for selecting models. Full schemas, missing counts, extrema, UTC acquisition times, byte counts and individual file hashes are in the immutable validated manifests under `data/external/phase13-20261121/raw/baf/`.

## paysim

Publisher: Edgar Lopez-Rojas / PaySim. [Canonical record](https://www.kaggle.com/datasets/ealaxi/paysim1).

- **Labels:** isFraud binary; isFlaggedFraud is a simulator/business flag, excluded.
- **Transaction:** mobile-money CASH_IN, CASH_OUT, DEBIT, PAYMENT, TRANSFER.
- **Features:** 11 raw fields; benchmark uses type and amount only.
- **Time:** steps1..743, hourly granularity, approximately30 days.
- **Identifiers:** simulator sender/recipient IDs, merchant prefix M; not real identities.
- **License:** CC-BY-SA-4.0; retain attribution, no data redistribution in this work.
- **Use:** B weak-schema simulator baseline; no direct wallet retraining.
- **Limitation:** publisher explicitly excludes all four balance fields for detection because fraud cancellation contaminates them; no device/auth/recipient creation time.

Verified raw rows 6,362,620; label counts `{"0": 6354407, "1": 8213}`; raw SHA-256 `16910f90577b0d981bf8ff289714510bb89bc71bff7d3f220f024e287e4eea6b`. Sample probability 0.035, 222,693 retained rows. Raw full-label totals are acquisition QA, not a basis for selecting models. Full schemas, missing counts, extrema, UTC acquisition times, byte counts and individual file hashes are in the immutable validated manifests under `data/external/phase13-20261121/raw/paysim/`.

## aml_small

Publisher: IBM / Erik Altman et al. AMLworld. [Canonical record](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml).

- **Labels:** Is Laundering binary, known virtual-world actor outcomes.
- **Transaction:** virtual multi-bank transfers and other payments.
- **Features:** 11 CSV fields, duplicate Account headings parsed as Account/Account.1; benchmark amount/currency/format only.
- **Time:** September2022, full sampled range preserved in manifest.
- **Identifiers:** bank+account composite IDs and directed sender/receiver relations.
- **License:** data CDLA-Sharing-1.0, GitHub code Apache-2.0; do not conflate them.
- **Use:** B selected HI-Small_Trans.csv only, native laundering target; redundant larger scales not acquired.
- **Limitation:** post-transaction values, multiple currencies without authentic FX, no wallet session or intent; cannot infer USD loss.

Verified raw rows 5,078,345; label counts `{"0": 5073168, "1": 5177}`; raw SHA-256 `b19d39f515523373f991b689c07e11e7b0b95c17a2c27a87d91584ae16c5b040`. Sample probability 0.045, 228,526 retained rows. Raw full-label totals are acquisition QA, not a basis for selecting models. Full schemas, missing counts, extrema, UTC acquisition times, byte counts and individual file hashes are in the immutable validated manifests under `data/external/phase13-20261121/raw/aml_small/`.

## ieee_cis

Publisher: Vesta / IEEE-CIS. [Canonical record](https://www.kaggle.com/competitions/ieee-fraud-detection/data).

- **Labels:** 590,540 labeled training transactions, approximately3.5%; competition test labels unavailable.
- **Transaction:** Vesta online payments.
- **Features:** anonymous card/product/address/device and V/C/D/M families; identity join coverage partial.
- **Time:** TransactionDT relative time; historical window commonly about6months, not independently verified locally.
- **Identifiers:** transaction IDs; inferred card fingerprints are not certified customer IDs.
- **License:** competition rules and account acceptance; not a public redistributable dataset grant.
- **Use:** B potentially useful after authorization; no acquisition/training now.
- **Limitation:** no configured authorized competition access/rule acceptance; no mirror substitution.

## amazon_fdb

Publisher: Amazon Science. [Canonical record](https://github.com/amazon-science/fraud-dataset-benchmark).

- **Labels:** source-specific; no new independent labels.
- **Transaction:** cards, bots, malicious URLs, jobs, loan default etc..
- **Features:** loader can invent missing EVENT_TIMESTAMP/LABEL_TIMESTAMP/ENTITY_ID by default; do not use these as observed.
- **Time:** source-specific or fabricated by loader defaults.
- **Identifiers:** source-specific or generated, never certify independence from generated ID.
- **License:** code license does not authorize underlying datasets; check each source separately.
- **Use:** methodology/code reviewed; native sources used directly, loader not installed.
- **Limitation:** duplicates ULB/IEEE and unrelated tasks; old heavy dependencies and generated metadata unsuitable for this causal benchmark.

## handbook

Publisher: Fraud Detection Handbook authors (Le Borgne et al.). [Canonical record](https://github.com/Fraud-Detection-Handbook/simulated-data-raw).

- **Labels:** simulated binary flags, roughly1.75M rows already cached locally.
- **Transaction:** synthetic card/customer/terminal transactions.
- **Features:** timestamps, customer/terminal IDs, amount and scenario labels.
- **Time:** April1 to September30 2018 in existing cached files.
- **Identifiers:** synthetic customer/terminal IDs.
- **License:** raw-data repository has no explicit data license found; book prose/code licenses are not an automatic raw-data grant.
- **Use:** historical Phase4 evidence only; no fresh Phase13 fitting or download until data license clarified.
- **Limitation:** not independent real-world validation; old pickle files only through prior restricted allow-listed loader.

## zenodo

Publisher: Zenodo depositor, record20030065. [Canonical record](https://zenodo.org/records/20030065).

- **Labels:** 57,394 downloaded rows,111 positive; advertised count differs.
- **Transaction:** PCA-style test export plus model scores/actions.
- **Features:** 40 fields including v1..v28, amount/time and fraud_probability/risk/confidence/recommendation; outputs forbidden as predictors.
- **Time:** export/timestamp fields do not certify original financial event/label time.
- **Identifiers:** test transaction IDs/IPs do not establish persistent actual customers.
- **License:** record metadata CC-BY-4.0; citation/license does not certify real provenance.
- **Use:** downloaded for provenance/schema audit, excluded from all development/final model evidence.
- **Limitation:** no exact or near-exact28PCA overlap established with ULB in recorded checks; do NOT assert plagiarism/replay from similar schema alone.

## openml

Publisher: OpenML dataset1597, original ULB authors. [Canonical record](https://www.openml.org/api/v1/json/data/1597).

- **Labels:** 284807/492, not new independent positives.
- **Transaction:** ULB cards.
- **Features:** same Time/V1..V28/Amount.
- **Time:** same two days.
- **Identifiers:** none.
- **License:** OpenML metadata Public, original ODbL/DbCL remains recorded.
- **Use:** existing ARFF hash checked in prior study; canonical publisher CSV downloaded now, not pooled as new data.
- **Limitation:** mirror/access route is not an independent dataset or license permission.

## uci_default

Publisher: I-Cheng Yeh / UCI. [Canonical record](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients).

- **Labels:** 30000 clients,23 predictors; binary default.
- **Transaction:** Taiwan credit accounts/payment history2005.
- **Features:** demographics, bill amounts, repayment history.
- **Time:** monthly April–September2005 history.
- **Identifiers:** client row ID, no wallet recipient graph.
- **License:** UCI CC-BY-4.0 record.
- **Use:** excluded as incompatible target; not downloaded.
- **Limitation:** default is not proof of unauthorized fraud, cannot merge labels.

## uci_retail

Publisher: Daqing Chen / UCI. [Canonical record](https://archive.ics.uci.edu/dataset/352/online+retail).

- **Labels:** 541909 records, no fraud labels.
- **Transaction:** UK online retail2010–2011.
- **Features:** invoice/date/customer/product/price/quantity/country.
- **Time:** 2010-12-01 to2011-12-09.
- **Identifiers:** customer/invoice/product IDs.
- **License:** UCI CC-BY-4.0 record.
- **Use:** excluded from fraud-supervised fitting; not downloaded.
- **Limitation:** cancellation is not a fraud label; no labels invented.

## Acquisition and rights findings

Public canonical Kaggle downloads succeeded without a token; competition access remains gated. No credentials were read or logged. IBM's single-file response was CSV despite the `.zip` filename; the failed ZIP parser and original bytes remain, with a separate validated CSV manifest. The entire42GB IBM suite is redundant for this bounded pilot; only HI-Small was acquired. The five other BAF variants were acquired and audited, never pooled with Base.

Zenodo's downloaded CSV has57,394 rows/111 positives and PCA-style features plus decisions. Neither exact30-field nor near28-PCA checks established ULB numerical overlap. Similar schema is insufficient to allege replay or fabricated research. Collection lineage, real customer identity and confirmed labels remain unverified, so it is quarantined. IP-like fields are not reproduced in reports.

Rights are recorded conservatively, not asserted as legal clearance. Elliptic and BAF artifacts remain private noncommercial research; no raw/derived data, restricted weights or model outputs are published. [Elliptic dataset documentation](https://pytorch-geometric.readthedocs.io/en/latest/generated/torch_geometric.datasets.EllipticBitcoinDataset.html), [BAF publisher datasheet](https://raw.githubusercontent.com/feedzai/bank-account-fraud/main/documents/datasheet.pdf), [IBM publisher](https://github.com/IBM/AML-Data), and [NC-ND legal text](https://creativecommons.org/licenses/by-nc-nd/4.0/legalcode.en) support the scope recorded in D-027.

## Completed variant audit

All five additional BAF variants have full row/schema/label/missing/extrema/exact-record-duplicate audits and per-file SHA-256 in `raw/baf/variants-validated-manifest.json` and `quality/baf-variants-complete.json`. They remain audit-only and are not folded into Base training or treated as independent real-world cohorts.
