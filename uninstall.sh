#!/bin/bash
# =====================================================================
#  ggomtplayer uninstaller
#  https://github.com/ggomcode/ggomtplayer
#
#  사용법:
#    sudo /mutable/ggomtplayer/uninstall.sh            # 프로그램·핫스팟 제거, 미디어(MV/mp3)는 남김
#    sudo /mutable/ggomtplayer/uninstall.sh --purge    # 미디어와 FFmpeg 까지 모두 삭제
# =====================================================================
set -euo pipefail

APP_DIR=/mutable/ggomtplayer
DATA_DIR=/backingfiles/ggomtplayer
NMDIR=/etc/NetworkManager/system-connections
PURGE=0; ASSUME_YES=0
for a in "$@"; do
  case "$a" in
    --purge) PURGE=1 ;;
    -y|--yes) ASSUME_YES=1 ;;
    *) echo "알 수 없는 옵션: $a"; exit 1 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "sudo 로 실행하세요."; exit 1; }

echo "ggomtplayer 를 제거합니다."
echo "  - 플레이어·변환기 서비스, 핫스팟, 방화벽 제거"
if [ "$PURGE" = 1 ]; then
  echo "  - [--purge] 미디어 폴더와 FFmpeg 도 삭제: $DATA_DIR"
else
  echo "  - 미디어(MV/mp3)는 남깁니다: $DATA_DIR/library"
fi
if [ "$ASSUME_YES" != 1 ]; then
  read -r -p "계속할까요? (yes 입력): " ans </dev/tty || true
  [ "$ans" = yes ] || { echo "취소했습니다."; exit 1; }
fi

[ -x /root/bin/remountfs_rw ] && /root/bin/remountfs_rw >/dev/null

for u in ggomtplayer ggomtplayer-convert ggomtplayer-netlog ggomtplayer-ap0 ggomtplayer-firewall; do
  systemctl disable --now "$u.service" >/dev/null 2>&1 || true
  rm -f "/etc/systemd/system/$u.service"
done
nft delete table inet ggomtplayer 2>/dev/null || true
rm -f /etc/ggomtplayer-firewall.nft /etc/ggomtplayer-firewall-log.nft "$NMDIR/ggomtplayer-ap.nmconnection" \
      /etc/NetworkManager/dnsmasq-shared.d/ggomtplayer.conf
ip addr del 203.0.113.80/32 dev lo 2>/dev/null || true
systemctl daemon-reload

# 프로그램 파일 (체크 상태는 남김, --purge 면 전부)
if [ -d "$APP_DIR" ]; then
  if [ "$PURGE" = 1 ]; then
    rm -rf "$APP_DIR"
  else
    find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name state ! -name logs -exec rm -rf {} +
  fi
fi
if [ "$PURGE" = 1 ] && [ -d "$DATA_DIR" ]; then
  rm -rf "$DATA_DIR"
fi

echo
echo "제거 완료. 재부팅하면 핫스팟이 꺼지고 루트가 다시 읽기 전용이 됩니다:  sudo reboot"
[ "$PURGE" = 1 ] || echo "남은 미디어: $DATA_DIR/library  (다시 설치하면 그대로 사용됩니다)"
