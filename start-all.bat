@echo off
rem Starts the whole Clearline project on this computer:
rem   1. Fraud API (FastAPI reference gateway)  http://127.0.0.1:8000   (own database: data\datasets\gateway.db)
rem   2. Clearline Wallet (Node + React)         http://127.0.0.1:8501   (database: data\datasets\clearline.db)
rem Each runs in its own window; close a window to stop that part.
rem Already-running parts are left alone. Nothing here resets passwords or changes models or settings.
setlocal
cd /d "%~dp0"
title Clearline - starting

where node >nul 2>&1 || (echo [ERROR] Node.js 24.4 or newer is required: https://nodejs.org & goto :fail)
if not exist ".venv\Scripts\python.exe" (echo [ERROR] Python environment .venv is missing. See README "Reference API". & goto :fail)

if not exist "node_modules\" (
  echo Installing wallet dependencies...
  call npm.cmd ci || goto :fail
)

call :listening 8501 && goto :skipbuild
echo Building the wallet interface...
call npm.cmd run build || goto :fail
:skipbuild

call :listening 8000 && (echo Fraud API is already running on port 8000.) || (
  echo Starting the Fraud API on port 8000...
  start "Fraud API - port 8000" cmd /k ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log"
)

call :listening 8501 && (echo Clearline Wallet is already running on port 8501.) || (
  echo Starting Clearline Wallet on port 8501...
  start "Clearline Wallet - port 8501" cmd /k "node web/server.js"
)

echo Waiting for the services to answer...
call :wait http://127.0.0.1:8000/health "Fraud API"
call :wait http://127.0.0.1:8501/ "Clearline Wallet"

start "" http://127.0.0.1:8501
echo.
echo Wallet:   http://127.0.0.1:8501
echo Fraud API: http://127.0.0.1:8000/docs
echo To stop, close the "Clearline Wallet" and "Fraud API" windows.
ping -n 9 127.0.0.1 >nul
exit /b 0

:listening
netstat -ano | findstr /r /c:":%1 .*LISTENING" >nul
exit /b %errorlevel%

:wait
for /l %%i in (1,1,60) do (
  curl -s -o nul -f %1 >nul 2>&1 && (echo   %~2 is ready. & exit /b 0)
  ping -n 2 127.0.0.1 >nul
)
echo   [WARNING] %~2 did not answer within 60 seconds. Check its window for errors.
exit /b 1

:fail
echo.
echo Start-up stopped. Fix the message above and run start-all.bat again.
pause
exit /b 1
