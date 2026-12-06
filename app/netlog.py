#!/usr/bin/env python3
"""ggomtplayer 차량 진단 기록

차에서 핫스팟에 무슨 일이 있었는지 전원이 꺼져도 남는 파일(/mutable)에 적는다.
TeslaUSB 는 시스템 로그를 메모리에만 두므로, 차에서 뽑으면 로그가 사라지기 때문이다.

적는 것
  - 핫스팟 기기가 찾은 이름(DNS 질문)과 DHCP (NetworkManager 의 dnsmasq)
  - 방화벽에 막힌 바깥 접속 (커널 로그의 "ggomt-fwd" 줄)
  - wlan0(집 Wi-Fi)·ap0(핫스팟) 상태 변화
  - 핫스팟에 기기가 붙고 떨어진 것 (iw event)
  - 1분마다 접속 기기 수·신호, 집 Wi-Fi 상태
인터넷 확인 응답·브라우저 접속은 플레이어(media-server.py)가 같은 파일에 적는다.

파일: /mutable/ggomtplayer/state/netlog.txt (1MB 가 넘으면 netlog.1.txt 로 넘기고 새로 시작)
"""
import json
import os
import re
import subprocess
import threading
import time

STATE_FILE = os.environ.get("GGOMT_STATE_FILE", "/mutable/ggomtplayer/state/selection.json")
LOG = os.environ.get("GGOMT_NETLOG_FILE", os.path.join(os.path.dirname(STATE_FILE), "netlog.txt"))
MAX_BYTES = 1_000_000
REPEAT_SEC = 60          # 같은 내용은 60초에 한 번만 적는다

_lock = threading.Lock()
_last_seen = {}


def uptime():
    try:
        with open("/proc/uptime") as f:
            return int(float(f.read().split()[0]))
    except Exception:
        return -1


def write(src, msg, dedupe=True):
    msg = " ".join(str(msg).split())[:300]
    now = time.monotonic()
    with _lock:
        if dedupe:
            key = (src, msg)
            if now - _last_seen.get(key, -1e9) < REPEAT_SEC:
                return
            _last_seen[key] = now
            if len(_last_seen) > 5000:
                _last_seen.clear()
        # Pi 에는 시계 전지가 없어 차에서는 시각이 틀릴 수 있다: 켜진 지 몇 초인지도 적는다
        line = "%s 부팅+%ss [%s] %s\n" % (time.strftime("%m-%d %H:%M:%S"), uptime(), src, msg)
        try:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            try:
                if os.path.getsize(LOG) > MAX_BYTES:
                    os.replace(LOG, re.sub(r"\.txt$", "", LOG) + ".1.txt")
            except FileNotFoundError:
                pass
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass


FWD_RE = re.compile(r"\b(SRC|DST|PROTO|SPT|DPT|TYPE)=(\S+)")


def journal_line(entry):
    msg = entry.get("MESSAGE")
    if isinstance(msg, list):          # 바이트로 온 경우
        try:
            msg = bytes(msg).decode("utf-8", "replace")
        except Exception:
            return
    if not isinstance(msg, str):
        return
    ident = entry.get("SYSLOG_IDENTIFIER", "")

    if "ggomt-fwd" in msg or "ggomt-in" in msg:
        f = dict(FWD_RE.findall(msg))
        dst = f.get("DST", "?")
        if "DPT" in f:
            dst += ":" + f["DPT"]
        write("막힘", "%s %s → %s" % (f.get("PROTO", "?"), f.get("SRC", "?"), dst))
        return

    if ident.startswith("dnsmasq"):
        # dnsmasq 줄 앞에 "1234 192.168.0.5/53045 " 같은 번호가 붙을 수 있다
        body = re.sub(r"^\d+\s+\S+/\d+\s+", "", msg)
        if body.startswith("DHCP"):
            write("DHCP", body)
        elif body.startswith(("query[", "config ", "reply ", "forwarded ")):
            write("DNS", body)
        return

    if ident == "NetworkManager":
        if ("(wlan0)" in msg or "(ap0)" in msg) and ("state change" in msg or "Activation" in msg):
            # 예: device (wlan0): state change: disconnected -> prepare (reason ...)
            write("NM", re.sub(r"^<\w+>\s*\[[\d.]+\]\s*", "", msg))


def follow_journal():
    cmd = ["journalctl", "-f", "-n", "0", "-o", "json",
           "_TRANSPORT=kernel", "+", "SYSLOG_IDENTIFIER=dnsmasq", "+",
           "SYSLOG_IDENTIFIER=dnsmasq-dhcp", "+", "SYSLOG_IDENTIFIER=NetworkManager"]
    while True:
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 text=True, encoding="utf-8", errors="replace")
            for raw in p.stdout:
                try:
                    journal_line(json.loads(raw))
                except Exception:
                    pass
            p.wait()
        except Exception as e:
            write("기록", "journalctl 실패: %s" % e)
        time.sleep(5)


def follow_iw():
    while True:
        try:
            p = subprocess.Popen(["iw", "event", "-t"], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, errors="replace")
            for raw in p.stdout:
                if "ap0" in raw or "wlan0" in raw:
                    # 1733400000.123456: ap0: new station aa:bb:...
                    write("무선", re.sub(r"^\d+\.\d+:\s*", "", raw.strip()), dedupe=False)
            p.wait()
        except Exception as e:
            write("기록", "iw event 실패: %s" % e)
        time.sleep(5)


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return ""


def periodic():
    while True:
        stations = []
        cur = None
        for line in run(["iw", "dev", "ap0", "station", "dump"]).splitlines():
            line = line.strip()
            if line.startswith("Station "):
                cur = {"mac": line.split()[1]}
                stations.append(cur)
            elif cur is not None and line.startswith("signal:"):
                cur["signal"] = line.split(":", 1)[1].split()[0]
            elif cur is not None and line.startswith("connected time:"):
                cur["time"] = line.split(":", 1)[1].strip()
        devs = []
        for line in run(["nmcli", "-t", "-f", "DEVICE,STATE,CONNECTION", "device"]).splitlines():
            if line.startswith(("wlan0:", "ap0:")):
                devs.append(line)
        st = ", ".join("%s(신호 %s, %s)" % (s["mac"], s.get("signal", "?"), s.get("time", "?"))
                       for s in stations) or "없음"
        write("상태", "핫스팟 접속 기기: %s | %s" % (st, " ".join(devs)), dedupe=False)
        time.sleep(60)


def main():
    write("기록", "=== 진단 기록 시작 ===", dedupe=False)
    for fn in (follow_journal, follow_iw):
        threading.Thread(target=fn, daemon=True).start()
    periodic()


if __name__ == "__main__":
    main()
