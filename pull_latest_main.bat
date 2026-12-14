@echo off
setlocal

cd /d "%~dp0"

echo Checking for running Wan2GP Python processes...
powershell -NoProfile -Command "$procs = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*wan2gp*' -and $_.CommandLine -like '*wgp.py*' }); if ($procs.Count -gt 0) { $procs | ForEach-Object { Write-Host ('Stopping PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } else { Write-Host 'No running Wan2GP Python processes found.' }"

timeout /t 2 /nobreak >nul

for /f "delims=" %%b in ('git branch --show-current') do set "CURRENT_BRANCH=%%b"
if /i not "%CURRENT_BRANCH%"=="main" (
    echo Switching from %CURRENT_BRANCH% to main...
    git checkout main
    if errorlevel 1 (
        echo Failed to switch to main.
        pause
        exit /b 1
    )
)

echo Fetching origin/main...
git fetch origin main
if errorlevel 1 (
    echo git fetch failed.
    pause
    exit /b 1
)

echo Pulling latest main (fast-forward)...
git pull --ff-only origin main
if errorlevel 1 (
    echo.
    choice /C YN /M "Fast-forward pull failed. Force reset to origin/main (discards local tracked changes)?"
    if errorlevel 2 (
        echo Aborted.
        pause
        exit /b 1
    )
    if not errorlevel 1 (
        echo Aborted.
        pause
        exit /b 1
    )
    git reset --hard origin/main
    if errorlevel 1 (
        echo git reset --hard origin/main failed.
        pause
        exit /b 1
    )
)

echo.
echo Latest commit:
git log -1 --oneline
echo.
echo Working tree status:
git status -s
echo.
pause
