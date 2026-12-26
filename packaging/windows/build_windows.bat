@echo off
title TPot.G - Windows EXE Builder
echo ===================================================
echo   TPot.G - Standalone Windows Builder
echo ===================================================

cd /d "%~dp0\..\.."

echo [+] Building React ReUI frontend...
if exist "frontend\package.json" (
    pushd frontend
    call npm ci || call npm install
    if errorlevel 1 (
        popd
        exit /b 1
    )
    call npm run build
    if errorlevel 1 (
        popd
        exit /b 1
    )
    popd
)

echo [+] Building Rust core binary (when cargo is available)...
where cargo >nul 2>&1
if %errorlevel%==0 (
    cargo build --release --manifest-path rust_core\Cargo.toml
)

echo [+] Installing PyInstaller...
pip install pyinstaller

set "EXTRA_DATA="
if exist "rust_core\target\release\tg-rust-core.exe" (
    set "EXTRA_DATA=--add-binary rust_core\target\release\tg-rust-core.exe;."
)
if exist "alembic.ini" (
    set "EXTRA_DATA=%EXTRA_DATA% --add-data alembic.ini;."
)

echo [+] Building standalone executable...
pyinstaller --noconfirm --onedir --windowed ^
    --name "tpot.g" ^
    --icon "assets\tg-power-suite.ico" ^
    --paths "backend" ^
    --add-data "frontend\dist;frontend\dist" ^
    --add-data "assets;assets" ^
    %EXTRA_DATA% ^
    --collect-data "babelfish" ^
    --collect-data "guessit" ^
    --collect-data "rebulk" ^
    --hidden-import "engineio.async_drivers.asgi" ^
    --hidden-import "pystray" ^
    --hidden-import "uvicorn" ^
    --hidden-import "telethon" ^
    --hidden-import "cryptg" ^
    --hidden-import "aiosqlite" ^
    --hidden-import "sqlalchemy" ^
    --hidden-import "alembic" ^
    --hidden-import "app.main" ^
    backend\run.py

echo.
echo ===================================================
echo   Build complete! Output in dist\tpot.g
echo ===================================================
pause
