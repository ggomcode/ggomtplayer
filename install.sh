#!/bin/bash
# =====================================================================
#  ggomtplayer installer (v0.1)
#  https://github.com/ggomcode/ggomtplayer
#
#  TeslaUSB 를 설치한 Raspberry Pi 에 ggomtplayer 를 한 번에 설치합니다.
#    1) 웹 미디어 플레이어 (차에서 http://203.0.113.80, 휴대폰 http://<핫스팟 주소>:8080)
#    2) MV -> MP3 자동 변환기 + FFmpeg (자동 다운로드)
#    3) 차량용 핫스팟 (집 Wi-Fi 와 동시 운영, 비밀번호 없음) + 방화벽
#
#  설치 (Pi 에서):
#    curl -fsSL https://raw.githubusercontent.com/ggomcode/ggomtplayer/main/install.sh | sudo bash
#  (TeslaUSB 이미지에는 git 이 없고 루트가 읽기 전용이라 git clone 방식은 쓰지 않습니다.
#   이미 내려받은 저장소가 있다면: sudo bash install.sh)
#
#  옵션:
#    --ssid NAME       핫스팟 이름 (기본: ggomtplayer)
#    --ap-ip ADDR      핫스팟 주소 (기본: 192.168.0.1)
#    --channel N       핫스팟 채널 (기본: 지금 집 Wi-Fi 채널)
#    --no-hotspot      핫스팟을 설정하지 않음 (플레이어만 설치)
#    --ffmpeg FILE     내려받지 않고 이 FFmpeg 실행 파일을 사용
#    --skip-ffmpeg     FFmpeg 설치 건너뜀 (MP3 자동 변환 비활성)
#    --yes             모든 질문에 기본값으로 진행 (핫스팟 동의 포함)
# =====================================================================
set -euo pipefail

REPO="ggomcode/ggomtplayer"
REF="${GGOMT_REF:-main}"

APP_DIR=/mutable/ggomtplayer
DATA_DIR=/backingfiles/ggomtplayer
LIB_DIR=$DATA_DIR/library
FFMPEG_BIN=$DATA_DIR/tools/ffmpeg
ENV_FILE=$APP_DIR/ggomtplayer.env
PORT=8080
# 테슬라용 주소: 차는 사설 주소(192.168.x.x 등)로는 인터넷 확인을 하지 않고, 브라우저도 사설
# 주소를 막을 수 있어서 문서용 예약 대역(TEST-NET-3, 인터넷에서 쓰이지 않음)의 주소를 쓴다.
CAR_IP=203.0.113.80
NMDIR=/etc/NetworkManager/system-connections
DNSMASQ_SHARED_DIR=/etc/NetworkManager/dnsmasq-shared.d
AP_PROFILE_ID="ggomtplayer AP"

c_b=$'\e[1m'; c_g=$'\e[32m'; c_y=$'\e[33m'; c_r=$'\e[31m'; c_0=$'\e[0m'
say()  { printf '%s\n' "$*"; }
step() { printf '\n%s==> %s%s\n' "$c_b" "$*" "$c_0"; }
ok()   { printf '  %s✔%s %s\n' "$c_g" "$c_0" "$*"; }
warn() { printf '  %s!%s %s\n' "$c_y" "$c_0" "$*"; }
die()  { printf '\n%s[설치 중단]%s %s\n' "$c_r" "$c_0" "$*" >&2; exit 1; }

# ---------------------------------------------------------------------
# 0) curl | bash 로 실행된 경우: 저장소 전체를 내려받아 그 안의 install.sh 로 다시 실행
# ---------------------------------------------------------------------
SELF_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  SELF_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
fi
if [ -z "$SELF_DIR" ] || [ ! -f "$SELF_DIR/app/media-server.py" ]; then
  [ "$(id -u)" -eq 0 ] || die "sudo 로 실행하세요."
  command -v curl >/dev/null || die "curl 이 없습니다."
  TMP=$(mktemp -d /tmp/ggomtplayer.XXXXXX)
  say "ggomtplayer 설치 파일을 내려받는 중... ($REPO@$REF)"
  curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$REF" -o "$TMP/src.tar.gz" \
    || die "내려받기에 실패했습니다. Pi 가 인터넷(집 Wi-Fi)에 연결되어 있는지 확인하세요."
  tar -xzf "$TMP/src.tar.gz" -C "$TMP"
  SRC=$(find "$TMP" -mindepth 2 -maxdepth 2 -name install.sh -path "*/install.sh" | head -1)
  [ -n "$SRC" ] || die "내려받은 파일에서 install.sh 를 찾지 못했습니다."
  if { : </dev/tty; } 2>/dev/null; then exec bash "$SRC" "$@" </dev/tty; else exec bash "$SRC" "$@"; fi
fi

# ---------------------------------------------------------------------
# 옵션
# ---------------------------------------------------------------------
AP_SSID="${AP_SSID:-}"; AP_IP="${AP_IP:-}"; AP_CHANNEL="${AP_CHANNEL:-}"
HOTSPOT="${HOTSPOT:-}"; FFMPEG_FILE=""; SKIP_FFMPEG=0; ASSUME_YES="${ASSUME_YES:-0}"
NEED_PKGS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ssid) AP_SSID="${2:-}"; shift 2 ;;
    --ap-ip) AP_IP="${2:-}"; shift 2 ;;
    --channel) AP_CHANNEL="${2:-}"; shift 2 ;;
    --no-hotspot) HOTSPOT=no; shift ;;
    --ffmpeg) FFMPEG_FILE="${2:-}"; shift 2 ;;
    --skip-ffmpeg) SKIP_FFMPEG=1; shift ;;
    -y|--yes) ASSUME_YES=1; shift ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) die "알 수 없는 옵션: $1  (도움말: sudo bash install.sh --help)" ;;
  esac
done

HAVE_TTY=0
if [ "$ASSUME_YES" != 1 ] && { : </dev/tty; } 2>/dev/null; then HAVE_TTY=1; fi

ask() {  # ask 변수명 "질문" 기본값
  local var=$1 q=$2 def=$3 ans=""
  if [ -n "${!var:-}" ]; then return; fi
  if [ "$HAVE_TTY" = 1 ]; then
    read -r -p "  $q [$def]: " ans </dev/tty || true
  fi
  printf -v "$var" '%s' "${ans:-$def}"
}
confirm() {  # confirm "질문"  → yes 입력 필요
  [ "$ASSUME_YES" = 1 ] && return 0
  [ "$HAVE_TTY" = 1 ] || die "확인 입력을 받을 수 없습니다. --yes 옵션으로 실행하세요."
  local ans; read -r -p "  $1 (yes 입력): " ans </dev/tty || true
  [ "$ans" = yes ]
}

say
say "${c_b}=================================================${c_0}"
say "${c_b}  ggomtplayer 설치${c_0}"
say "${c_b}=================================================${c_0}"

# ---------------------------------------------------------------------
# 1) 사전 점검
# ---------------------------------------------------------------------
step "1/7 사전 점검"
[ "$(id -u)" -eq 0 ] || die "sudo 로 실행하세요:  sudo bash install.sh"
[ -x /root/bin/remountfs_rw ] || die "TeslaUSB 가 설치된 Pi 가 아닙니다 (/root/bin/remountfs_rw 없음).
먼저 TeslaUSB 이미지를 설치하세요: https://github.com/marcone/teslausb"
[ -e /teslausb/TESLAUSB_SETUP_FINISHED ] || warn "TeslaUSB 설치 완료 표시가 없습니다. TeslaUSB 설치가 끝난 뒤 실행하는 것을 권장합니다."
mountpoint -q /backingfiles || die "/backingfiles 가 마운트되어 있지 않습니다. TeslaUSB 설치가 끝났는지 확인하세요."
mountpoint -q /mutable || die "/mutable 이 마운트되어 있지 않습니다. TeslaUSB 설치가 끝났는지 확인하세요."
command -v python3 >/dev/null || die "python3 가 없습니다."
PYV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 7) else 1)' || die "Python 3.7 이상이 필요합니다 (현재 $PYV)."
MODEL=$(tr -d '\0' 2>/dev/null </proc/device-tree/model || true); MODEL=${MODEL:-알 수 없음}
ok "TeslaUSB 확인, Python $PYV"
ok "보드: $MODEL"
case "$MODEL" in *"Zero 2"*) ;; *) warn "Raspberry Pi Zero 2 W 에서 시험한 설치 프로그램입니다. 다른 보드에서는 핫스팟 동작이 다를 수 있습니다." ;; esac

# TeslaUSB 내장 핫스팟(비밀번호 있음)이 켜져 있으면 중단
for f in /root/teslausb_setup_variables.conf /boot/firmware/teslausb_setup_variables.conf /boot/teslausb_setup_variables.conf; do
  if [ -f "$f" ] && grep -qE '^[[:space:]]*export[[:space:]]+AP_SSID=' "$f"; then
    die "$f 에 AP_SSID 가 설정되어 있습니다.
TeslaUSB 내장 핫스팟(비밀번호 있음)은 Pi Zero 2 W 에서 통신이 되지 않는 경우가 많습니다.
그 줄 앞에 # 을 붙여 끄고 재부팅한 뒤 다시 설치하세요. 핫스팟은 이 설치 프로그램이 만듭니다."
  fi
done

# 저장 공간 (파티션 변경은 필요 없음: TeslaUSB 의 /backingfiles 안에 폴더를 만들어 사용)
BF_TOTAL=$(df -B1 --output=size /backingfiles | tail -1)
BF_FREE=$(df -B1 --output=avail /backingfiles | tail -1)
RESERVED=0
for img in /backingfiles/*_disk.bin; do
  [ -f "$img" ] || continue
  a=$(stat -c %s "$img"); u=$(( $(stat -c %b "$img") * 512 ))
  [ "$a" -gt "$u" ] && RESERVED=$((RESERVED + a - u))
done
LIB_ROOM=$((BF_FREE - RESERVED)); [ "$LIB_ROOM" -lt 0 ] && LIB_ROOM=0
gb() { awk -v b="$1" 'BEGIN{printf "%.1fGB", b/1024/1024/1024}'; }
ok "/backingfiles: 전체 $(gb "$BF_TOTAL"), 지금 여유 $(gb "$BF_FREE")"
ok "블랙박스·음악 드라이브가 다 찼을 때를 고려한 라이브러리 여유: 약 $(gb "$LIB_ROOM")"
[ "$LIB_ROOM" -lt $((3*1024*1024*1024)) ] && warn "라이브러리 공간이 3GB 미만입니다. 블랙박스가 가득 차면 동영상을 많이 넣을 수 없습니다.
     TeslaUSB 설정의 CAM_SIZE / MUSIC_SIZE 를 줄이거나 더 큰 SD 카드를 쓰는 것을 고려하세요."

# 이전 ggomtplayer 설치 값 (다시 설치할 때 기본값으로 사용)
prev() { [ -f "$APP_DIR/install.conf" ] || return 0; ( . "$APP_DIR/install.conf" 2>/dev/null; eval "printf '%s' \"\${$1:-}\"" ); }
PREV_HOTSPOT=$(prev HOTSPOT); PREV_SSID=$(prev AP_SSID); PREV_IP=$(prev AP_IP); PREV_CH=$(prev AP_CHANNEL)
[ -n "$PREV_HOTSPOT" ] && ok "이전 설치 설정을 찾았습니다 (핫스팟: ${PREV_SSID:-없음}). 기본값으로 사용합니다."

# 기존 'Tesla Media' 수동 설치(이전 버전) 감지
LEGACY=0
[ -f /etc/systemd/system/tesla-media.service ] && LEGACY=1

# ---------------------------------------------------------------------
# 2) 핫스팟 설정 받기
# ---------------------------------------------------------------------
step "2/7 차량용 핫스팟"
HOME_SSID=""; HOME_CH=""
if command -v iw >/dev/null; then
  HOME_SSID=$(iw dev wlan0 info 2>/dev/null | awk '/^[ \t]*ssid / {sub(/^[ \t]*ssid /,""); print; exit}' || true)
  HOME_CH=$(iw dev wlan0 info 2>/dev/null | awk '/channel/ {print $2; exit}' || true)
elif command -v nmcli >/dev/null; then
  # iw 가 없으면 NetworkManager 로 확인 (출력 형식: *:SSID:채널, SSID 안의 : 는 \: 로 표시됨)
  line=$(nmcli -t -f IN-USE,SSID,CHAN device wifi list ifname wlan0 --rescan no 2>/dev/null | grep -m1 '^\*:' || true)
  if [ -n "$line" ]; then
    HOME_CH=${line##*:}; s=${line#\*:}; s=${s%:*}; HOME_SSID=${s//\\:/:}
  fi
fi
[[ "$HOME_CH" =~ ^[0-9]+$ ]] || HOME_CH=""
HOME_NET=$(ip -4 -o addr show dev wlan0 2>/dev/null | awk '{print $4; exit}' || true)
say "  집 Wi-Fi(wlan0): ${HOME_SSID:-연결 안 됨}  채널: ${HOME_CH:-?}  주소: ${HOME_NET:-없음}"

if [ -z "$HOTSPOT" ]; then
  DEF_HS=${PREV_HOTSPOT:-yes}
  if [ "$HAVE_TTY" = 1 ]; then
    if [ "$DEF_HS" = yes ]; then hint="Y/n"; else hint="y/N"; fi
    read -r -p "  차량에서 접속할 핫스팟을 설정할까요? [$hint]: " a </dev/tty || true
    case "${a:-}" in
      n|N|no|NO) HOTSPOT=no ;;
      y|Y|yes|YES) HOTSPOT=yes ;;
      *) HOTSPOT=$DEF_HS ;;
    esac
  else
    HOTSPOT=$DEF_HS
  fi
fi

if [ "$HOTSPOT" = yes ]; then
  command -v nmcli >/dev/null || die "NetworkManager(nmcli)가 없습니다. Bookworm 기반 TeslaUSB 이미지가 필요합니다.
--no-hotspot 으로 플레이어만 설치할 수 있습니다."
  [ -d "$NMDIR" ] || die "NetworkManager 설정 폴더가 없습니다 ($NMDIR). --no-hotspot 으로 플레이어만 설치할 수 있습니다."
  # 없으면 설치 단계에서 apt 로 설치 (TeslaUSB 설치 과정에서 빠질 수 있음)
  command -v iw >/dev/null || NEED_PKGS="$NEED_PKGS iw"
  command -v nft >/dev/null || NEED_PKGS="$NEED_PKGS nftables"
  command -v dnsmasq >/dev/null || NEED_PKGS="$NEED_PKGS dnsmasq-base"
  NEED_PKGS=${NEED_PKGS# }
  cat <<'EOT'

  ┌───────────────────────── 반드시 읽어 주세요 ─────────────────────────┐
  │ • 핫스팟은 "비밀번호 없는(Open) Wi-Fi" 로 만들어집니다.                  │
  │   Pi Zero 2 W 의 Wi-Fi 칩은 집 Wi-Fi 와 핫스팟을 동시에 쓸 때            │
  │   암호화(WPA) 통신이 깨지는 경우가 있어, 비밀번호를 걸면                  │
  │   접속은 되는데 플레이어가 열리지 않습니다.                              │
  │ • 대신 방화벽이 핫스팟 쪽에서 플레이어·DHCP·DNS 만 허용하고,              │
  │   SSH·TeslaUSB 웹(블랙박스)·집 네트워크로의 통과는 막습니다.              │
  │   근처의 누구나 핫스팟에 접속해 플레이어를 볼 수는 있습니다.               │
  │ • 핫스팟은 집 Wi-Fi 와 같은 채널을 씁니다.                               │
  │   공유기 2.4GHz 채널을 "자동"이 아닌 고정값으로 설정해 두세요.            │
  └──────────────────────────────────────────────────────────────────────┘

EOT
  ask AP_SSID "핫스팟 이름(SSID)" "${PREV_SSID:-ggomtplayer}"
  n=$(printf '%s' "$AP_SSID" | wc -c)
  [ "$n" -ge 1 ] && [ "$n" -le 32 ] || die "핫스팟 이름은 1~32바이트여야 합니다 (한글은 글자당 3바이트)."
  [ "$AP_SSID" != "${HOME_SSID:-}" ] || die "핫스팟 이름이 집 Wi-Fi 이름과 같으면 안 됩니다."

  DEF_IP=${PREV_IP:-192.168.0.1}
  if [ -n "${HOME_NET:-}" ] && [ "${HOME_NET%.*}" = "${DEF_IP%.*}" ]; then DEF_IP=192.168.50.1; fi
  ask AP_IP "핫스팟 주소" "$DEF_IP"
  [[ "$AP_IP" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || die "주소 형식이 올바르지 않습니다: $AP_IP"
  for o in "${BASH_REMATCH[@]:1}"; do [ "$o" -le 255 ] || die "주소 형식이 올바르지 않습니다: $AP_IP"; done
  last=${AP_IP##*.}
  [ "$last" -ge 1 ] && [ "$last" -le 9 ] || die "핫스팟 주소의 마지막 숫자는 1~9 여야 합니다 (접속 기기가 .10~.254 를 받습니다)."
  if [ -n "${HOME_NET:-}" ] && [ "${HOME_NET%.*}" = "${AP_IP%.*}" ]; then
    die "핫스팟 대역(${AP_IP%.*}.x)이 집 Wi-Fi 대역($HOME_NET)과 겹칩니다. 다른 주소를 쓰세요 (예: 192.168.50.1)."
  fi

  DEF_CH=${HOME_CH:-${PREV_CH:-6}}
  if [ -n "${HOME_CH:-}" ] && [ "$HOME_CH" -gt 13 ]; then
    warn "집 Wi-Fi 가 5GHz(채널 $HOME_CH)입니다. Pi Zero 2 W 는 2.4GHz 만 지원하므로 공유기 설정을 확인하세요."
    DEF_CH=6
  fi
  ask AP_CHANNEL "핫스팟 채널 (집 공유기 2.4GHz 채널과 같게)" "$DEF_CH"
  [[ "$AP_CHANNEL" =~ ^[0-9]+$ ]] && [ "$AP_CHANNEL" -ge 1 ] && [ "$AP_CHANNEL" -le 13 ] || die "채널은 1~13 이어야 합니다."
fi

# ---------------------------------------------------------------------
# 3) 확인
# ---------------------------------------------------------------------
step "3/7 설치 내용 확인"
say "  플레이어      : $APP_DIR  (포트 $PORT)"
say "  미디어 폴더   : $LIB_DIR/{MV,mp3}"
if [ "$SKIP_FFMPEG" = 1 ]; then say "  FFmpeg        : 설치 안 함 (MP3 자동 변환 꺼짐)"
elif [ -n "$FFMPEG_FILE" ]; then say "  FFmpeg        : $FFMPEG_FILE 사용"
else say "  FFmpeg        : 인터넷에서 내려받아 설치 ($FFMPEG_BIN)"; fi
if [ "$HOTSPOT" = yes ]; then
  say "  핫스팟        : $AP_SSID  (비밀번호 없음)"
  say "  핫스팟 주소   : $AP_IP   →  플레이어: 차 http://$CAR_IP , 휴대폰 http://$AP_IP:$PORT"
  say "  핫스팟 채널   : $AP_CHANNEL"
  [ -n "$NEED_PKGS" ] && say "  추가 패키지   : $NEED_PKGS  (apt 로 설치)"
else
  say "  핫스팟        : 설정 안 함"
fi
[ "$LEGACY" = 1 ] && say "  이전 버전     : 'Tesla Media' 설치를 찾았습니다. 서비스를 끄고 미디어를 ggomtplayer 로 옮깁니다."
say
confirm "이대로 설치할까요?" || die "취소했습니다."

/root/bin/remountfs_rw >/dev/null
BK=/mutable/ggomtplayer-install-backup-$(date +%Y%m%d-%H%M%S)
mkdir -p "$BK"

# ---------------------------------------------------------------------
# 4) 이전 버전(Tesla Media) 정리 및 이전
# ---------------------------------------------------------------------
if [ "$LEGACY" = 1 ]; then
  step "4/7 이전 버전 정리"
  for u in tesla-media tesla-auto-convert tesla-ap0 tesla-ap-firewall; do
    if [ -f "/etc/systemd/system/$u.service" ]; then
      systemctl disable --now "$u.service" >/dev/null 2>&1 || true
      mv "/etc/systemd/system/$u.service" "$BK/"
      ok "이전 서비스 끔: $u"
    fi
  done
  nft delete table inet tesla_ap 2>/dev/null || true
  [ -f /etc/tesla-ap-firewall.nft ] && mv /etc/tesla-ap-firewall.nft "$BK/"
  mkdir -p "$LIB_DIR" "$APP_DIR/state" "$DATA_DIR/tools"
  if [ -d /backingfiles/music-library ] && [ -z "$(ls -A "$LIB_DIR" 2>/dev/null)" ]; then
    rmdir "$LIB_DIR" && mv /backingfiles/music-library "$LIB_DIR"
    ok "미디어 이동: /backingfiles/music-library → $LIB_DIR"
  fi
  if [ -f /mutable/tesla-media/state/selection.json ] && [ ! -f "$APP_DIR/state/selection.json" ]; then
    cp -a /mutable/tesla-media/state/selection.json "$APP_DIR/state/selection.json"
    ok "체크 상태 복사"
  fi
  if [ -x /backingfiles/tools/ffmpeg ] && [ ! -x "$FFMPEG_BIN" ] && [ -z "$FFMPEG_FILE" ]; then
    FFMPEG_FILE=/backingfiles/tools/ffmpeg
  fi
else
  step "4/7 이전 버전 없음 (건너뜀)"
fi

# ---------------------------------------------------------------------
# 5) FFmpeg
# ---------------------------------------------------------------------
step "5/7 FFmpeg (MP3 변환)"
mkdir -p "$DATA_DIR/tools" "$LIB_DIR/MV" "$LIB_DIR/mp3"
# grep -q 는 찾는 즉시 끝나 ffmpeg 가 SIGPIPE 로 실패하고, pipefail 때문에 '없음'으로 오판함 → 끝까지 읽음
ffmpeg_ok() { [ -x "$1" ] && "$1" -hide_banner -encoders 2>/dev/null | grep libmp3lame >/dev/null; }
if [ "$SKIP_FFMPEG" = 1 ]; then
  warn "건너뜀. MV 를 MP3 로 바꾸는 기능은 동작하지 않습니다."
elif [ -n "$FFMPEG_FILE" ]; then
  [ -f "$FFMPEG_FILE" ] || die "FFmpeg 파일이 없습니다: $FFMPEG_FILE"
  [ "$(readlink -f "$FFMPEG_FILE")" = "$(readlink -f "$FFMPEG_BIN" 2>/dev/null || true)" ] || install -m 755 "$FFMPEG_FILE" "$FFMPEG_BIN"
  ffmpeg_ok "$FFMPEG_BIN" && ok "설치: $FFMPEG_BIN" || warn "이 FFmpeg 에는 MP3 인코더(libmp3lame)가 없습니다."
elif ffmpeg_ok "$FFMPEG_BIN"; then
  ok "이미 설치되어 있습니다: $FFMPEG_BIN"
else
  case "$(dpkg --print-architecture 2>/dev/null || uname -m)" in
    armhf|armv7l|armv6l) FARCH=armhf ;;
    arm64|aarch64) FARCH=arm64 ;;
    *) FARCH="" ;;
  esac
  if [ -z "$FARCH" ]; then
    warn "이 시스템용 FFmpeg 를 자동으로 받을 수 없습니다. --ffmpeg 옵션으로 직접 지정하세요."
  else
    URL="https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-$FARCH-static.tar.xz"
    TMPF=$(mktemp -d /backingfiles/.ggomt-ffmpeg.XXXXXX)
    say "  내려받는 중 ($FARCH, 약 20~30MB)..."
    if curl -fL --retry 2 -o "$TMPF/ff.tar.xz" "$URL" && curl -fsSL -o "$TMPF/ff.md5" "$URL.md5"; then
      want=$(awk '{print $1}' "$TMPF/ff.md5"); got=$(md5sum "$TMPF/ff.tar.xz" | awk '{print $1}')
      if [ "$want" = "$got" ]; then
        python3 - "$TMPF/ff.tar.xz" "$TMPF/ffmpeg" <<'PYEOF'
import os, sys, tarfile, shutil
with tarfile.open(sys.argv[1], "r:xz") as t:
    members = [m for m in t.getmembers() if m.isfile()]
    m = next(m for m in members if m.name.rsplit("/", 1)[-1] == "ffmpeg")
    with t.extractfile(m) as src, open(sys.argv[2], "wb") as dst:
        shutil.copyfileobj(src, dst)
    # 라이선스·빌드 정보 문서도 함께 보관 (GPLv3.txt, readme.txt 등)
    outdir = os.path.dirname(sys.argv[2])
    for m in members:
        name = m.name.rsplit("/", 1)[-1]
        if name.lower().endswith(".txt") and m.size < 2_000_000:
            with t.extractfile(m) as src, open(os.path.join(outdir, "ffmpeg-" + name), "wb") as dst:
                shutil.copyfileobj(src, dst)
PYEOF
        install -m 755 "$TMPF/ffmpeg" "$FFMPEG_BIN"
        for doc in "$TMPF"/ffmpeg-*.txt; do
          [ -f "$doc" ] && install -m 644 "$doc" "$DATA_DIR/tools/"
        done
        ls "$DATA_DIR"/tools/ffmpeg-*.txt >/dev/null 2>&1 && ok "FFmpeg 라이선스 문서 보관: $DATA_DIR/tools/ffmpeg-*.txt"
        ffmpeg_ok "$FFMPEG_BIN" && ok "설치: $FFMPEG_BIN" || warn "FFmpeg 실행 확인에 실패했습니다."
      else
        warn "내려받은 파일의 MD5 가 맞지 않아 설치하지 않았습니다. 나중에 다시 설치를 실행하세요."
      fi
    else
      warn "FFmpeg 내려받기에 실패했습니다. 플레이어는 동작하지만 MP3 자동 변환은 꺼집니다.
     인터넷 연결을 확인한 뒤 설치를 다시 실행하면 됩니다."
    fi
    rm -rf "$TMPF"
  fi
fi

# ---------------------------------------------------------------------
# 6) 플레이어
# ---------------------------------------------------------------------
step "6/7 플레이어 설치"
systemctl stop ggomtplayer.service ggomtplayer-convert.service ggomtplayer-netlog.service 2>/dev/null || true
mkdir -p "$APP_DIR/logs" "$APP_DIR/state"
for f in media-server.py auto_convert.py netlog.py; do
  [ -f "$APP_DIR/$f" ] && ! cmp -s "$SELF_DIR/app/$f" "$APP_DIR/$f" && cp -a "$APP_DIR/$f" "$BK/"
  install -m 644 "$SELF_DIR/app/$f" "$APP_DIR/$f"
done
[ -f "$SELF_DIR/VERSION" ] && install -m 644 "$SELF_DIR/VERSION" "$APP_DIR/VERSION"
[ -f "$APP_DIR/state/selection.json" ] || printf '{\n  "unchecked": []\n}\n' > "$APP_DIR/state/selection.json"
python3 -m py_compile "$APP_DIR/media-server.py" "$APP_DIR/auto_convert.py" "$APP_DIR/netlog.py" || die "플레이어 코드 검사에 실패했습니다."

cat > "$ENV_FILE" <<EOF
# ggomtplayer 설정 (설치 프로그램이 작성)
GGOMT_LIBRARY_DIR=$LIB_DIR
GGOMT_STATE_FILE=$APP_DIR/state/selection.json
GGOMT_FFMPEG=$FFMPEG_BIN
GGOMT_LOG_DIR=$APP_DIR/logs
GGOMT_PORT=$PORT
EOF

cat > /etc/systemd/system/ggomtplayer.service <<EOF
[Unit]
Description=ggomtplayer web media player
Requires=backingfiles.mount mutable.mount
After=backingfiles.mount mutable.mount network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=$ENV_FILE
WorkingDirectory=$APP_DIR
ExecStart=/usr/bin/python3 $APP_DIR/media-server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/ggomtplayer-convert.service <<EOF
[Unit]
Description=ggomtplayer MV to MP3 auto converter
Requires=backingfiles.mount mutable.mount
After=backingfiles.mount mutable.mount

[Service]
Type=simple
EnvironmentFile=$ENV_FILE
WorkingDirectory=$APP_DIR
ExecStart=/usr/bin/python3 $APP_DIR/auto_convert.py
Nice=10
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
ok "플레이어 설치: $APP_DIR"

# ---------------------------------------------------------------------
# 7) 핫스팟 + 방화벽
# ---------------------------------------------------------------------
if [ "$HOTSPOT" = yes ]; then
  step "7/7 핫스팟·방화벽 설정"

  if [ -n "$NEED_PKGS" ]; then
    say "  필요한 패키지 설치: $NEED_PKGS"
    # shellcheck disable=SC2086
    if ! DEBIAN_FRONTEND=noninteractive apt-get install -y $NEED_PKGS; then
      apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y $NEED_PKGS \
        || die "패키지 설치에 실패했습니다: $NEED_PKGS  (인터넷 연결 확인 후 다시 실행하세요)"
    fi
    for c in iw nft dnsmasq; do command -v "$c" >/dev/null || die "핫스팟에 필요한 명령이 없습니다: $c"; done
    ok "패키지 설치: $NEED_PKGS"
  fi

  # 핫스팟(ipv4 shared)의 DHCP(dnsmasq)는 /var/lib/NetworkManager 에 임대 파일을 씁니다.
  # TeslaUSB 는 AP_SSID 를 설정했을 때만 이 폴더를 /mutable 로 옮기므로,
  # 그대로 두면 읽기 전용 루트에서 DHCP 가 시작되지 못해 접속 기기가 IP 를 받지 못합니다.
  NM_STATE=/var/lib/NetworkManager
  NM_STATE_M=/mutable/var/lib/NetworkManager
  mkdir -p "$NM_STATE_M"
  if [ -L "$NM_STATE" ]; then
    ok "NetworkManager 상태 폴더: 이미 /mutable 사용 중"
  else
    if [ -d "$NM_STATE" ]; then
      cp -a "$NM_STATE/." "$NM_STATE_M/"
      rm -rf "$NM_STATE"
    fi
    ln -s "$NM_STATE_M" "$NM_STATE"
    ok "NetworkManager 상태 폴더를 $NM_STATE_M 로 옮김 (읽기 전용 루트에서도 핫스팟 DHCP 동작)"
  fi

  cp -a "$NMDIR" "$BK/" 2>/dev/null || true
  python3 - "$NMDIR" "$AP_SSID" "$AP_IP/24" "$AP_CHANNEL" "$BK" "$AP_PROFILE_ID" <<'PYEOF'
import configparser, glob, os, shutil, sys, uuid
nmdir, ssid, addr, channel, bk, ap_id = sys.argv[1:]

def load(p):
    c = configparser.ConfigParser(interpolation=None, strict=False)
    c.optionxform = str
    c.read(p, encoding="utf-8")
    return c

def save(c, p):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        c.write(f, space_around_delimiters=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)

home = []
for p in sorted(glob.glob(os.path.join(nmdir, "*.nmconnection"))):
    c = load(p)
    if c.get("connection", "type", fallback="") not in ("wifi", "802-11-wireless"):
        continue
    if c.get("wifi", "mode", fallback="infrastructure") == "ap":
        shutil.move(p, os.path.join(bk, "removed-" + os.path.basename(p)))
        print("  ✔ 이전 핫스팟 프로필 정리:", os.path.basename(p))
        continue
    if not c.has_section("wifi"):
        c.add_section("wifi")
    c["connection"]["interface-name"] = "wlan0"
    c["wifi"]["powersave"] = "2"
    save(c, p)
    home.append(c.get("wifi", "ssid", fallback=os.path.basename(p)))
for h in home:
    print("  ✔ 집 Wi-Fi 프로필 정리 (wlan0 고정, 절전 끔):", h)
if not home:
    print("  ! 집 Wi-Fi 프로필을 찾지 못했습니다. TeslaUSB 설정의 SSID/WIFIPASS 를 확인하세요.")

ap = configparser.ConfigParser(interpolation=None)
ap.optionxform = str
ap["connection"] = {"id": ap_id, "uuid": str(uuid.uuid4()), "type": "wifi",
                    "autoconnect": "true", "interface-name": "ap0"}
ap["wifi"] = {"band": "bg", "channel": channel, "mode": "ap", "powersave": "2", "ssid": ssid}
ap["ipv4"] = {"address1": addr, "method": "shared"}
ap["ipv6"] = {"method": "disabled"}
ap["proxy"] = {}
save(ap, os.path.join(nmdir, "ggomtplayer-ap.nmconnection"))
print("  ✔ 핫스팟 프로필:", ssid)
PYEOF

  cat > /etc/systemd/system/ggomtplayer-ap0.service <<EOF
[Unit]
Description=ggomtplayer: create ap0 virtual AP interface
Requires=sys-subsystem-net-devices-wlan0.device
After=sys-subsystem-net-devices-wlan0.device
Before=NetworkManager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c 'iw dev ap0 info >/dev/null 2>&1 || iw dev wlan0 interface add ap0 type __ap'
ExecStartPost=-/bin/sh -c 'iw dev wlan0 set power_save off'
# 테슬라용 주소를 Pi 자신의 주소로 (차가 이 주소로 인터넷 확인·ping 을 보낸다)
ExecStartPost=-/bin/sh -c 'ip addr replace $CAR_IP/32 dev lo'

[Install]
WantedBy=multi-user.target
EOF

  # 테슬라 인터넷 확인 응답
  # 차는 Wi-Fi 에 붙으면 30초마다 http://connman.vn.tesla.services/online/status.html 을 요청해
  # 인터넷이 있는지 확인하고, 실패하면 핫스팟을 버리고 LTE 로 돌아간다. 그래서 핫스팟 DNS 가
  # 이 이름을 CAR_IP 로 답하고, 방화벽이 CAR_IP 의 80·$PORT 번 요청을 플레이어로 돌리면,
  # 플레이어가 "online" 으로 응답한다. 차 브라우저도 http://CAR_IP 로 플레이어를 연다.
  # 차는 이어서 www.google.com 등 인기 사이트의 80번에 접속해 보고, 실패하면 약 30초 뒤
  # 핫스팟을 떠난다. 이 이름들도 CAR_IP 로 알려 주되, 플레이어는 DHCP 이름이 Tesla 로
  # 시작하는 기기(차)에만 답한다.
  # (휴대폰용 확인은 흉내 내지 않는다: 휴대폰이 인터넷이 있다고 믿으면 연결된 동안
  #  다른 앱의 인터넷이 끊긴다.)
  mkdir -p "$DNSMASQ_SHARED_DIR"
  cat > "$DNSMASQ_SHARED_DIR/ggomtplayer.conf" <<EOF
# ggomtplayer: 테슬라 인터넷 확인 주소를 Pi 로 (미국·한국 등 / 중국 본토 판매 차량)
address=/connman.vn.tesla.services/$CAR_IP
address=/connman.vn.cloud.tesla.cn/$CAR_IP
# 두 번째 확인: 차가 이 사이트들의 80번에 접속해 본다 (플레이어가 차에게만 답함)
address=/www.google.com/$CAR_IP
address=/www.microsoft.com/$CAR_IP
address=/www.apple.com/$CAR_IP
address=/www.tesla.com/$CAR_IP
address=/www.baidu.com/$CAR_IP
address=/www.baidu.cn/$CAR_IP
address=/www.qq.com/$CAR_IP
address=/www.tesla.cn/$CAR_IP
# 차가 어떤 주소를 찾는지 기록 (sudo journalctl -u NetworkManager | grep query)
log-queries
EOF
  ok "테슬라 인터넷 확인 응답 설정 (차에서 열 주소: http://$CAR_IP)"

  cat > /etc/ggomtplayer-firewall.nft <<EOF
table inet ggomtplayer
delete table inet ggomtplayer
table inet ggomtplayer {
    chain prerouting {
        type nat hook prerouting priority dstnat; policy accept;
        # 차가 8.8.8.8 같은 바깥 DNS 에 직접 물어도 Pi 의 DNS 가 답하게 (인터넷 확인 주소를 찾도록)
        iifname "ap0" udp dport 53 redirect to :53
        iifname "ap0" tcp dport 53 redirect to :53
        iifname "ap0" ip daddr $CAR_IP tcp dport { 80, $PORT } redirect to :$PORT
        # 차가 바깥 주소로 ping 을 보내도 Pi 가 대신 답하게
        iifname "ap0" icmp type echo-request dnat ip to $AP_IP
    }
    chain input {
        type filter hook input priority 0; policy accept;
        iifname "ap0" ct state established,related accept
        iifname "ap0" udp dport { 53, 67 } accept
        iifname "ap0" tcp dport { 53, $PORT } accept
        iifname "ap0" icmp type echo-request accept
        iifname "ap0" drop
    }
    chain forward {
        type filter hook forward priority 0; policy accept;
        iifname "ap0" drop
    }
}
EOF
  # 진단 기록용: 막힌 바깥 접속을 커널 로그에 (분당 30개까지). 커널이 log 를 못 써도
  # 방화벽 자체는 그대로 켜지도록 따로 불러온다.
  cat > /etc/ggomtplayer-firewall-log.nft <<EOF
insert rule inet ggomtplayer forward iifname "ap0" ct state new limit rate 30/minute burst 30 packets log prefix "ggomt-fwd " level info
insert rule inet ggomtplayer input iifname "ap0" ct state new tcp dport != { 53, $PORT } limit rate 30/minute burst 30 packets log prefix "ggomt-in " level info
EOF
  NFT=$(command -v nft)
  cat > /etc/systemd/system/ggomtplayer-firewall.service <<EOF
[Unit]
Description=ggomtplayer: firewall for the open hotspot
Before=NetworkManager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$NFT -f /etc/ggomtplayer-firewall.nft
ExecStartPost=-$NFT -f /etc/ggomtplayer-firewall-log.nft
ExecStop=$NFT delete table inet ggomtplayer

[Install]
WantedBy=multi-user.target
EOF
  nft -c -f /etc/ggomtplayer-firewall.nft || die "방화벽 규칙 검사에 실패했습니다."

  # 차량 진단 기록 (파일 관리 → 진단 기록)
  cat > /etc/systemd/system/ggomtplayer-netlog.service <<EOF
[Unit]
Description=ggomtplayer: hotspot diagnostic log for car tests
Requires=mutable.mount
After=mutable.mount NetworkManager.service

[Service]
Type=simple
EnvironmentFile=$ENV_FILE
ExecStart=/usr/bin/python3 $APP_DIR/netlog.py
Nice=10
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
  ok "부팅 시 ap0 생성, 방화벽·진단 기록 등록"
else
  step "7/7 핫스팟 (설정 안 함)"
  removed=0
  for u in ggomtplayer-ap0 ggomtplayer-firewall ggomtplayer-netlog; do
    if [ -f "/etc/systemd/system/$u.service" ]; then
      systemctl disable --now "$u.service" >/dev/null 2>&1 || true
      mv "/etc/systemd/system/$u.service" "$BK/"; removed=1
    fi
  done
  [ -f /etc/ggomtplayer-firewall.nft ] && { mv /etc/ggomtplayer-firewall.nft "$BK/"; removed=1; }
  [ -f /etc/ggomtplayer-firewall-log.nft ] && { mv /etc/ggomtplayer-firewall-log.nft "$BK/"; removed=1; }
  [ -f "$DNSMASQ_SHARED_DIR/ggomtplayer.conf" ] && { mv "$DNSMASQ_SHARED_DIR/ggomtplayer.conf" "$BK/"; removed=1; }
  [ -f "$NMDIR/ggomtplayer-ap.nmconnection" ] && { mv "$NMDIR/ggomtplayer-ap.nmconnection" "$BK/"; removed=1; }
  if [ "$removed" = 1 ]; then ok "이전 핫스팟 설정을 끄고 정리했습니다 (재부팅 후 적용)"; fi
fi

if [ -f "$SELF_DIR/uninstall.sh" ]; then install -m 755 "$SELF_DIR/uninstall.sh" "$APP_DIR/uninstall.sh"; fi

cat > "$APP_DIR/install.conf" <<EOF
HOTSPOT=$HOTSPOT
AP_SSID=$(printf '%q' "${AP_SSID:-}")
AP_IP=${AP_IP:-}
AP_CHANNEL=${AP_CHANNEL:-}
INSTALLED=$(date -Iseconds)
EOF

systemctl daemon-reload
UNITS="ggomtplayer.service ggomtplayer-convert.service"
[ "$HOTSPOT" = yes ] && UNITS="$UNITS ggomtplayer-ap0.service ggomtplayer-firewall.service ggomtplayer-netlog.service"
# shellcheck disable=SC2086
systemctl enable $UNITS >/dev/null 2>&1
systemctl restart ggomtplayer.service ggomtplayer-convert.service

# 동작 확인
code=000
for _ in $(seq 1 15); do
  code=$(python3 -c "import urllib.request
try: print(urllib.request.urlopen('http://127.0.0.1:$PORT/', timeout=3).status)
except Exception: print('000')")
  [ "$code" = 200 ] && break
  sleep 1
done
say
if [ "$code" = 200 ]; then ok "플레이어 응답 확인 (http://127.0.0.1:$PORT)"; else warn "플레이어가 아직 응답하지 않습니다. 확인: sudo journalctl -u ggomtplayer -n 30"; fi

say
say "${c_b}=================================================${c_0}"
say "${c_g}${c_b}  ggomtplayer 설치 완료${c_0}"
say "${c_b}=================================================${c_0}"
if [ -n "${HOME_NET:-}" ]; then say "  집에서 접속    : http://${HOME_NET%/*}:$PORT"; fi
if [ "$HOTSPOT" = yes ]; then
  say "  차에서 접속    : Wi-Fi '$AP_SSID' 연결 → http://$CAR_IP"
  say "  휴대폰 접속    : Wi-Fi '$AP_SSID' 연결 → http://$AP_IP:$PORT"
  say
  say "  ${c_y}핫스팟은 재부팅 후 켜집니다. 지금 재부팅하세요:  sudo reboot${c_0}"
else
  say
  say "  루트 파일시스템을 다시 읽기 전용으로 돌리려면 재부팅하세요:  sudo reboot"
fi
say "  이전 설정 백업 : $BK"
say "  삭제           : sudo $APP_DIR/uninstall.sh  (미디어는 남김)"
say
exit 0
