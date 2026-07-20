#!/bin/bash
# ============================================
# Ubuntu .deb 安装包构建脚本 - minio-upload
# 在 Ubuntu 系统下运行，生成 .deb 安装包
#
# 前提: 先运行 ./build_ubuntu.sh 生成可执行文件
#        或直接运行本脚本（会自动调用打包）
#
# 用法: chmod +x build_deb.sh && ./build_deb.sh
# ============================================

set -e

# ---------- 颜色定义 ----------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${BLUE}[信息]${NC} $1"; }
ok()    { echo -e "${GREEN}[成功]${NC} $1"; }
warn()  { echo -e "${YELLOW}[提示]${NC} $1"; }
err()   { echo -e "${RED}[错误]${NC} $1"; exit 1; }

# ---------- 配置变量 ----------
PKG_NAME="minio-upload"
PKG_VERSION="${1:-1.0.0}"          # 可通过参数指定版本: ./build_deb.sh 1.2.0
PKG_ARCH="amd64"
INSTALL_DIR="/opt/${PKG_NAME}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  .deb 安装包构建脚本 - ${PKG_NAME}${NC}"
echo -e "${GREEN}  版本: ${PKG_VERSION}${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# ---------- [1/7] 系统检查 ----------
info "检测系统环境..."

if [[ "$(uname)" != "Linux" ]]; then
    err "此脚本只能在 Ubuntu/Linux 系统下运行！"
fi

# 检查 dpkg-deb
if ! command -v dpkg-deb &> /dev/null; then
    err "未检测到 dpkg-deb，请安装:\n  sudo apt install dpkg-dev"
fi
ok "dpkg-deb 可用"

# ---------- [2/7] 检查/构建可执行文件 ----------
info "检查可执行文件..."

if [ ! -f "$SCRIPT_DIR/dist/minio-upload" ]; then
    warn "未找到 dist/minio-upload，先执行 PyInstaller 打包..."
    if [ -f "$SCRIPT_DIR/build_ubuntu.sh" ]; then
        bash "$SCRIPT_DIR/build_ubuntu.sh"
    else
        err "找不到 build_ubuntu.sh，请先运行打包脚本"
    fi
fi

if [ ! -f "$SCRIPT_DIR/dist/minio-upload" ]; then
    err "打包后仍未找到 dist/minio-upload，打包可能失败"
fi
ok "可执行文件就绪"

# ---------- [3/7] 准备构建目录 ----------
info "准备 .deb 构建目录..."

BUILD_ROOT="$SCRIPT_DIR/deb-build"
PKG_ROOT="$BUILD_ROOT/${PKG_NAME}_${PKG_VERSION}_${PKG_ARCH}"

# 清理旧的构建
rm -rf "$BUILD_ROOT"
mkdir -p "$PKG_ROOT"

# 创建安装目录结构
mkdir -p "$PKG_ROOT${INSTALL_DIR}"
mkdir -p "$PKG_ROOT/usr/local/bin"
mkdir -p "$PKG_ROOT/usr/share/applications"
mkdir -p "$PKG_ROOT/DEBIAN"

ok "目录结构创建完成"

# ---------- [4/7] 复制文件 ----------
info "复制文件到安装目录..."

# 主程序
cp "$SCRIPT_DIR/dist/minio-upload" "$PKG_ROOT${INSTALL_DIR}/"
chmod 755 "$PKG_ROOT${INSTALL_DIR}/minio-upload"

# 配置文件（作为模板，防止覆盖用户已有配置）
cp "$SCRIPT_DIR/upload_config.json" "$PKG_ROOT${INSTALL_DIR}/upload_config.json.template"
chmod 644 "$PKG_ROOT${INSTALL_DIR}/upload_config.json.template"

# 也放一份正式配置文件（首次使用）
cp "$SCRIPT_DIR/upload_config.json" "$PKG_ROOT${INSTALL_DIR}/upload_config.json"
chmod 644 "$PKG_ROOT${INSTALL_DIR}/upload_config.json"

# 创建符号链接 -> 可在任何位置直接运行 minio-upload
ln -sf "${INSTALL_DIR}/minio-upload" "$PKG_ROOT/usr/local/bin/minio-upload"

# 桌面快捷方式
if [ -f "$SCRIPT_DIR/minio-upload.desktop" ]; then
    cp "$SCRIPT_DIR/minio-upload.desktop" "$PKG_ROOT/usr/share/applications/"
    chmod 644 "$PKG_ROOT/usr/share/applications/minio-upload.desktop"
fi

ok "文件复制完成"

# ---------- [5/7] 生成控制文件 ----------
info "生成 DEBIAN 控制文件..."

# 计算安装包大小（KB）
INSTALLED_SIZE=$(du -sk "$PKG_ROOT" | cut -f1)

# 获取系统架构
ACTUAL_ARCH=$(dpkg --print-architecture 2>/dev/null || echo "amd64")

cat > "$PKG_ROOT/DEBIAN/control" << EOF
Package: ${PKG_NAME}
Version: ${PKG_VERSION}
Section: utils
Priority: optional
Architecture: ${ACTUAL_ARCH}
Installed-Size: ${INSTALLED_SIZE}
Maintainer: Developer <developer@example.com>
Description: MinIO 文件上传工具
 将本地 .mcap/.bag 文件上传到 MinIO 对象存储，
 并同步写入 MySQL 数据库记录。
 支持进度条显示、文件时长解析、覆盖上传等功能。
Homepage: https://example.com
Depends: python3 (>= 3.8)
EOF

# 复制安装脚本
if [ -f "$SCRIPT_DIR/debian/postinst" ]; then
    cp "$SCRIPT_DIR/debian/postinst" "$PKG_ROOT/DEBIAN/postinst"
    chmod 755 "$PKG_ROOT/DEBIAN/postinst"
fi

if [ -f "$SCRIPT_DIR/debian/prerm" ]; then
    cp "$SCRIPT_DIR/debian/prerm" "$PKG_ROOT/DEBIAN/prerm"
    chmod 755 "$PKG_ROOT/DEBIAN/prerm"
fi

if [ -f "$SCRIPT_DIR/debian/postrm" ]; then
    cp "$SCRIPT_DIR/debian/postrm" "$PKG_ROOT/DEBIAN/postrm"
    chmod 755 "$PKG_ROOT/DEBIAN/postrm"
fi

ok "控制文件生成完成"

# ---------- [6/7] 构建 .deb ----------
info "开始构建 .deb 安装包..."

OUTPUT_DEB="$BUILD_ROOT/${PKG_NAME}_${PKG_VERSION}_${ACTUAL_ARCH}.deb"

dpkg-deb --build --root-owner-group "$PKG_ROOT" "$OUTPUT_DEB"

if [ ! -f "$OUTPUT_DEB" ]; then
    err ".deb 构建失败！"
fi

ok ".deb 安装包构建成功！"

# ---------- [7/7] 验证与输出 ----------
info "验证安装包内容..."
echo ""
echo -e "${CYAN}─── 安装包信息 ───${NC}"
dpkg-deb --info "$OUTPUT_DEB"
echo ""
echo -e "${CYAN}─── 安装包文件列表 ───${NC}"
dpkg-deb --contents "$OUTPUT_DEB" | head -30
echo ""

DEB_SIZE=$(du -h "$OUTPUT_DEB" | cut -f1)

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  ✅ .deb 安装包构建成功！${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "  安装包路径  : ${BLUE}${OUTPUT_DEB}${NC}"
echo -e "  安装包大小  : ${YELLOW}${DEB_SIZE}${NC}"
echo ""
echo -e "${YELLOW}────────────────────────────────────────${NC}"
echo -e "${YELLOW}  安装方法:${NC}"
echo -e ""
echo -e "  ${CYAN}方式1 - dpkg 安装:${NC}"
echo -e "    sudo dpkg -i ${PKG_NAME}_${PKG_VERSION}_${ACTUAL_ARCH}.deb"
echo -e "    # 如有依赖问题:"
echo -e "    sudo apt-get install -f"
echo -e ""
echo -e "  ${CYAN}方式2 - apt 安装（自动处理依赖）:${NC}"
echo -e "    sudo apt install ./${PKG_NAME}_${PKG_VERSION}_${ACTUAL_ARCH}.deb"
echo -e ""
echo -e "  ${CYAN}安装后使用:${NC}"
echo -e "    1. 编辑配置: sudo nano ${INSTALL_DIR}/upload_config.json"
echo -e "    2. 运行程序: minio-upload"
echo -e "    3. 或从应用菜单启动"
echo -e ""
echo -e "  ${CYAN}卸载方法:${NC}"
echo -e "    sudo apt remove ${PKG_NAME}"
echo -e "    # 完全清除配置:"
echo -e "    sudo apt purge ${PKG_NAME}"
echo -e "${YELLOW}────────────────────────────────────────${NC}"
echo ""
