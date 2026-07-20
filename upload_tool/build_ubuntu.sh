#!/bin/bash
# ============================================
# Ubuntu 打包脚本 - minio-upload
# 在 Ubuntu 系统下运行，生成 Linux 可执行文件
# 用法: chmod +x build_ubuntu.sh && ./build_ubuntu.sh
# ============================================

set -e

# ---------- 颜色定义 ----------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # 无颜色

# ---------- 辅助函数 ----------
info()  { echo -e "${BLUE}[信息]${NC} $1"; }
ok()    { echo -e "${GREEN}[成功]${NC} $1"; }
warn()  { echo -e "${YELLOW}[提示]${NC} $1"; }
err()   { echo -e "${RED}[错误]${NC} $1"; exit 1; }

# ---------- 打印横幅 ----------
echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  Ubuntu 打包脚本 - minio-upload${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# ---------- [1/6] 系统检查 ----------
info "检测系统环境..."

# 检查是否为 Linux 系统
if [[ "$(uname)" != "Linux" ]]; then
    err "此脚本只能在 Ubuntu/Linux 系统下运行！当前系统: $(uname)"
fi

# 检查 Python3
if ! command -v python3 &> /dev/null; then
    err "未检测到 Python3，请先安装:\n  sudo apt install python3 python3-pip python3-venv"
fi
PYTHON_VERSION=$(python3 --version 2>&1)
ok "Python 环境: $PYTHON_VERSION"

# 检查 pip3
if ! command -v pip3 &> /dev/null && ! python3 -m pip --version &> /dev/null; then
    warn "未检测到 pip3，尝试安装..."
    sudo apt install -y python3-pip
fi
ok "pip 可用"

# 检查 venv 模块
if ! python3 -c "import venv" &> /dev/null; then
    warn "未检测到 python3-venv，尝试安装..."
    sudo apt install -y python3-venv
fi
ok "venv 模块可用"

# ---------- [2/6] 检查项目文件 ----------
info "检查项目文件..."

REQUIRED_FILES=("upload.py" "requirements.txt" "minio-upload.spec" "upload_config.json")
for f in "${REQUIRED_FILES[@]}"; do
    if [ ! -f "$f" ]; then
        err "缺少必要文件: $f"
    fi
done
ok "项目文件完整"

# ---------- [3/6] 创建/激活虚拟环境 ----------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/venv"

if [ ! -d "$VENV_DIR" ]; then
    info "创建 Python 虚拟环境..."
    python3 -m venv "$VENV_DIR"
    ok "虚拟环境创建完成"
else
    info "虚拟环境已存在，跳过创建"
fi

info "激活虚拟环境..."
source "$VENV_DIR/bin/activate"
ok "虚拟环境已激活: $(which python)"

# ---------- [4/6] 安装依赖 ----------
info "升级 pip 并安装依赖包..."
pip install --upgrade pip -q
pip install pyinstaller -q
pip install -r requirements.txt -q
ok "依赖安装完成"

# 列出已安装的关键包
echo ""
info "已安装的关键依赖:"
pip list 2>/dev/null | grep -E "pyinstaller|minio|pymysql|mcap|requests|pycryptodome|tqdm|humanize" || true
echo ""

# ---------- [5/6] 执行打包 ----------
info "清理旧的构建文件..."
rm -rf build/
rm -f dist/minio-upload

info "开始 PyInstaller 打包（单文件模式）..."
pyinstaller minio-upload.spec --clean --noconfirm

# 检查打包结果
if [ ! -f "dist/minio-upload" ]; then
    err "打包失败！未找到输出文件 dist/minio-upload"
fi
ok "PyInstaller 打包完成"

# ---------- [6/6] 输出整理 ----------
info "复制配置文件到 dist/ 目录..."
cp upload_config.json dist/

info "设置执行权限..."
chmod +x dist/minio-upload

# 获取文件大小
EXE_SIZE=$(du -h dist/minio-upload | cut -f1)

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  ✅ 打包成功！${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "  输出目录    : ${BLUE}dist/${NC}"
echo -e "  可执行文件  : ${BLUE}dist/minio-upload${NC}  (大小: ${YELLOW}$EXE_SIZE${NC})"
echo -e "  配置文件    : ${BLUE}dist/upload_config.json${NC}"
echo ""
echo -e "${YELLOW}────────────────────────────────────────${NC}"
echo -e "${YELLOW}  使用步骤:${NC}"
echo -e "  1. 编辑配置文件:  nano dist/upload_config.json"
echo -e "  2. 运行程序:      ./dist/minio-upload"
echo -e "  3. 指定目录:      ./dist/minio-upload /path/to/files"
echo -e "${YELLOW}────────────────────────────────────────${NC}"
echo ""
echo -e "${YELLOW}  分发说明:${NC}"
echo -e "  将 dist/ 目录下的 minio-upload 和 upload_config.json"
echo -e "  一起复制到目标 Ubuntu 机器即可运行。"
echo ""
echo -e "${YELLOW}  如需制作 .deb 安装包，请运行:${NC}"
echo -e "  ${GREEN}chmod +x build_deb.sh && ./build_deb.sh${NC}"
echo ""
