@echo off
setlocal
title Scan Streak Remover
set "HERE=%~dp0"

if "%~1"=="" (
    echo Scan Streak Remover
    echo.
    echo Drag scanned images, or a folder of them, onto this file.
    echo Cleaned copies are saved next to the originals as "name (clean).jpg".
    echo.
    pause
    exit /b
)

where python >nul 2>nul || (
    echo Python was not found. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
)

python -c "import numpy, PIL, scipy" >nul 2>nul || (
    echo Installing the libraries this needs ^(one time only^)...
    python -m pip install --user -r "%HERE%requirements.txt" || (
        echo Could not install the libraries.
        pause
        exit /b 1
    )
)

python "%HERE%scan_streak_remover.py" %*
echo.
pause
