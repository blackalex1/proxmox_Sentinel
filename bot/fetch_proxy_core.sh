#!/usr/bin/env bash

# ==============================================================================
# Sing-box & Xray-Core Proxy Engine Downloader for Controller Bot
# Delegates directly to sentinel-core artifacts-download and geo-download
# ==============================================================================

set -o pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$SCRIPT_DIR/bin"
AUTO_MODE=0
PROXY_URL=""

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
RED='\033[0;31m'
NC='\033[0m'

while [[ $# -gt 0 ]]; do
    case "$1" in
        --auto|-y)
            AUTO_MODE=1
            shift
            ;;
        --proxy|-p)
            PROXY_URL="$2"
            shift 2
            ;;
        -*)
            shift
            ;;
        *)
            BIN_DIR="$1"
            shift
            ;;
    esac
done

mkdir -p "$BIN_DIR"

# Read PROXY_URL from .env or environment if not passed via CLI
if [ -z "$PROXY_URL" ]; then
    for env_file in "$SCRIPT_DIR/config/.env" "$SCRIPT_DIR/../bot/config/.env" "$SCRIPT_DIR/../.env" ".env"; do
        if [ -f "$env_file" ]; then
            ENV_P=$(grep -E '^[[:space:]]*PROXY_URL=' "$env_file" 2>/dev/null | cut -d'=' -f2- | tr -d '"'\'' ')
            if [ -n "$ENV_P" ]; then
                PROXY_URL="$ENV_P"
                break
            fi
        fi
    done
    if [ -z "$PROXY_URL" ]; then
        PROXY_URL="${HTTPS_PROXY:-${HTTP_PROXY:-${ALL_PROXY:-${https_proxy:-${http_proxy:-${all_proxy:-}}}}}}"
    fi
fi

VALID_PROXY=""
if [ -n "$PROXY_URL" ] && [[ "$PROXY_URL" =~ ^(http|https|socks4|socks5|socks5h):// ]]; then
    VALID_PROXY="$PROXY_URL"
    echo -e "${CYAN}[+] Использование прокси для Sing-box & Xray: $VALID_PROXY${NC}"
fi

# Detect OS / Arch
OS_TYPE="$(uname -s | tr '[:upper:]' '[:lower:]')"
case "$OS_TYPE" in
    linux*)   OS="linux" ;;
    darwin*)  OS="darwin" ;;
    msys*|mingw*|cygwin*) OS="windows" ;;
    *)        OS="linux" ;;
esac

ARCH_RAW="$(uname -m | tr '[:upper:]' '[:lower:]')"
case "$ARCH_RAW" in
    x86_64|amd64)   ARCH="amd64" ;;
    aarch64|arm64)  ARCH="arm64" ;;
    armv7*|armhf)   ARCH="armv7" ;;
    *)              ARCH="amd64" ;;
esac

# Detect current installed versions
SB_INSTALLED="Не установлено"
if [ -x "$BIN_DIR/sing-box" ] || [ -f "$BIN_DIR/sing-box.exe" ]; then
    SB_EXEC="$BIN_DIR/sing-box"
    [ -f "$BIN_DIR/sing-box.exe" ] && SB_EXEC="$BIN_DIR/sing-box.exe"
    SB_VER=$("$SB_EXEC" version 2>/dev/null | head -n 1 | awk '{print $3}' || true)
    SB_INSTALLED="${SB_VER:+Установлено (${SB_VER})}"
    SB_INSTALLED="${SB_INSTALLED:-Установлено}"
fi

XRAY_INSTALLED="Не установлено"
if [ -x "$BIN_DIR/xray" ] || [ -f "$BIN_DIR/xray.exe" ]; then
    XRAY_EXEC="$BIN_DIR/xray"
    [ -f "$BIN_DIR/xray.exe" ] && XRAY_EXEC="$BIN_DIR/xray.exe"
    XRAY_VER=$("$XRAY_EXEC" version 2>/dev/null | head -n 1 | awk '{print $2}' || true)
    XRAY_INSTALLED="${XRAY_VER:+Установлено (${XRAY_VER})}"
    XRAY_INSTALLED="${XRAY_INSTALLED:-Установлено}"
fi

find_sentinel_core_bin() {
    for cand in \
        "$BIN_DIR/sentinel-core-${OS}-${ARCH}" \
        "$BIN_DIR/sentinel-core-windows-${ARCH}.exe" \
        "$BIN_DIR/sentinel-core" \
        "$BIN_DIR/sentinel-core.exe"; do
        if [ -x "$cand" ] || [ -f "$cand" ]; then
            echo "$cand"
            return 0
        fi
    done
    return 1
}

ensure_sentinel_core_bin() {
    local SC_BIN
    SC_BIN="$(find_sentinel_core_bin)" || true
    if [ -z "$SC_BIN" ] && [ -f "$SCRIPT_DIR/fetch_core.sh" ]; then
        local CORE_ARGS=("$BIN_DIR")
        [ -n "$VALID_PROXY" ] && CORE_ARGS+=("--proxy" "$VALID_PROXY")
        bash "$SCRIPT_DIR/fetch_core.sh" "${CORE_ARGS[@]}" || return 1
        SC_BIN="$(find_sentinel_core_bin)" || true
    fi
    if [ -z "$SC_BIN" ]; then
        echo -e "${RED}✗ Бинарник sentinel-core не найден в $BIN_DIR.${NC}"
        return 1
    fi
    if [ "$OS" != "windows" ]; then
        chmod +x "$SC_BIN" 2>/dev/null || true
    fi
    echo "$SC_BIN"
    return 0
}

run_core_download() {
    local TARGET="$1"
    local SC_BIN
    SC_BIN="$(ensure_sentinel_core_bin)" || return 1

    local ARGS=()
    if [ "$TARGET" = "geo" ]; then
        ARGS=("geo-download" "--bin-dir" "$BIN_DIR")
    else
        ARGS=("artifacts-download" "--target" "$TARGET" "--bin-dir" "$BIN_DIR" "--force")
    fi
    [ -n "$VALID_PROXY" ] && ARGS+=("--proxy" "$VALID_PROXY")

    "$SC_BIN" "${ARGS[@]}"
}

fetch_singbox() {
    echo -e "${CYAN}[+] Загрузка Sing-box напрямую через sentinel-core (с проверкой SHA-256)...${NC}"
    if run_core_download "sing-box"; then
        [ "$OS" != "windows" ] && chmod +x "$BIN_DIR/sing-box" 2>/dev/null || true
        echo -e "${GREEN}✓ Sing-box успешно установлен в $BIN_DIR${NC}"
        return 0
    fi
    echo -e "${RED}✗ Не удалось загрузить Sing-box через sentinel-core.${NC}"
    return 1
}

fetch_xray() {
    echo -e "${CYAN}[+] Загрузка Xray-core напрямую через sentinel-core (с проверкой SHA-256)...${NC}"
    if run_core_download "xray"; then
        [ "$OS" != "windows" ] && chmod +x "$BIN_DIR/xray" 2>/dev/null || true
        echo -e "${GREEN}✓ Xray-core успешно установлен в $BIN_DIR${NC}"
        return 0
    fi
    echo -e "${RED}✗ Не удалось загрузить Xray-core через sentinel-core.${NC}"
    return 1
}

fetch_geodata() {
    if [ ! -f "$BIN_DIR/geoip.dat" ] || [ ! -f "$BIN_DIR/geosite.dat" ]; then
        echo -e "${CYAN}[+] Загрузка GeoIP/GeoSite баз напрямую через sentinel-core...${NC}"
        if run_core_download "geo"; then
            echo -e "${GREEN}✓ Geo-базы успешно установлены в $BIN_DIR${NC}"
            return 0
        fi
        echo -e "${RED}✗ Не удалось загрузить geoip.dat/geosite.dat через sentinel-core.${NC}"
        return 1
    fi
    return 0
}

if [ "$AUTO_MODE" -eq 1 ]; then
    if [ "$SB_INSTALLED" = "Не установлено" ]; then
        fetch_singbox || exit 1
    fi
    if [ "$XRAY_INSTALLED" = "Не установлено" ]; then
        fetch_xray || exit 1
    fi
    fetch_geodata || exit 1
else
    DEFAULT_PROXY_CHOICE="1"
    if [ "$SB_INSTALLED" != "Не установлено" ] || [ "$XRAY_INSTALLED" != "Не установлено" ]; then
        DEFAULT_PROXY_CHOICE="4"
    fi

    echo ""
    echo -e "${CYAN}====================================================${NC}"
    echo -e "${BLUE}🚀  ВЫБОР PROXY / VPN ДВИЖКА ДЛЯ FAILOVER МОСТА${NC}"
    echo -e "${CYAN}====================================================${NC}"
    echo -e "📌 Текущее состояние:"
    echo -e "  • ${YELLOW}Sing-box:${NC}  $SB_INSTALLED"
    echo -e "  • ${YELLOW}Xray-core:${NC} $XRAY_INSTALLED"
    echo -e "${CYAN}====================================================${NC}"
    echo -e "Варианты установки:"
    echo -e "  1) ${GREEN}🟢 Установить / Обновить Sing-box (Рекомендуется)${NC}"
    echo -e "  2) ${GREEN}🟢 Установить / Обновить Xray-core${NC}"
    echo -e "  3) 🌐 Установить оба движка (Sing-box + Xray-core)"
    echo -e "  4) ⏹️  Оставить текущие версии (Пропустить обновление)"
    read -t 15 -p "Выберите вариант [1-4] (по умолчанию $DEFAULT_PROXY_CHOICE): " PROXY_CHOICE || PROXY_CHOICE="$DEFAULT_PROXY_CHOICE"
    PROXY_CHOICE="${PROXY_CHOICE:-$DEFAULT_PROXY_CHOICE}"

    case "$PROXY_CHOICE" in
        1) fetch_singbox || exit 1 ;;
        2) fetch_xray || exit 1; fetch_geodata || exit 1 ;;
        3) fetch_singbox || exit 1; fetch_xray || exit 1; fetch_geodata || exit 1 ;;
        4) echo -e "${GREEN}[+] Обновление прокси-движков пропущено.${NC}" ;;
        *) [ "$DEFAULT_PROXY_CHOICE" = "4" ] && echo -e "${GREEN}[+] Обновление прокси-движков пропущено.${NC}" || { fetch_singbox || exit 1; } ;;
    esac
fi

chmod +x "$BIN_DIR"/* 2>/dev/null || true

exit 0
