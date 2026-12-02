@echo off
cd /d "%~dp0"
echo Building standalone Pixo.exe with PyInstaller...
python -m PyInstaller --noconfirm --onefile --windowed --name Pixo --add-data "pixo/services/media_helper.ps1;pixo/services" run.py
if %errorlevel%==0 (
    echo.
    echo Built dist\Pixo.exe successfully!
) else (
    echo.
    echo Build failed.
)
pause
