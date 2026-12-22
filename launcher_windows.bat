@echo off
REM ===========================================================
REM  Mai AI VTuber — Windows one-click launcher
REM  Waits for Python, installs deps on first run, starts server
REM ===========================================================
setlocal
cd /d "%~dp0"

echo.
echo  ============================================
echo   Mai AI VTuber  (Sakurajima Mai)
echo  ============================================
echo.

REM --- find python -------------------------------------------------
where py >nul 2>nul
if %errorlevel%==0 (
    set PY=py -3
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set PY=python
    ) else (
        echo [ERROR] Python not found.
        echo         Download Python 3.10+ from https://www.python.org/downloads/
        echo         and tick "Add python.exe to PATH" during install.
        pause
        exit /b 1
    )
)

echo [1/3] Python:
%PY% -V

REM --- create venv on first run ------------------------------------
if not exist ".venv\Scripts\python.exe" (
    echo [2/3] Creating virtual environment ^(first run only^)...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create venv.
        pause
        exit /b 1
    )
    echo        Installing dependencies ^(this can take a few minutes^)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] pip install failed.
        pause
        exit /b 1
    )
    echo        Installing desktop-control deps ^(Pillow + pyautogui^)...
    ".venv\Scripts\python.exe" -m pip install pillow pyautogui
) else (
    echo [2/3] venv already exists - skipping install.
)

REM --- optional: game env vars ------------------------------------
if exist ".game-llm.env" (
    for /f "usebackq tokens=* delims=" %%L in (".game-llm.env") do (
        for /f "tokens=1,* delims==" %%A in ("%%L") do (
            if not "%%A"=="" set "%%A=%%B"
        )
    )
)

echo [3/3] Starting server...
echo.
echo   Open:  http://localhost:12393/?token=%VTUBER_AUTH_TOKEN%
echo   Token: see .vtuber-auth
echo.
echo   Press Ctrl+C to stop.
echo.

".venv\Scripts\python.exe" run_server.py --verbose

endlocal
pause
