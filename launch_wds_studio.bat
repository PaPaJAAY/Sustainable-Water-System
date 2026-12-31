@echo off
setlocal
cd /d "%~dp0"

if not exist "WDS_UI\.venv\Scripts\python.exe" (
    echo [ERROR] Isolated virtual environment interpreter not found: WDS_UI\.venv\Scripts\python.exe
    echo Recreate WDS_UI\.venv from WDS_UI\requirements_locked.txt before launching.
    pause
    exit /b 1
)

for /f "tokens=5" %%a in ('netstat -aon ^| findstr /R /C:":8501 " ^| findstr /C:"LISTENING"') do (
    if not "%%a"=="0" (
        echo Stopping stale process PID %%a on port 8501...
        taskkill /PID %%a /F >nul 2>nul
    )
)

echo ====================================================================
echo   WDS Studio - Integrated Urban Water Cycle Designer ^(A -^> B^)
echo   Interpreter: WDS_UI\.venv\Scripts\python.exe
echo   URL        : http://localhost:8501
echo ====================================================================
echo.
"WDS_UI\.venv\Scripts\python.exe" -B -m streamlit run WDS_UI/app.py --server.port 8501
pause
endlocal
