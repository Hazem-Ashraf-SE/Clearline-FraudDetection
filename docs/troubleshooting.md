# Troubleshooting

For Clearline, run `npm ci` and `npm run build` before `npm start`. Confirm that Node.js is 24.4 or newer. If port 8501 is in use, choose another loopback port by setting `CLEARLINE_PORT`. Use the same browser and address to resume a demo workspace.

The entries below describe the reference API and historical workflows.

| Symptom | Check |
| --- | --- |
| Gateway health returns 503 | Confirm the intended model directory contains both model binaries, calibrations, metrics, feature order, and the integrity manifest. Clear an old `FRAUD_MODEL_DIR` to return to the bundled model and restart. |
| Candidate shown as unavailable | Check the lab model paths, train the missing candidate, and restart the API to refresh loaded model bundles. The default Docker image carries the reference. |
| Unauthorized Analyst or Gateway request | Check the service's distinct keys and the value entered in the analyst field. Set both keys for separated role operation. The keyless demo is intended for a trusted loopback or isolated container bridge. |
| Wallet not accessible | Enter its issued owner token and exact wallet ID. The **Guided Omar** and **Simulation Lab** workflow can select their current wallet directly. |
| Owner payment returns 409 | Choose one of the wallet's verified sessions. After a network retry, keep the same values for the same transaction reference. Begin a fresh payment after a confirmed result. |
| Awaiting customer delivery | Use wallet refresh to check the inbox again. The outbox worker retries. During a guided run, wait for the alert before the unauthorized-report step. |
| Port already bound | Run one API for port 8000. Stop the corresponding native terminal or Compose project before starting the alternative. |
| Docker reports volume write permission failure | Follow the backup and ownership instructions for an [existing volume](docker.md#upgrade-an-existing-volume). Use an isolated rehearsal volume when possible. |
| Checkout lacks a payment database | Normal on first launch. The gateway initializes and migrates SQLite automatically. |
| Mobile form refresh interrupts input | Leave **Auto-refresh wallet** off while entering a payment. Analyst live monitoring has independent refresh controls. |
