@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   Kindle 传书助手 - 一键打包 exe
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没找到 python，请先安装 Python 3.10 或更高版本，并勾选 "Add python.exe to PATH"。
    pause
    exit /b 1
)

echo [1/3] 安装依赖（customtkinter / tkinterdnd2 / pyinstaller）...
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
)

echo.
echo [2/3] 正在打包...
python -m PyInstaller --noconfirm --onefile --windowed --icon app.ico --name "Kindle传书助手" --collect-data customtkinter --collect-all tkinterdnd2 --distpath dist --workpath build --specpath . kindle_share_app.py
if errorlevel 1 (
    echo [错误] 打包失败。
    pause
    exit /b 1
)

echo.
echo [3/3] 完成！生成的 exe 在： dist\Kindle传书助手.exe
pause