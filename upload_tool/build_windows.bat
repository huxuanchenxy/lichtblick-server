@echo off
chcp 65001 >nul
REM ============================================
REM Windows 打包脚本 - minio-upload
REM 在 Windows 系统下运行，生成 .exe 可执行文件
REM ============================================

echo.
echo ========================================
echo   Windows 打包脚本 - minio-upload
echo ========================================
echo.

REM 检查 Python 是否安装
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.8 及以上版本
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/4] Python 环境检查通过
python --version

REM 创建虚拟环境（可选但推荐）
if not exist "venv" (
    echo [2/4] 创建虚拟环境...
    python -m venv venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败
        pause
        exit /b 1
    )
)

REM 激活虚拟环境
echo [2/4] 激活虚拟环境...
call venv\Scripts\activate.bat

REM 安装依赖
echo [3/4] 安装依赖包...
pip install --upgrade pip
pip install pyinstaller
pip install -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)

REM 清理旧的构建
echo [4/4] 开始打包...
if exist "build" rmdir /s /q build
if exist "dist\minio-upload.exe" del /q dist\minio-upload.exe

REM 执行打包
pyinstaller minio-upload.spec --clean --noconfirm
if errorlevel 1 (
    echo [错误] 打包失败
    pause
    exit /b 1
)

REM 复制配置文件到 dist 目录
copy upload_config.json dist\ >nul

echo.
echo ========================================
echo   打包成功！
echo ========================================
echo.
echo 输出目录: dist\
echo 可执行文件: dist\minio-upload.exe
echo 配置文件: dist\upload_config.json
echo.
echo 使用说明:
echo   1. 编辑 dist\upload_config.json 填入正确的服务器信息
echo   2. 双击运行 minio-upload.exe
echo   3. 或命令行: minio-upload.exe "C:\path\to\files"
echo.
echo 分发时请将 dist\ 目录下的 .exe 和 .json 一起打包
echo.
pause
