# Clean Windows installation

## Clearline Wallet

Install Node.js 24.4 or newer. Run these commands from the project directory:

```powershell
npm ci
npm test
npm run build
npm run admin:setup
npm run accounts:provision
npm start
```

Open [Clearline Wallet](http://127.0.0.1:8501). Sign in as `admin` with the password entered in the terminal, then set customer passwords from **Accounts**. `http://127.0.0.1:8501/health` returns `status: ok` and the frozen model version. The gateway creates `data/clearline.db`. For a separate workspace, set `$env:CLEARLINE_DB = Join-Path $env:TEMP 'clearline-rehearsal.db'` before provisioning and starting. Press Ctrl+C to stop the service.

## Reference API

For the legacy API and research tools, create a Python 3.11 virtual environment and install the pinned requirements. Keep the bundled files in `models/`, including `artifact_hashes.json`.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade "pip>=26.2.0" "setuptools>=84.1.0"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q -ra
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --workers 1 --no-proxy-headers --no-access-log
```

In a second PowerShell terminal opened in the project directory, verify readiness and run the original CLI scenario.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
.\.venv\Scripts\python.exe -m streaming.omar_demo
```

The reference gateway creates `data/gateway.db`. Set `FRAUD_DB_PATH` before startup to use a disposable reference database. The [Docker API](docker.md) runs the same reference service on port 8000. [Troubleshooting](troubleshooting.md)

