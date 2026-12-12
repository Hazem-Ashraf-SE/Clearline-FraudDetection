# Pretrained model research (Phase 14, 2026-11-21)

**Method.** Each candidate's repository, model card and file listing was read directly, using the pages listed at the end. Only facts stated on those pages are recorded. No score from any publisher is treated as evidence about this wallet.

## Candidates you named

| | A. ApexFi | B. IBM ai-on-z-fraud-detection | C. SENTINEL XGBoost | D. NVIDIA Financial-Fraud-Detection |
| --- | --- | --- | --- | --- |
| **Weights available** | Yes (19.9 MB) | Yes: two ONNX files (LSTM, GRU) | Yes (585 kB) | **No.** It is a training blueprint; weights are produced by your own training run. |
| **Formats** | LightGBM `.txt`; **pickle** (`preprocessing_artifacts.pkl`, `stacking_meta.pkl`); PyTorch `.pt` (pickle-based) | ONNX; the fitted encoder (`fitted_mapper.pkl`) is **not shipped** | XGBoost JSON plus JSON scaler, calibrator and metadata. **No pickle.** | Produced after training: XGBoost JSON plus a PyTorch state dict |
| **License** | Weights MIT; no license found for the GitHub code; source-dataset terms apply | Apache-2.0 | Model MIT; ULB data DbCL v1.0 | Code Apache-2.0; NGC containers under the NVIDIA AI Enterprise EULA |
| **Training data** | IEEE-CIS (590,540 rows) and DGraph-Fin | IBM TabFormer (synthetic card data) | ULB credit-card (284,807 rows, 492 frauds) | IBM TabFormer |
| **Input contract** | IEEE-CIS columns, including V1–V339, card/device aggregates and graph neighbours | 7 consecutive card transactions × 220 one-hot or scaled features (MCC, merchant, zip, chip, errors) | Time, V1–V28 (anonymised PCA components), Amount | User–merchant bipartite graph tensors |
| **Reported evaluation** | Random 70/15/15 split. Stacked ROC-AUC 0.974, but only 0.79 (LightGBM) on a chronological split. The repository itself withdraws its DGraph-Fin figures because a feature leaked the label. | No metrics in the README | Time-ordered 60/20/20 split. Test PR-AUC 0.790 [0.692, 0.870]; 75 test frauds. | None published |
| **Maintenance** | 1 contributor; last update about 3 months ago | Last commit March 2022; old pins (Python 3.6, TensorFlow 2.1) | Published about 2026-11-09; 1 contributor | Active; last commit July 2026 |
| **Runtime needs** | Not stated; GitHub stack uses uv, PostgreSQL and optional LLM keys | ONNX Runtime (not installed) | xgboost (installed) | GPU with at least 32 GB (A6000/A100/H100), CUDA 12.6, Docker, an NGC API key |
| **Security** | Pickle files would execute code when loaded. **Not loaded.** | ONNX is safe, but the encoder must be rebuilt from the notebook | Safe native formats; hashes verified | Containers from NGC |
| **Verdict** | Rejected. Unsafe artifacts, inputs the wallet can't produce, IEEE-CIS access not authorized (T-005). | Rejected. Encoder not shipped, inputs the wallet can't produce, unmaintained, and trained on almost all of TabFormer, so the local copy is not an unseen test. | **Benchmarked offline** (the only safe and verifiable option). It cannot score wallet transfers. | Rejected. No weights, needs far more hardware than available, and requires an NVIDIA account. |

## Other options found

| Option | Finding |
| --- | --- |
| [LightGBM champion (ULB)](https://huggingface.co/votrananhquan/fraud-detection-model), [FraudShield (ULB)](https://huggingface.co/Devanapally/FraudShield-ULB-Card), [IEEE-CIS detector](https://huggingface.co/Dee-ui/ieee-cis-fraud-detector), [CBC reference model](https://huggingface.co/careerbytecode/mlops-ref-finance-fraud), [FraudShield XGBoost](https://huggingface.co/shravanisurankar/fraudshield) | Same ULB or IEEE-CIS input schemas as A and C. Several ship as joblib or pickle, which this project's rules forbid loading. Nothing beyond C was worth acquiring. |
| [Zyvra (ONNX)](https://huggingface.co/AeroxLabs/Zyvra) | ONNX, but it needs separate scaler and encoder artifacts and has its own feature schema. Not wallet-compatible. |
| Transaction foundation models | [NVIDIA "build your own transaction foundation model"](https://build.nvidia.com/nvidia/build-your-own-transaction-foundation-model) is a training recipe under NVIDIA's license. Revolut PRAGMA and Visa TREASURE have no released weights in the sources found. It is also an LLM-style decoder, which your brief excludes. |
| PaySim-trained pretrained models | None found with published, safe weights. |

**Conclusion.** No public pretrained fraud model takes inputs that a wallet transfer can provide: a sender's history, a recipient, a balance and sign-in telemetry. Every candidate is tied to the schema of the dataset it was trained on. Its reported scores apply to that dataset only.

## Sources

[ApexFi code](https://github.com/KarthickRamAlagar/apexfi-fraud-graph) · [ApexFi model](https://huggingface.co/karthifde/apexfi-fraud-detection) · [IBM](https://github.com/IBM/ai-on-z-fraud-detection) · [SENTINEL](https://huggingface.co/HarryDataScience/sentinel-fraud-xgboost) · [NVIDIA blueprint](https://github.com/NVIDIA-AI-Blueprints/Financial-Fraud-Detection) · [NVIDIA NIM training overview](https://docs.nvidia.com/nim/financial-fraud-training/2.0.0/overview.md) · [NVIDIA transaction foundation model](https://developer.nvidia.com/blog/build-your-own-transaction-foundation-model-for-financial-intelligence/) · [Hugging Face search results above](https://huggingface.co/models?search=fraud)
