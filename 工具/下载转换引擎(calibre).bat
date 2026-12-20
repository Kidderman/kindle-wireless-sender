@echo off
chcp 65001 >nul
setlocal
set "TOOLS=%~dp0"
for %%I in ("%TOOLS%..") do set "ROOT=%%~fI"
set "INSTALL_DIR=%ROOT%\CalibrePortable"
set "CAL_EXE=%INSTALL_DIR%\Calibre Portable\Calibre\ebook-convert.exe"
set "VER=9.21.0"
set "URL1=https://download.calibre-ebook.com/%VER%/calibre-portable-installer-%VER%.exe"
set "URL2=https://gh-proxy.com/https://github.com/kovidgoyal/calibre/releases/download/v%VER%/calibre-portable-installer-%VER%.exe"
set "URL3=https://github.com/kovidgoyal/calibre/releases/download/v%VER%/calibre-portable-installer-%VER%.exe"
set "INST=%TEMP%\calibre-portable-installer-%VER%.exe"

echo ============================================================
echo   Kindle 传书助手 - 下载转换引擎 calibre（免费开源）
echo ============================================================
echo.
if exist "%CAL_EXE%" (
    echo [√] 已经装好了：%CAL_EXE%
    echo     不需要重复安装，直接关掉本窗口即可。
    pause
    exit /b 0
)

if exist "%INST%" (
    echo [i] 发现上次下载好的安装包，跳过下载。
    goto :install
)

echo 正在下载 calibre 便携版安装包（约 150 MB，请耐心等待）...
echo.
curl -L --fail --progress-bar -o "%INST%" "%URL1%"
if not errorlevel 1 goto :install
echo 官方源下载失败，换镜像重试...
curl -L --fail --progress-bar -o "%INST%" "%URL2%"
if not errorlevel 1 goto :install
curl -L --fail --progress-bar -o "%INST%" "%URL3%"
if not errorlevel 1 goto :install

echo.
echo [×] 下载失败。请手动打开下面网址下载 calibre-portable-installer 后双击运行：
echo     https://calibre-ebook.com/download_portable
pause
exit /b 1

:install
echo.
echo 即将打开 calibre 安装程序。
echo 请把"安装位置"填成下面这个文件夹：
echo     %INSTALL_DIR%
echo.
start /wait "" "%INST%" "%INSTALL_DIR%"

if exist "%CAL_EXE%" (
    echo.
    echo [√] 安装成功！关掉本窗口，重新打开 Kindle 传书助手 就能自动识别并使用转换了。
) else (
    echo.
    echo 没在 %INSTALL_DIR% 里找到 ebook-convert.exe。
    echo 如果你装到了别的文件夹，请把整个 "Calibre Portable" 文件夹挪到 %INSTALL_DIR% 下面；
    echo 或者直接重新打开 Kindle 传书助手 —— 它会自动到各盘常见位置找 calibre。
)
pause