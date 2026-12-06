import os, json, urllib.parse, uuid, shutil, re, html
import hashlib, hmac, secrets, threading, time, subprocess, shlex
from http.server import ThreadingHTTPServer as HTTPServer, SimpleHTTPRequestHandler

# ggomtplayer - web media player for TeslaUSB (https://github.com/ggomcode/ggomtplayer)
# 경로와 포트는 환경 변수로 바꿀 수 있습니다 (설치 스크립트가 /mutable/ggomtplayer/ggomtplayer.env 에 기록).
LIBRARY_DIR = os.environ.get("GGOMT_LIBRARY_DIR", "/backingfiles/ggomtplayer/library")
MV_DIR = os.path.join(LIBRARY_DIR, "MV")
MP3_DIR = os.path.join(LIBRARY_DIR, "mp3")
VIDEO_DIR = MP3_DIR
STATE_FILE = os.environ.get("GGOMT_STATE_FILE", "/mutable/ggomtplayer/state/selection.json")
PORT = int(os.environ.get("GGOMT_PORT", "8080"))
AUDIO_EXTS = (".mp3", ".flac", ".wav", ".m4a", ".ogg")
VIDEO_EXTS = (".mp4", ".webm")
ALL_EXTS = AUDIO_EXTS + VIDEO_EXTS

def load_sel():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"unchecked": []}

def save_sel(data):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------
# 차량 진단 기록
#  - 차에서 핫스팟에 무슨 일이 있었는지 전원이 꺼져도 남는 파일에 적는다.
#    (TeslaUSB 는 시스템 로그를 메모리에만 두어 차에서 뽑으면 사라진다)
#  - 네트워크 쪽은 netlog.py(ggomtplayer-netlog 서비스)가, 인터넷 확인 응답과
#    브라우저 접속은 여기서 같은 파일에 적는다. 파일 관리 → 진단 기록 에서 본다.
# ---------------------------------------------------------------------
NETLOG_FILE = os.environ.get(
    "GGOMT_NETLOG_FILE", os.path.join(os.path.dirname(STATE_FILE), "netlog.txt")
)
NETLOG_OLD = re.sub(r"\.txt$", "", NETLOG_FILE) + ".1.txt"
NETLOG_MAX = 1_000_000
_netlog_lock = threading.Lock()


def _uptime():
    try:
        with open("/proc/uptime") as f:
            return int(float(f.read().split()[0]))
    except Exception:
        return -1


def netlog(src, msg):
    msg = " ".join(str(msg).split())[:300]
    line = "%s 부팅+%ss [%s] %s\n" % (time.strftime("%m-%d %H:%M:%S"), _uptime(), src, msg)
    with _netlog_lock:
        try:
            os.makedirs(os.path.dirname(NETLOG_FILE), exist_ok=True)
            try:
                if os.path.getsize(NETLOG_FILE) > NETLOG_MAX:
                    os.replace(NETLOG_FILE, NETLOG_OLD)
            except FileNotFoundError:
                pass
            with open(NETLOG_FILE, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass


def read_netlog(limit=300_000):
    """최근 기록 (이전 파일 + 지금 파일의 끝부분)"""
    data = b""
    for p in (NETLOG_OLD, NETLOG_FILE):
        try:
            with open(p, "rb") as f:
                data += f.read()
        except FileNotFoundError:
            pass
    if len(data) > limit:
        data = data[-limit:]
        data = data[data.find(b"\n") + 1:]
    return data.decode("utf-8", "replace")


# ---------------------------------------------------------------------
# 테슬라의 두 번째 인터넷 확인
#  차는 connman 확인을 통과한 뒤 www.google.com·www.microsoft.com·www.apple.com·
#  www.tesla.com 의 80번에 접속해 보고, 실패하면 약 30초 뒤 핫스팟을 떠난다
#  (2026-12 진단 기록). 핫스팟 DNS 가 이 이름들을 Pi 로 알려 주고 여기서 답한다.
#  중국 본토 판매 차량용 이름(baidu·qq·tesla.cn)도 같다 (DashPlay 참고).
#  휴대폰의 인터넷 확인도 이 이름들을 쓸 수 있으므로, DHCP 이름이 Tesla 로 시작하는
#  기기(차)에만 답한다.
# ---------------------------------------------------------------------
PROBE_HOSTS = {
    "www.google.com", "www.microsoft.com", "www.apple.com", "www.tesla.com",
    "www.baidu.com", "www.baidu.cn", "www.qq.com", "www.tesla.cn",
}
# 휴대폰·PC 운영체제의 인터넷 확인 주소: 누구인지 모르면 답하지 않는다
OS_PROBE_PATHS = {
    "/generate_204", "/gen_204", "/library/test/success.html", "/hotspot-detect.html",
    "/connecttest.txt", "/ncsi.txt", "/success.txt", "/canonical.html",
}
LEASES_GLOB = os.environ.get("GGOMT_LEASES", "/var/lib/NetworkManager/dnsmasq-*.leases")


def is_tesla_client(ip):
    """핫스팟 DHCP 임대 기록으로 차인지 판단. True/False, 임대 파일이 없으면 None."""
    import glob
    files = glob.glob(LEASES_GLOB)
    if not files:
        return None
    for p in files:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    # 만료시각 MAC IP 이름 클라이언트ID
                    parts = line.split()
                    if len(parts) >= 4 and parts[2] == ip:
                        return parts[3].lower().startswith("tesla")
        except OSError:
            pass
    return False


def clear_netlog():
    with _netlog_lock:
        for p in (NETLOG_OLD, NETLOG_FILE):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------------
# 파일 관리 PIN
#  - 핫스팟은 비밀번호가 없으므로, 업로드·삭제 등 파일 관리는 PIN 을 확인한
#    접속(토큰)만 허용한다. 재생은 PIN 없이 된다.
#  - PIN 은 PBKDF2 해시로 PIN_FILE 에 저장. 파일이 없으면 기본 PIN(123456).
#  - PIN 을 잊으면 PIN_FILE 을 지우면 기본 PIN 으로 돌아간다.
# ---------------------------------------------------------------------
PIN_FILE = os.environ.get(
    "GGOMT_PIN_FILE", os.path.join(os.path.dirname(STATE_FILE), "pin.json")
)
DEFAULT_PIN = "123456"
PIN_RE = re.compile(r"^[0-9]{6}$")
PIN_ITERATIONS = 100000
SESSION_TTL = 12 * 3600          # PIN 확인 후 12시간 유지
PIN_FREE_FAILS = 5               # 이 횟수까지는 바로 다시 시도 가능
PIN_LOCK_BASE = 30               # 그 뒤로 30초, 60초, 120초 ... 잠금
PIN_LOCK_MAX = 3600              # 최대 1시간

_pin_lock = threading.Lock()
_pin_fail = {"count": 0, "until": 0.0}
_sessions = {}


def _load_pin_record():
    try:
        with open(PIN_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except Exception:
        # 손상된 파일: 기본 PIN 으로 돌아가지 않도록 '아무 PIN 도 맞지 않음' 으로 처리
        return {"broken": True}


def pin_is_default():
    return _load_pin_record() is None


def _pin_matches(pin):
    record = _load_pin_record()
    if record is None:
        return hmac.compare_digest(pin, DEFAULT_PIN)
    try:
        salt = bytes.fromhex(record["salt"])
        iterations = int(record.get("iterations", PIN_ITERATIONS))
        expected = record["hash"]
    except Exception:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations).hex()
    return hmac.compare_digest(calc, expected)


def save_pin(pin):
    salt = secrets.token_bytes(16)
    record = {
        "salt": salt.hex(),
        "iterations": PIN_ITERATIONS,
        "hash": hashlib.pbkdf2_hmac(
            "sha256", pin.encode("utf-8"), salt, PIN_ITERATIONS
        ).hex(),
    }
    os.makedirs(os.path.dirname(PIN_FILE), exist_ok=True)
    tmp = PIN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(record, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, PIN_FILE)


def verify_pin(pin):
    """(맞음, 잠금 남은 초) 를 돌려준다. 틀린 횟수가 쌓이면 잠근다."""
    with _pin_lock:
        now = time.monotonic()
        if _pin_fail["until"] > now:
            return False, int(_pin_fail["until"] - now) + 1
        ok = isinstance(pin, str) and bool(PIN_RE.match(pin)) and _pin_matches(pin)
        if ok:
            _pin_fail["count"] = 0
            _pin_fail["until"] = 0.0
            return True, 0
        _pin_fail["count"] += 1
        over = _pin_fail["count"] - PIN_FREE_FAILS
        if over >= 0:
            delay = min(PIN_LOCK_BASE * (2 ** over), PIN_LOCK_MAX)
            _pin_fail["until"] = now + delay
            return False, delay
        return False, 0


def new_session():
    token = secrets.token_urlsafe(32)
    with _pin_lock:
        now = time.monotonic()
        for t in [t for t, exp in _sessions.items() if exp <= now]:
            del _sessions[t]
        _sessions[token] = now + SESSION_TTL
    return token


def session_valid(token):
    if not token:
        return False
    with _pin_lock:
        exp = _sessions.get(token)
        return bool(exp and exp > time.monotonic())


def clear_sessions():
    with _pin_lock:
        _sessions.clear()


def media_base(root):
    if root == "MV":
        return os.path.realpath(MV_DIR)
    if root == "mp3":
        return os.path.realpath(MP3_DIR)
    raise ValueError("잘못된 미디어 폴더입니다.")

def safe_media_dir(root, rel=""):
    base = media_base(root)
    rel = rel.replace("\\", "/").strip("/")
    parts = rel.split("/") if rel else []

    if any(x in ("", ".", "..") for x in parts):
        raise ValueError("잘못된 폴더 경로입니다.")

    target = os.path.join(base, *parts)
    real = os.path.realpath(target)

    if os.path.commonpath([base, real]) != base:
        raise ValueError("허용되지 않은 폴더 경로입니다.")

    current = base
    for part in parts:
        current = os.path.join(current, part)
        if os.path.islink(current):
            raise ValueError("심볼릭 링크는 접근할 수 없습니다.")

    return real

def get_dir_contents(root, rel_dir=""):
    target_dir = safe_media_dir(root, rel_dir)
    base = media_base(root)
    rel_dir = os.path.relpath(target_dir, base)
    if rel_dir == ".":
        rel_dir = ""
    rel_dir = rel_dir.replace("\\", "/")

    allowed = VIDEO_EXTS if root == "MV" else AUDIO_EXTS
    folders, files = [], []

    if os.path.isdir(target_dir):
        for entry in sorted(os.listdir(target_dir)):
            if entry.startswith("."):
                continue
            full = os.path.join(target_dir, entry)
            if os.path.islink(full):
                continue
            if os.path.isdir(full):
                folders.append(entry)
            elif os.path.isfile(full) and entry.lower().endswith(allowed):
                files.append(entry)

    return rel_dir, folders, files

def get_recursive_files(root, rel_dir=""):
    target_dir = safe_media_dir(root, rel_dir)
    base = media_base(root)
    allowed = VIDEO_EXTS if root == "MV" else AUDIO_EXTS
    result = []

    if os.path.isdir(target_dir):
        for current, dirs, files in os.walk(target_dir, followlinks=False):
            dirs[:] = sorted(
                d for d in dirs
                if not d.startswith(".")
                and not os.path.islink(os.path.join(current, d))
            )
            for name in sorted(files):
                if name.startswith("."):
                    continue
                full = os.path.join(current, name)
                if os.path.islink(full) or not os.path.isfile(full):
                    continue
                if name.lower().endswith(allowed):
                    rel = os.path.relpath(full, target_dir)
                    result.append(rel.replace("\\", "/"))

    return result


# ---------------------------------------------------------------------
# 블랙박스(TeslaCam) 보기
#  - 차가 쓰고 있는 cam_disk.bin 은 직접 읽지 않는다. TeslaUSB 가 약 1시간마다
#    읽기 전용 스냅샷을 만들고 /mutable/TeslaCam 에 링크로 보여 주므로, 그 링크만
#    따라가서 읽는다 (링크 대상은 스냅샷 폴더 안이어야 한다).
#  - 블랙박스 영상은 개인 정보라 PIN 확인(세션)이 있어야 볼 수 있다.
# ---------------------------------------------------------------------
TESLACAM_DIR = os.environ.get("GGOMT_TESLACAM_DIR", "/mutable/TeslaCam")
TESLACAM_LINK_ROOTS = [
    p for p in os.environ.get(
        "GGOMT_TESLACAM_LINK_ROOTS", "/tmp/snapshots:/backingfiles/snapshots"
    ).split(":") if p
]
DASHCAM_CATEGORIES = [
    ("RecentClips", "최근 녹화"),
    ("SavedClips", "저장한 영상"),
    ("SentryClips", "센트리 모드"),
]
DASHCAM_FILE_EXTS = (".mp4", ".png")
CLIP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})-([a-z_]+)\.mp4$")
CAMERA_ORDER = ["front", "back", "left_repeater", "right_repeater", "left_pillar", "right_pillar"]


def _dashcam_roots():
    return [os.path.realpath(TESLACAM_DIR)] + [os.path.realpath(p) for p in TESLACAM_LINK_ROOTS]


def _in_dashcam_roots(real):
    for root in _dashcam_roots():
        try:
            if os.path.commonpath([root, real]) == root:
                return True
        except ValueError:
            pass
    return False


def safe_dashcam_path(rel):
    """TESLACAM_DIR 기준 상대 경로 → 실제 경로. 링크는 스냅샷 폴더 안으로만 허용."""
    rel = rel.replace("\\", "/").strip("/")
    parts = rel.split("/") if rel else []
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError("잘못된 경로입니다.")
    real = os.path.realpath(os.path.join(TESLACAM_DIR, *parts))
    if _in_dashcam_roots(real):
        return real
    raise ValueError("허용되지 않은 경로입니다.")


def _stamp_to_iso(stamp):
    d, t = stamp.split("_")
    return d + "T" + t.replace("-", ":")


def _clip_names(dirpath):
    """폴더 안의 블랙박스 영상(끊어진 링크 제외) 이름 목록."""
    try:
        names = os.listdir(dirpath)
    except OSError:
        return []
    result = []
    for n in names:
        full = os.path.join(dirpath, n)
        if (CLIP_RE.match(n) and os.path.isfile(full)
                and _in_dashcam_roots(os.path.realpath(full))):
            result.append(n)
    return result


def _read_event_json(dirpath):
    try:
        path = os.path.join(dirpath, "event.json")
        if not os.path.isfile(path) or os.path.getsize(path) > 65536:
            return {}
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return {k: str(data[k]) for k in ("timestamp", "reason", "city", "camera") if k in data}
    except Exception:
        return {}


def _event_summary(rel, dirpath, label=""):
    stamps = sorted({CLIP_RE.match(n).group(1) for n in _clip_names(dirpath)})
    if not stamps:
        return None
    info = _read_event_json(dirpath)
    return {
        "id": rel,
        "name": label or os.path.basename(rel),
        "start": _stamp_to_iso(stamps[0]),
        "end": _stamp_to_iso(stamps[-1]),
        "segments": len(stamps),
        "time": info.get("timestamp") or _stamp_to_iso(stamps[-1]),
        "reason": info.get("reason", ""),
        "city": info.get("city", ""),
        "thumb": os.path.isfile(os.path.join(dirpath, "thumb.png")),
    }


def list_dashcam_events():
    base = TESLACAM_DIR
    if not os.path.isdir(base):
        return {"available": False, "categories": []}
    labels = dict(DASHCAM_CATEGORIES)
    names = [n for n in sorted(os.listdir(base)) if not n.startswith(".")]
    order = [c for c, _ in DASHCAM_CATEGORIES if c in names] + [n for n in names if n not in labels]
    categories = []
    for cat in order:
        cat_dir = os.path.join(base, cat)
        if not os.path.isdir(cat_dir):
            continue
        events = []
        # 영상이 카테고리 폴더 바로 아래에 있는 경우 (예전 RecentClips 방식)
        ev = _event_summary(cat, cat_dir, labels.get(cat, cat))
        if ev:
            events.append(ev)
        # 이벤트·날짜 폴더
        for sub in os.listdir(cat_dir):
            sub_dir = os.path.join(cat_dir, sub)
            if sub.startswith(".") or not os.path.isdir(sub_dir):
                continue
            ev = _event_summary(cat + "/" + sub, sub_dir)
            if ev:
                events.append(ev)
        events.sort(key=lambda e: e["time"], reverse=True)
        categories.append({"name": cat, "label": labels.get(cat, cat), "events": events})
    return {"available": True, "categories": categories}


def dashcam_event_detail(rel):
    parts = rel.replace("\\", "/").strip("/").split("/")
    if not (1 <= len(parts) <= 2):
        raise ValueError("잘못된 이벤트입니다.")
    path = safe_dashcam_path(rel)
    if not os.path.isdir(path):
        raise FileNotFoundError("이벤트를 찾을 수 없습니다. 스냅샷이 정리되었을 수 있습니다.")
    rel = "/".join(parts)
    segs = {}
    for name in _clip_names(path):
        m = CLIP_RE.match(name)
        segs.setdefault(m.group(1), {})[m.group(2)] = rel + "/" + name
    found = {cam for cams in segs.values() for cam in cams}
    cameras = [c for c in CAMERA_ORDER if c in found] + sorted(found - set(CAMERA_ORDER))
    info = _read_event_json(path)
    return {
        "id": rel,
        "cameras": cameras,
        "segments": [{"start": _stamp_to_iso(s), "cams": segs[s]} for s in sorted(segs)],
        "event": info,
        "thumb": os.path.isfile(os.path.join(path, "thumb.png")),
    }

# ---------------------------------------------------------------------
# 집 Wi-Fi 바꾸기 (파일 관리 화면, PIN 필요)
#  - 이사·공유기 교체로 집 Wi-Fi 가 바뀌면 SSH 로 들어갈 길이 없어진다 (핫스팟은 SSH 차단).
#    그래서 휴대폰을 핫스팟에 연결해 파일 관리 화면에서 바꿀 수 있게 한다.
#  - Pi 의 Wi-Fi 칩은 하나라서 핫스팟 채널 = 집 Wi-Fi 채널이어야 한다.
#    새 Wi-Fi 를 검색해 찾은 채널로 핫스팟 채널도 바꾸고, 재시작해 적용한다.
#  - 루트가 읽기 전용이므로 저장 전에 TeslaUSB 의 remountfs_rw 를 실행한다 (재부팅하면 다시 잠김).
# ---------------------------------------------------------------------
NMCLI = shlex.split(os.environ.get("GGOMT_NMCLI", "nmcli"))
REMOUNT_RW = os.environ.get("GGOMT_REMOUNT_RW", "/root/bin/remountfs_rw")
REBOOT_CMD = shlex.split(os.environ.get("GGOMT_REBOOT_CMD", "systemctl reboot"))
AP_PROFILE_ID = os.environ.get("GGOMT_AP_PROFILE", "ggomtplayer AP")
HOME_PROFILE_ID = "ggomtplayer home"
WIFI_IFACE = "wlan0"
_wifi_lock = threading.Lock()


def _nm(*args, timeout=30):
    r = subprocess.run(NMCLI + list(args), capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "nmcli 오류").strip())
    return r.stdout


def _split_terse(line):
    """nmcli -t 출력 한 줄을 나눈다 (값 안의 ':' 는 '\\:' 로 이스케이프되어 있다)."""
    out, cur, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur)
    return out


def _ap_ssid():
    try:
        return _nm("-g", "802-11-wireless.ssid", "connection", "show", AP_PROFILE_ID).strip()
    except Exception:
        return ""


def wifi_status():
    st = {"connected": "", "channel": None, "address": "", "saved": [],
          "ap_ssid": _ap_ssid(), "ap_channel": None}
    try:
        for line in _nm("-t", "-f", "ACTIVE,SSID,CHAN", "device", "wifi", "list",
                        "ifname", WIFI_IFACE, "--rescan", "no").splitlines():
            f = _split_terse(line)
            if len(f) >= 3 and f[0] == "yes":
                st["connected"] = f[1]
                st["channel"] = int(f[2]) if f[2].isdigit() else None
                break
    except Exception:
        pass
    try:
        st["address"] = _nm("-g", "IP4.ADDRESS", "device", "show", WIFI_IFACE).strip().split("|")[0].split("/")[0]
    except Exception:
        pass
    try:
        for line in _nm("-t", "-f", "NAME,TYPE", "connection", "show").splitlines():
            f = _split_terse(line)
            if len(f) >= 2 and f[1] == "802-11-wireless" and f[0] != AP_PROFILE_ID:
                try:
                    ssid = _nm("-g", "802-11-wireless.ssid", "connection", "show", f[0]).strip()
                except Exception:
                    ssid = ""
                st["saved"].append(ssid or f[0])
    except Exception:
        pass
    try:
        ch = _nm("-g", "802-11-wireless.channel", "connection", "show", AP_PROFILE_ID).strip()
        st["ap_channel"] = int(ch) if ch.isdigit() and int(ch) > 0 else None
    except Exception:
        pass
    return st


def wifi_scan():
    """주변 2.4GHz Wi-Fi 목록 (SSID 별로 가장 강한 것 하나, 신호 순)."""
    try:
        out = _nm("-t", "-f", "SSID,CHAN,SIGNAL,SECURITY", "device", "wifi", "list",
                  "ifname", WIFI_IFACE, "--rescan", "yes", timeout=40)
    except Exception:
        # 핫스팟이 켜져 있으면 새로 검색을 거절할 때가 있다: 최근 결과라도 쓴다
        out = _nm("-t", "-f", "SSID,CHAN,SIGNAL,SECURITY", "device", "wifi", "list",
                  "ifname", WIFI_IFACE, "--rescan", "no")
    ap = _ap_ssid()
    best = {}
    for line in out.splitlines():
        f = _split_terse(line)
        if len(f) < 4 or not f[0] or f[0] == ap:
            continue
        if not f[1].isdigit() or not (1 <= int(f[1]) <= 14):
            continue  # 5GHz 는 Pi Zero 2 W 가 쓸 수 없다
        sig = int(f[2]) if f[2].isdigit() else 0
        if f[0] not in best or sig > best[f[0]]["signal"]:
            best[f[0]] = {"ssid": f[0], "channel": int(f[1]), "signal": sig,
                          "secured": bool(f[3].strip() and f[3].strip() != "--")}
    return sorted(best.values(), key=lambda n: -n["signal"])


def validate_wifi_input(ssid, password, channel):
    if not isinstance(ssid, str) or not (1 <= len(ssid.encode("utf-8")) <= 32):
        raise ValueError("Wi-Fi 이름은 1~32바이트여야 합니다.")
    if any(ord(c) < 32 for c in ssid):
        raise ValueError("Wi-Fi 이름에 쓸 수 없는 문자가 있습니다.")
    if not isinstance(password, str):
        raise ValueError("비밀번호가 올바르지 않습니다.")
    if password and not (8 <= len(password) <= 63 or re.fullmatch(r"[0-9a-fA-F]{64}", password)):
        raise ValueError("Wi-Fi 비밀번호는 8~63자입니다 (비밀번호 없는 Wi-Fi 는 비워 두세요).")
    if channel is not None and (not isinstance(channel, int) or not (1 <= channel <= 13)):
        raise ValueError("채널은 1~13 이어야 합니다.")


def apply_home_wifi(ssid, password, channel):
    """새 집 Wi-Fi 저장, 기존 집 Wi-Fi 삭제, 핫스팟 채널 맞추기. 재부팅은 호출한 쪽에서."""
    validate_wifi_input(ssid, password, channel)
    with _wifi_lock:
        if REMOUNT_RW and os.path.exists(REMOUNT_RW):
            subprocess.run([REMOUNT_RW], capture_output=True, timeout=30)
        old = []
        for line in _nm("-t", "-f", "NAME,UUID,TYPE", "connection", "show").splitlines():
            f = _split_terse(line)
            if len(f) >= 3 and f[2] == "802-11-wireless" and f[0] != AP_PROFILE_ID:
                old.append(f[1])
        tmp_name = HOME_PROFILE_ID + " new"
        args = ["connection", "add", "type", "wifi", "ifname", WIFI_IFACE,
                "con-name", tmp_name, "ssid", ssid,
                "connection.autoconnect", "yes",
                "connection.autoconnect-priority", "10",
                "802-11-wireless.powersave", "2"]
        if password:
            args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password]
        _nm(*args)
        # 새 프로필을 만든 뒤에 예전 것을 지운다 (만들다 실패하면 예전 것이 남도록)
        for uuid_ in old:
            try:
                _nm("connection", "delete", "uuid", uuid_)
            except Exception:
                pass
        _nm("connection", "modify", tmp_name, "connection.id", HOME_PROFILE_ID)
        ap_changed = False
        if channel:
            try:
                _nm("connection", "modify", AP_PROFILE_ID, "802-11-wireless.channel", str(channel))
                ap_changed = True
            except Exception:
                pass  # 핫스팟 없이 설치한 경우
        return {"ok": True, "ssid": ssid, "channel": channel, "ap_channel_changed": ap_changed}


def reboot_soon(delay=3):
    def run():
        time.sleep(delay)
        subprocess.run(REBOOT_CMD, capture_output=True)
    threading.Thread(target=run, daemon=True).start()


HTML_TEMPLATE = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>ggomtplayer</title><style>
:root{
  --bg:#000000;
  --surface:#141416;
  --btn:#222225;
  --btn-hover:#2c2c30;
  --border:#2e2e32;
  --tesla-blue:#3e6ae1;
  --text-primary:#f4f4f5;
  --text-secondary:#8e8e93;
  --text-muted:#5c5c61;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;margin:0;padding:0}
html,body{
  height:100%;
  height:100dvh;
  max-height:100dvh;
}
body{
  background:var(--bg);
  color:var(--text-primary);
  font-family:"Gotham SSm",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  display:flex;
  flex-direction:column;
  overflow:hidden;
  letter-spacing:-0.01em;
}
header{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:8px;
  background:var(--surface);
  padding:10px 14px;
  border-bottom:1px solid var(--border);
  flex-shrink:0;
}
.group{
  display:flex;
  align-items:center;
  gap:6px;
}
.ctrl{
  height:42px;
  padding:0 13px;
  background:var(--btn);
  color:var(--text-primary);
  border:1px solid transparent;
  border-radius:8px;
  font-size:13px;
  font-weight:500;
  cursor:pointer;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:6px;
  white-space:nowrap;
  transition:background .15s ease, color .15s ease, border-color .15s ease;
  user-select:none;
}
.ctrl:hover{background:var(--btn-hover)}
.ctrl:active{opacity:0.8}
.ctrl.active{
  background:var(--tesla-blue);
  color:#ffffff;
}
.ctrl.off{
  color:var(--text-secondary);
}
.ctrl svg{
  width:16px;
  height:16px;
  stroke:currentColor;
  fill:none;
  stroke-width:1.8;
  stroke-linecap:round;
  stroke-linejoin:round;
  flex-shrink:0;
}
.rep-box{
  position:relative;
  width:18px;
  height:18px;
  display:inline-flex;
  align-items:center;
  justify-content:center;
}
.rep-box svg{width:18px;height:18px}
.rep-one{
  position:absolute;
  top:50%;
  left:50%;
  transform:translate(-50%,-50%);
  font-size:9px;
  font-weight:800;
  color:currentColor;
  display:none;
  line-height:1;
}
.ctrl.one .rep-one{display:block}
.chk-ctrl input{
  appearance:none;
  -webkit-appearance:none;
  width:15px;
  height:15px;
  border:1.5px solid var(--text-secondary);
  border-radius:4px;
  background:transparent;
  display:inline-grid;
  place-content:center;
  cursor:pointer;
  flex-shrink:0;
}
.chk-ctrl input::before{
  content:"";
  width:9px;
  height:9px;
  transform:scale(0);
  background:#ffffff;
  clip-path:polygon(14% 44%,0 65%,50% 100%,100% 16%,80% 0%,43% 62%);
  transition:transform .12s ease;
}
.chk-ctrl input:checked{
  background:var(--tesla-blue);
  border-color:var(--tesla-blue);
}
.chk-ctrl input:checked::before{transform:scale(1)}
.chk-ctrl.checked{
  border-color:rgba(62,106,225,0.6);
  color:#ffffff;
}
.track-pill{
  flex:1;
  min-width:120px;
  max-width:380px;
  height:42px;
  padding:0 14px;
  background:#0c0c0e;
  border:1px solid var(--border);
  border-radius:8px;
  display:flex;
  align-items:center;
  gap:9px;
  overflow:hidden;
}
.dot{
  width:6px;
  height:6px;
  border-radius:50%;
  background:var(--tesla-blue);
  flex-shrink:0;
}
.track-name{
  font-size:13px;
  font-weight:500;
  color:var(--text-primary);
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.workspace{
  display:flex;
  flex:1;
  min-height:0;
  overflow:hidden;
  background:var(--bg);
}
#stage{
  flex:1;
  min-width:0;
  min-height:0;
  background:#000000;
  display:flex;
  align-items:center;
  justify-content:center;
  position:relative;
  overflow:hidden;
}
body.pseudo-fs header,
body.pseudo-fs aside{
  display:none !important;
}
body.pseudo-fs .workspace{
  position:fixed !important;
  inset:0 !important;
  width:100vw !important;
  height:100dvh !important;
  z-index:9998 !important;
}
body.pseudo-fs #stage{
  position:fixed !important;
  inset:0 !important;
  width:100vw !important;
  height:100dvh !important;
  z-index:9999 !important;
}
#exit-fs-btn{
  display:none;
  position:absolute;
  top:14px;
  right:14px;
  z-index:25;
  height:36px;
  padding:0 13px;
  background:rgba(20,20,22,0.72);
  backdrop-filter:blur(12px);
  color:#f4f4f5;
  border:1px solid rgba(255,255,255,0.16);
  border-radius:10px;
  font-size:12px;
  font-weight:600;
  cursor:pointer;
  align-items:center;
  gap:6px;
  box-shadow:0 4px 16px rgba(0,0,0,0.5);
  transition:background .15s ease, opacity .15s ease;
}
#exit-fs-btn:hover{
  background:rgba(44,44,48,0.88);
}
#exit-fs-btn svg{
  width:15px;
  height:15px;
  stroke:currentColor;
  fill:none;
  stroke-width:2;
  stroke-linecap:round;
  stroke-linejoin:round;
}
body.pseudo-fs #exit-fs-btn{
  display:inline-flex;
  opacity:0;
  pointer-events:none;
  transition:opacity .25s ease, background .15s ease;
}
body.pseudo-fs.show-exit-btn #exit-fs-btn{
  opacity:1;
  pointer-events:auto;
}
#fs-hint{
  display:none !important;
  position:absolute;
  top:64px;
  left:50%;
  transform:translateX(-50%) translateY(-8px);
  background:rgba(20,20,22,0.88);
  backdrop-filter:blur(12px);
  color:#ffffff;
  border:1px solid rgba(255,255,255,0.18);
  padding:10px 18px;
  border-radius:999px;
  font-size:13px;
  font-weight:600;
  letter-spacing:-0.01em;
  z-index:20;
  pointer-events:none;
  opacity:0;
  transition:opacity .2s ease, transform .2s ease;
  white-space:nowrap;
  box-shadow:0 8px 24px rgba(0,0,0,0.65);
}
#fs-hint.show{
  opacity:1;
  transform:translateX(-50%) translateY(0);
}

#subtitle-overlay{
  position:absolute;
  z-index:8;
  display:none;
  pointer-events:none;
  overflow:visible;
}
#subtitle-text{
  position:absolute;
  left:4%;
  right:4%;
  bottom:7%;
  color:#FFFFFF;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  font-size:clamp(18px,2.0vw,34px);
  font-weight:600;
  line-height:1.35;
  letter-spacing:-0.025em;
  text-align:center;
  white-space:pre-line;
  overflow-wrap:anywhere;
  text-shadow:
    0 1px 2px rgba(0,0,0,0.95),
    0 2px 5px rgba(0,0,0,0.9),
    0 3px 12px rgba(0,0,0,0.75);
}
#subtitle-track-wrap{
  display:none;
  position:absolute;
  top:14px;
  left:14px;
  z-index:26;
  pointer-events:auto;
}
#subtitle-track-select{
  max-width:min(240px,55vw);
  height:34px;
  padding:0 10px;
  color:#FFFFFF;
  background:rgba(20,20,22,0.82);
  border:1px solid rgba(255,255,255,0.18);
  border-radius:9px;
  font-size:12px;
  outline:none;
}

video{
  width:100%;
  height:100%;
  object-fit:contain;
  background:#000000;
  position:relative;
  z-index:2;
}
#viz-wrap{
  position:absolute;
  inset:0;
  display:flex;
  flex-direction:column;
  align-items:center;
  justify-content:center;
  background:#000000;
  z-index:3;
  cursor:pointer;
}
#viz-canvas{
  position:absolute;
  inset:0;
  width:100%;
  height:100%;
  display:block;
}
.viz-selector{
  position:absolute;
  top:14px;
  left:14px;
  z-index:5;
  display:flex;
  flex-wrap:wrap;
  gap:6px;
  background:rgba(20,20,22,0.72);
  backdrop-filter:blur(12px);
  padding:5px;
  border-radius:10px;
  border:1px solid rgba(255,255,255,0.1);
}
.viz-tab{
  height:30px;
  padding:0 11px;
  border:none;
  border-radius:7px;
  background:transparent;
  color:var(--text-secondary);
  font-size:11px;
  font-weight:600;
  letter-spacing:0.03em;
  cursor:pointer;
  transition:all .15s ease;
}
.viz-tab:hover{
  color:var(--text-primary);
  background:rgba(255,255,255,0.06);
}
.viz-tab.active{
  background:var(--tesla-blue);
  color:#ffffff;
}
.viz-hud{
  position:absolute;
  bottom:62px;
  left:50%;
  transform:translateX(-50%);
  text-align:center;
  pointer-events:none;
  width:82%;
  max-width:580px;
  z-index:4;
}
.viz-title{
  font-size:18px;
  font-weight:600;
  color:rgba(244,244,245,0.95);
  text-shadow:0 2px 16px rgba(0,0,0,0.9);
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
  margin-bottom:4px;
}
.viz-sub{
  font-size:11px;
  color:rgba(142,142,147,0.85);
  letter-spacing:0.08em;
  text-transform:uppercase;
}
.audio-bar{
  position:absolute;
  bottom:0;
  left:0;
  right:0;
  height:52px;
  background:linear-gradient(to top, rgba(0,0,0,0.92), transparent);
  display:flex;
  align-items:center;
  gap:12px;
  padding:0 20px;
  z-index:5;
}
.audio-bar button{
  background:none;
  border:none;
  color:#f4f4f5;
  cursor:pointer;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  width:32px;
  height:32px;
  flex-shrink:0;
}
.seek-wrap{
  flex:1;
  height:40px;
  display:flex;
  align-items:center;
  cursor:pointer;
  position:relative;
  touch-action:none;
  user-select:none;
  -webkit-user-select:none;
}
.seek-track{
  width:100%;
  height:6px;
  background:rgba(255,255,255,0.18);
  border-radius:3px;
  position:relative;
  overflow:visible;
}
.seek-fill{
  height:100%;
  width:0%;
  background:var(--tesla-blue);
  border-radius:3px;
  position:relative;
}
.seek-thumb{
  position:absolute;
  right:-7px;
  top:50%;
  transform:translateY(-50%);
  width:14px;
  height:14px;
  border-radius:50%;
  background:#ffffff;
  box-shadow:0 0 8px rgba(0,0,0,0.7);
}
.time-txt{
  font-size:11px;
  color:var(--text-secondary);
  font-variant-numeric:tabular-nums;
  min-width:80px;
  text-align:right;
  flex-shrink:0;
}
aside{
  width:340px;
  background:var(--surface);
  border-left:1px solid var(--border);
  display:flex;
  flex-direction:column;
  overflow:hidden;
  z-index:6;
}
.drawer-top{
  padding:14px 16px 10px;
  border-bottom:1px solid var(--border);
  display:flex;
  flex-direction:column;
  gap:6px;
}
.path-row{
  display:flex;
  align-items:center;
  gap:8px;
  font-size:13px;
  font-weight:600;
  color:var(--text-primary);
  word-break:break-all;
}
.path-row svg{
  width:15px;
  height:15px;
  stroke:var(--text-secondary);
  fill:none;
  stroke-width:1.8;
  flex-shrink:0;
}
.meta-row{
  display:flex;
  justify-content:space-between;
  align-items:center;
  font-size:11px;
  color:var(--text-secondary);
}
.sel-all-btn{
  height:26px;
  padding:0 9px;
  background:var(--btn);
  color:var(--text-primary);
  border:1px solid var(--border);
  border-radius:6px;
  font-size:11px;
  font-weight:600;
  cursor:pointer;
  white-space:nowrap;
}
.sel-all-btn:hover{background:var(--btn-hover);}
.list-body{
  flex:1;
  overflow-y:auto;
  padding:8px;
  display:flex;
  flex-direction:column;
  gap:2px;
}
.list-body::-webkit-scrollbar{width:4px}
.list-body::-webkit-scrollbar-thumb{background:#323236;border-radius:2px}
.row{
  min-height:46px;
  padding:10px 12px;
  border-radius:8px;
  font-size:13px;
  color:var(--text-primary);
  cursor:pointer;
  display:flex;
  align-items:center;
  gap:10px;
  transition:background .12s ease;
  word-break:break-all;
  line-height:1.35;
}
.row:hover{background:var(--btn)}
.row svg{
  width:16px;
  height:16px;
  stroke:var(--text-secondary);
  fill:none;
  stroke-width:1.8;
  stroke-linecap:round;
  stroke-linejoin:round;
  flex-shrink:0;
}
.row-chk{
  appearance:none;
  -webkit-appearance:none;
  width:17px;
  height:17px;
  border:1.5px solid var(--text-secondary);
  border-radius:4px;
  background:transparent;
  display:inline-grid;
  place-content:center;
  cursor:pointer;
  flex-shrink:0;
}
.row-chk::before{
  content:"";
  width:10px;
  height:10px;
  transform:scale(0);
  background:#ffffff;
  clip-path:polygon(14% 44%,0 65%,50% 100%,100% 16%,80% 0%,43% 62%);
  transition:transform .12s ease;
}
.row-chk:checked{
  background:var(--tesla-blue);
  border-color:var(--tesla-blue);
}
.row-chk:checked::before{transform:scale(1);}
.row.nav{
  color:var(--text-primary);
  font-weight:500;
}
.row.playing{
  background:rgba(62,106,225,0.16);
  color:#ffffff;
  font-weight:600;
}
.row.playing svg{stroke:var(--tesla-blue)}
.ext{
  margin-left:auto;
  font-size:10px;
  font-weight:600;
  color:var(--text-secondary);
  letter-spacing:0.04em;
  flex-shrink:0;
}
.row.playing .ext{color:#8ab4f8}
.empty{
  padding:40px 16px;
  text-align:center;
  font-size:13px;
  color:var(--text-muted);
}
@media (orientation: portrait) and (max-width: 900px) {
  header{
    padding:8px 10px;
    gap:6px;
    flex-wrap:wrap;
  }
  header .group{
    flex-wrap:wrap;
    gap:5px;
  }
  .ctrl{
    height:36px;
    padding:0 9px;
    font-size:12px;
  }
  .track-pill{
    order:3;
    flex:1 1 100%;
    max-width:100%;
    height:36px;
  }
  .workspace{
    flex-direction:column;
  }
  #stage{
    flex:none;
    width:100%;
    height:42%;
    min-height:220px;
  }
  .viz-hud{
    bottom:48px;
  }
  .viz-title{
    font-size:15px;
  }
  .audio-bar{
    height:44px;
    padding:0 12px;
  }
  aside{
    width:100%;
    min-width:0;
    flex:1;
    height:auto;
    border-left:none;
    border-top:1px solid var(--border);
  }
}
@media (orientation: landscape) and (max-width: 860px) {
  header{padding:8px 10px;gap:6px}
  .ctrl{padding:0 9px;font-size:12px}
  aside{width:42%;min-width:230px}
}
</style></head><body>
<header>
  <div class="group">
    <button class="ctrl" onclick="prevTrack()" title="이전">
      <svg viewBox="0 0 24 24"><polygon points="19 20 9 12 19 4 19 20"></polygon><line x1="5" y1="19" x2="5" y2="5"></line></svg>
    </button>
    <button class="ctrl" onclick="nextTrack()" title="다음">
      <svg viewBox="0 0 24 24"><polygon points="5 4 15 12 5 20 5 4"></polygon><line x1="19" y1="5" x2="19" y2="19"></line></svg>
    </button>
    <button id="repeat-btn" class="ctrl active" onclick="cycleRepeat()" title="반복 모드">
      <span class="rep-box">
        <svg viewBox="0 0 24 24"><polyline points="17 1 21 5 17 9"></polyline><path d="M3 11V9a4 4 0 0 1 4-4h14"></path><polyline points="7 23 3 19 7 15"></polyline><path d="M21 13v2a4 4 0 0 1-4 4H3"></path></svg>
        <span class="rep-one">1</span>
      </span>
      <span id="repeat-label">반복</span>
    </button>
    <button id="shuffle-btn" class="ctrl off" onclick="toggleShuffle()" title="셔플">
      <svg viewBox="0 0 24 24"><polyline points="16 3 21 3 21 8"></polyline><line x1="4" y1="20" x2="21" y2="3"></line><polyline points="21 16 21 21 16 21"></polyline><line x1="15" y1="15" x2="21" y2="21"></line><line x1="4" y1="4" x2="9" y2="9"></line></svg>
      <span>셔플</span>
    </button>
    <button id="root-switch-btn" class="ctrl active" onclick="toggleMediaRoot()" title="음악 → 동영상 → 블랙박스 전환">
      <span id="root-switch-label">음악 MP3</span>
    </button>
    <button id="media-type-btn" class="ctrl active" onclick="cycleMediaType()" title="미디어 필터 전환">
      <span id="media-type-icon">
        <svg viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"></path><circle cx="6" cy="18" r="3"></circle><circle cx="18" cy="16" r="3"></circle></svg>
      </span>
      <span id="media-type-label">음악</span>
    </button>
    <label id="sub-label" class="ctrl chk-ctrl" title="하위 폴더 미디어 포함">
      <input type="checkbox" id="include-sub" onchange="onSubToggle()">
      <span>하위 폴더 포함</span>
    </label>
  </div>

  <div class="track-pill">
    <span class="dot"></span>
    <span id="now-title" class="track-name">재생 대기 중</span>
  </div>

  <div class="group">
    <button class="ctrl" onclick="toggleDrawer()">
      <svg viewBox="0 0 24 24"><line x1="8" y1="6" x2="21" y2="6"></line><line x1="8" y1="12" x2="21" y2="12"></line><line x1="8" y1="18" x2="21" y2="18"></line><line x1="3" y1="6" x2="3.01" y2="6"></line><line x1="3" y1="12" x2="3.01" y2="12"></line><line x1="3" y1="18" x2="3.01" y2="18"></line></svg>
      <span>목록</span>
    </button>
    <button class="ctrl" onclick="goFull()" title="브라우저 내부 전체화면 (더블터치 해제)">
      <svg viewBox="0 0 24 24"><polyline points="15 3 21 3 21 9"></polyline><polyline points="9 21 3 21 3 15"></polyline><line x1="21" y1="3" x2="14" y2="10"></line><line x1="3" y1="21" x2="10" y2="14"></line></svg>
      <span>전체화면</span>
    </button>
    <button class="ctrl" onclick="goTeslaTrueFull()" title="테슬라 15인치 모니터 전체화면 (유튜브 리다이렉트)">
      <svg viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="14" rx="2"></rect><line x1="8" y1="21" x2="16" y2="21"></line><line x1="12" y1="17" x2="12" y2="21"></line></svg>
      <span>모니터 전체</span>
    </button>
    <button class="ctrl" onclick="location.href='/manage'" title="파일 및 폴더 관리">
      <span>파일 관리</span>
    </button>
  </div>
</header>

<div class="workspace">
  <div id="stage">
    <button id="exit-fs-btn" onclick="event.stopPropagation(); exitFullscreenSafe(false);" title="목록 화면으로 복귀">
      <svg viewBox="0 0 24 24"><polyline points="4 14 10 14 10 20"></polyline><polyline points="20 10 14 10 14 4"></polyline><line x1="14" y1="10" x2="21" y2="3"></line><line x1="3" y1="21" x2="10" y2="14"></line></svg>
      <span>전체화면 종료</span>
    </button>
    <div id="fs-hint">화면을 두 번 터치하면 전체화면이 해제됩니다</div>
    <video id="v" controls playsinline></video>
    <div id="subtitle-overlay">
      <div id="subtitle-text"></div>
    </div>
    <div id="subtitle-track-wrap">
      <select id="subtitle-track-select"
              aria-label="자막 선택"></select>
    </div>
    <div id="viz-wrap" onclick="togglePlayPause()">
      <div class="viz-selector" onclick="event.stopPropagation()">
        <button class="viz-tab" data-mode="eq" onclick="setVizMode('eq')">Classic EQ</button>
        <button class="viz-tab" data-mode="vj" onclick="setVizMode('vj')">VJ Visuals</button>
        <button class="viz-tab" data-mode="flow" onclick="setVizMode('flow')">Spectrum Flow</button>
      </div>
      <canvas id="viz-canvas"></canvas>
      <div class="viz-hud">
        <div id="viz-title" class="viz-title">재생 대기 중</div>
        <div id="viz-sub" class="viz-sub">AUDIO VISUALIZER</div>
      </div>
      <div class="audio-bar" onclick="event.stopPropagation()">
        <button id="play-pause-btn" onclick="togglePlayPause()" title="재생/일시정지">
          <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" fill="none" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
        </button>
        <div id="seek-wrap" class="seek-wrap">
          <div class="seek-track">
            <div id="seek-fill" class="seek-fill"><div class="seek-thumb"></div></div>
          </div>
        </div>
        <span id="time-txt" class="time-txt">00:00 / 00:00</span>
      </div>
    </div>
  </div>
  <aside id="drawer">
    <div class="drawer-top">
      <div class="path-row">
        <svg viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>
        <span id="crumb">/</span>
      </div>
      <div class="meta-row">
        <span id="mode-desc">현재 폴더 · 음악</span>
        <div style="display:flex;align-items:center;gap:8px;">
          <span id="count-desc">0 항목</span>
          <button id="sel-toggle-btn" class="sel-all-btn" onclick="toggleFolderSelectAll()">전체 해제</button>
        </div>
      </div>
    </div>
    <div id="list" class="list-body"></div>
  </aside>
</div>

<script>
let mediaRoot = __ROOT_JSON__;
let curDir = __CUR_DIR_JSON__;
let folders = __FOLDERS_JSON__;
let directFiles = __FILES_JSON__;

const AUDIO_EXTS = ['.mp3', '.flac', '.wav', '.m4a', '.ogg'];

let rawPool = [...directFiles];
let browseQueue = [];
let playingFullRel = "";

// 재생 엔진 상태
let playContext = [];          // 재생을 시작한 목록(표시 순서 그대로)
let roundPlayed = new Set();   // 이번 라운드에서 이미 재생한 곡
let playHistory = [];          // '이전' 버튼용 기록
let forwardStack = [];         // '이전'으로 돌아간 뒤 '다음'으로 복귀할 곡
let roundFinished = false;     // 반복 해제 상태에서 라운드가 끝났는지

let uncheckedSet = new Set(JSON.parse(localStorage.getItem('tm_unchecked') || '[]'));

let repeatMode = 1;
let isShuffle = false;
let mediaFilter = localStorage.getItem('tm_media_filter_' + mediaRoot) || (mediaRoot === 'MV' ? 'video' : 'audio');
let includeSub = localStorage.getItem('tm_include_sub') === '1';

const VIZ_DESC = {
  vj:   'VJ STAGE LASER & RADIAL SPECTRUM VISUALS',
  eq:   'CLASSIC GRAPHIC EQUALIZER',
  flow: 'SPECTRUM WATERFALL'
};
let currentVizMode = localStorage.getItem('tm_viz_mode_v2') || 'eq';
if (!VIZ_DESC[currentVizMode]) currentVizMode = 'eq';

const v = document.getElementById('v');
const listEl = document.getElementById('list');
const titleEl = document.getElementById('now-title');
const subChk = document.getElementById('include-sub');
const subLabel = document.getElementById('sub-label');
const vizWrap = document.getElementById('viz-wrap');
const vizTitle = document.getElementById('viz-title');


const subtitleOverlay = document.getElementById('subtitle-overlay');
const subtitleText = document.getElementById('subtitle-text');
const subtitleTrackWrap = document.getElementById('subtitle-track-wrap');
const subtitleTrackSelect = document.getElementById('subtitle-track-select');

let subtitleTracks = [];
let activeSubtitleTrack = -1;
let subtitleLoadToken = 0;

function clearSubtitleDisplay() {
  subtitleOverlay.style.display = 'none';
  subtitleText.textContent = '';
}

function updateSubtitleDisplay() {
  if (activeSubtitleTrack < 0 ||
      !subtitleTracks[activeSubtitleTrack]) {
    clearSubtitleDisplay();
    return;
  }

  const cues = subtitleTracks[activeSubtitleTrack].cues || [];
  const now = v.currentTime;

  let cue = null;
  for (const item of cues) {
    if (now >= item.start && now < item.end) {
      cue = item;
      break;
    }
  }

  if (!cue || !cue.text) {
    clearSubtitleDisplay();
    return;
  }

  const stageRect = stageEl.getBoundingClientRect();
  const videoRect = v.getBoundingClientRect();

  const videoWidth = v.videoWidth;
  const videoHeight = v.videoHeight;

  if (!videoWidth || !videoHeight ||
      !stageRect.width || !stageRect.height) {
    clearSubtitleDisplay();
    return;
  }

  const scale = Math.min(
    videoRect.width / videoWidth,
    videoRect.height / videoHeight
  );

  const renderedWidth = videoWidth * scale;
  const renderedHeight = videoHeight * scale;

  const left =
    videoRect.left - stageRect.left +
    (videoRect.width - renderedWidth) / 2;

  const top =
    videoRect.top - stageRect.top +
    (videoRect.height - renderedHeight) / 2;

  subtitleOverlay.style.left = left + 'px';
  subtitleOverlay.style.top = top + 'px';
  subtitleOverlay.style.width = renderedWidth + 'px';
  subtitleOverlay.style.height = renderedHeight + 'px';

  subtitleText.textContent = cue.text;
  subtitleOverlay.style.display = 'block';
}

function selectSubtitleTrack(index) {
  activeSubtitleTrack = Number(index);
  updateSubtitleDisplay();
}

async function loadSubtitlesForCurrentVideo() {
  const token = ++subtitleLoadToken;

  subtitleTracks = [];
  activeSubtitleTrack = -1;
  subtitleTrackSelect.innerHTML = '';
  subtitleTrackWrap.style.display = 'none';
  clearSubtitleDisplay();

  if (isAudioFile(playingFullRel)) return;

  let root = 'mp3';
  let videoRel = playingFullRel;

  if (videoRel.startsWith('MV/')) {
    root = 'MV';
    videoRel = videoRel.substring(3);
  } else if (videoRel.startsWith('mp3/')) {
    root = 'mp3';
    videoRel = videoRel.substring(4);
  }

  try {
    const url = '/api/subtitles?root=' +
      encodeURIComponent(root) +
      '&video=' + encodeURIComponent(videoRel);

    const response = await fetch(url);
    const data = await response.json();

    if (token !== subtitleLoadToken) return;
    if (!response.ok || !Array.isArray(data.tracks)) return;

    subtitleTracks = data.tracks;

    if (!subtitleTracks.length) return;

    subtitleTracks.forEach((track, index) => {
      const option = document.createElement('option');
      option.value = String(index);
      option.textContent = track.name;
      subtitleTrackSelect.appendChild(option);
    });

    activeSubtitleTrack = 0;

    if (subtitleTracks.length > 1) {
      subtitleTrackWrap.style.display = 'block';
    }

    updateSubtitleDisplay();
  } catch (e) {
    if (token === subtitleLoadToken) {
      clearSubtitleDisplay();
    }
  }
}

subtitleTrackSelect.addEventListener('change', () => {
  selectSubtitleTrack(subtitleTrackSelect.value);
});

v.addEventListener('timeupdate', updateSubtitleDisplay);
v.addEventListener('loadedmetadata', updateSubtitleDisplay);
v.addEventListener('seeked', updateSubtitleDisplay);
window.addEventListener('resize', updateSubtitleDisplay);


subChk.checked = includeSub;
if (includeSub) subLabel.classList.add('checked');
document.getElementById('crumb').textContent = "/" + curDir;

const ICON_UP = `<svg viewBox="0 0 24 24"><polyline points="15 18 9 12 15 6"></polyline></svg>`;
const ICON_FOLDER = `<svg viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>`;
const ICON_PLAY = `<svg viewBox="0 0 24 24"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>`;
const ICON_NOTE = `<svg viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"></path><circle cx="6" cy="18" r="3"></circle><circle cx="18" cy="16" r="3"></circle></svg>`;
const ICON_VIDEO = `<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="2"></rect><polygon points="10 9 15 12 10 15 10 9"></polygon></svg>`;
const ICON_ALL = `<svg viewBox="0 0 24 24"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>`;

function isAudioFile(name) {
  const lower = name.toLowerCase();
  return AUDIO_EXTS.some(ext => lower.endsWith(ext));
}

function toFullRel(dir, item) {
  const rel = dir ? dir + "/" + item : item;
  return mediaRoot + "/" + rel;
}

function updateRootButton() {
  const label = document.getElementById('root-switch-label');
  label.textContent = mediaRoot === 'MV' ? '동영상 MV' : '음악 MP3';
}

// 음악 MP3 → 동영상 MV → 블랙박스 → (블랙박스 화면 위 버튼으로) 다시 음악
function toggleMediaRoot() {
  if (mediaRoot === 'MV') {
    location.href = "/dashcam";
    return;
  }
  location.href = "/?root=MV";
}

async function loadServerSelection() {
  try {
    const res = await fetch('/api/selection');
    const data = await res.json();
    if (Array.isArray(data.unchecked)) {
      uncheckedSet = new Set(data.unchecked);
      localStorage.setItem('tm_unchecked', JSON.stringify([...uncheckedSet]));
      updateSelToggleBtn();
      renderList();
    }
  } catch (e) {}
}

async function saveSelectionState() {
  const arr = [...uncheckedSet];
  localStorage.setItem('tm_unchecked', JSON.stringify(arr));
  updateSelToggleBtn();
  try {
    await fetch('/api/selection', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({unchecked: arr})
    });
  } catch (e) {}
}

function updateSelToggleBtn() {
  const btn = document.getElementById('sel-toggle-btn');
  if (!btn) return;
  if (!browseQueue.length) {
    btn.textContent = '전체 선택';
    return;
  }
  const allChecked = browseQueue.every(f => !uncheckedSet.has(toFullRel(curDir, f)));
  btn.textContent = allChecked ? '전체 해제' : '전체 선택';
}

function toggleFolderSelectAll() {
  if (!browseQueue.length) return;
  const allChecked = browseQueue.every(f => !uncheckedSet.has(toFullRel(curDir, f)));
  browseQueue.forEach(f => {
    const full = toFullRel(curDir, f);
    if (allChecked) uncheckedSet.add(full);
    else uncheckedSet.delete(full);
  });
  saveSelectionState();
  renderList();
}

function onRowCheck(event, fullRel, checked) {
  event.stopPropagation();
  if (checked) uncheckedSet.delete(fullRel);
  else uncheckedSet.add(fullRel);
  saveSelectionState();
}

function updateMediaTypeButton() {
  const iconEl = document.getElementById('media-type-icon');
  const lblEl = document.getElementById('media-type-label');
  if (mediaFilter === 'audio') {
    iconEl.innerHTML = ICON_NOTE;
    lblEl.textContent = '음악';
  } else if (mediaFilter === 'video') {
    iconEl.innerHTML = ICON_VIDEO;
    lblEl.textContent = '동영상';
  } else {
    iconEl.innerHTML = ICON_ALL;
    lblEl.textContent = '음악+동영상';
  }
}

function setVizMode(modeId) {
  currentVizMode = modeId;
  localStorage.setItem('tm_viz_mode_v2', modeId);
  document.getElementById('viz-sub').textContent = VIZ_DESC[modeId];
  document.querySelectorAll('.viz-tab').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.mode === modeId);
  });
  const canvas = document.getElementById('viz-canvas');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (typeof offCanvas !== 'undefined' && offCanvas.width) {
    offCanvas.getContext('2d').clearRect(0, 0, offCanvas.width, offCanvas.height);
  }
}

function applyFilter() {
  if (mediaFilter === 'audio') {
    browseQueue = rawPool.filter(f => isAudioFile(f));
  } else if (mediaFilter === 'video') {
    browseQueue = rawPool.filter(f => !isAudioFile(f));
  } else {
    browseQueue = [...rawPool];
  }
  const subTxt = includeSub ? "하위 폴더 포함" : "현재 폴더";
  const typeTxt = mediaFilter === 'audio' ? "음악" : (mediaFilter === 'video' ? "동영상" : "음악+동영상");
  document.getElementById('mode-desc').textContent = `${subTxt} · ${typeTxt}`;
  document.getElementById('count-desc').textContent = browseQueue.length + " 항목";
}

async function goDir(targetDir, pushHist = true) {
  try {
    const res = await fetch("/api/dir?root=" + encodeURIComponent(mediaRoot) + "&dir=" + encodeURIComponent(targetDir));
    const data = await res.json();
    curDir = data.curDir;
    folders = data.folders;
    directFiles = data.files;
    document.getElementById('crumb').textContent = "/" + curDir;
    if (pushHist) {
      const url = "/?root=" + encodeURIComponent(mediaRoot) + (curDir ? "&dir=" + encodeURIComponent(curDir) : "");
      history.pushState({root: mediaRoot, dir: curDir}, "", url);
    }
    await rebuildBrowseList();
  } catch (e) {
    location.href = "/?root=" + encodeURIComponent(mediaRoot) + (targetDir ? "&dir=" + encodeURIComponent(targetDir) : "");
  }
}

window.addEventListener('popstate', (e) => {
  if (isAnyFullscreen()) {
    exitFullscreenSafe(true);
    return;
  }
  const root = (e.state && (e.state.root === "MV" || e.state.root === "mp3")) ? e.state.root : mediaRoot;
  const d = (e.state && typeof e.state.dir === 'string') ? e.state.dir : "";
  if (root !== mediaRoot) {
    location.href = "/?root=" + encodeURIComponent(root) + (d ? "&dir=" + encodeURIComponent(d) : "");
    return;
  }
  goDir(d, false);
});

async function rebuildBrowseList() {
  if (includeSub) {
    try {
      const res = await fetch("/api/recursive?root=" + encodeURIComponent(mediaRoot) + "&dir=" + encodeURIComponent(curDir));
      rawPool = await res.json();
    } catch (e) {
      rawPool = [...directFiles];
    }
  } else {
    rawPool = [...directFiles];
  }
  applyFilter();
  renderList();
}

function renderList() {
  listEl.innerHTML = "";
  if (curDir) {
    const parentDir = curDir.includes('/') ? curDir.substring(0, curDir.lastIndexOf('/')) : "";
    const upDiv = document.createElement('div');
    upDiv.className = 'row nav';
    upDiv.onclick = () => goDir(parentDir);
    upDiv.insertAdjacentHTML('beforeend', ICON_UP);
    const upSpan = document.createElement('span');
    upSpan.textContent = '상위 폴더';
    upDiv.appendChild(upSpan);
    listEl.appendChild(upDiv);
  }
  folders.forEach(d => {
    const nextDir = curDir ? curDir + "/" + d : d;
    const fDiv = document.createElement('div');
    fDiv.className = 'row nav';
    fDiv.onclick = () => goDir(nextDir);
    fDiv.insertAdjacentHTML('beforeend', ICON_FOLDER);
    const fSpan = document.createElement('span');
    fSpan.textContent = d;
    fDiv.appendChild(fSpan);
    listEl.appendChild(fDiv);
  });

  if (!folders.length && !browseQueue.length) {
    const label = mediaFilter === 'audio' ? "음악" : (mediaFilter === 'video' ? "동영상" : "미디어");
    const emptyDiv = document.createElement('div');
    emptyDiv.className = 'empty';
    emptyDiv.textContent = "표시할 " + label + " 파일이 없습니다";
    listEl.appendChild(emptyDiv);
  }

  browseQueue.forEach((f, i) => {
    const ext = f.split('.').pop().toUpperCase();
    const itemFullRel = toFullRel(curDir, f);
    const isPlaying = (playingFullRel && itemFullRel === playingFullRel);
    const isChecked = !uncheckedSet.has(itemFullRel);
    const typeIcon = isAudioFile(f) ? ICON_NOTE : ICON_VIDEO;

    const rowDiv = document.createElement('div');
    rowDiv.className = 'row' + (isPlaying ? ' playing' : '');
    rowDiv.onclick = () => startFromBrowse(i);

    const chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.className = 'row-chk';
    chk.checked = isChecked;
    chk.onclick = (e) => onRowCheck(e, itemFullRel, chk.checked);

    rowDiv.appendChild(chk);
    rowDiv.insertAdjacentHTML('beforeend', isPlaying ? ICON_PLAY : typeIcon);

    const nameSpan = document.createElement('span');
    nameSpan.textContent = f;
    rowDiv.appendChild(nameSpan);

    const extSpan = document.createElement('span');
    extSpan.className = 'ext';
    extSpan.textContent = ext;
    rowDiv.appendChild(extSpan);

    listEl.appendChild(rowDiv);
  });

  updateSelToggleBtn();
}

// 체크된 곡(없으면 전체) 중 재생 목록에 속한 곡을 표시 순서대로 반환.
// 체크 상태를 매번 새로 읽으므로 재생 중 체크/해제가 바로 반영된다.
function activePool() {
  const checked = playContext.filter(rel => !uncheckedSet.has(rel));
  return checked.length ? checked : [...playContext];
}

function pickRandom(arr) {
  return arr[Math.floor(Math.random() * arr.length)];
}

function startCheckedPlayback(preferredFullRel = null) {
  playContext = browseQueue.map(item => toFullRel(curDir, item));
  if (!playContext.length) return false;

  roundPlayed = new Set();
  playHistory = [];
  forwardStack = [];

  let first = preferredFullRel;
  if (!first) {
    const pool = activePool();
    first = isShuffle ? pickRandom(pool) : pool[0];
  }
  playTrack(first, false);
  return true;
}

function startFromBrowse(i) {
  if (!browseQueue.length) return;
  const clickedFull = toFullRel(curDir, browseQueue[i]);
  startCheckedPlayback(clickedFull);
}

function playTrack(rel, addHistory = true) {
  if (!rel) return;
  if (addHistory && playingFullRel && playingFullRel !== rel) {
    playHistory.push(playingFullRel);
    if (playHistory.length > 300) playHistory.shift();
  }
  roundFinished = false;
  roundPlayed.add(rel);
  playingFullRel = rel;
  const displayName = playingFullRel.split('/').pop();

  v.src = "/" + playingFullRel.split('/').map(encodeURIComponent).join('/');
  loadSubtitlesForCurrentVideo();
  titleEl.textContent = displayName;
  vizTitle.textContent = displayName;

  if (isAudioFile(playingFullRel)) {
    vizWrap.style.display = 'flex';
    initAudioVisualizer();
  } else {
    vizWrap.style.display = 'none';
  }

  renderList();
  v.play().catch(()=>{});
}

function cycleMediaType() {
  if (mediaRoot === 'MV') {
    mediaFilter = mediaFilter === 'video' ? 'all' : 'video';
  } else {
    mediaFilter = mediaFilter === 'audio' ? 'all' : 'audio';
  }

  localStorage.setItem('tm_media_filter_' + mediaRoot, mediaFilter);
  updateMediaTypeButton();
  applyFilter();
  renderList();
}

// 다음 곡 계산
//  - 이번 라운드에서 아직 재생하지 않은 곡(remaining)이 있으면 그중에서 고른다.
//    셔플: 무작위 (한 라운드 안에서 같은 곡은 다시 나오지 않음)
//    순서: 현재 곡 뒤에 있는 곡 중 가장 앞의 곡,
//          없으면 앞쪽에 남은 곡(재생 중 새로 체크된 곡 포함)을 라운드 끝에 재생
//  - 남은 곡이 없으면 라운드 종료: 반복이면 새 라운드(셔플은 새로 섞임), 반복 해제면 정지
function computeNext() {
  const pool = activePool();
  if (!pool.length) return null;

  const remaining = pool.filter(rel => !roundPlayed.has(rel));
  if (remaining.length) {
    if (isShuffle) return {rel: pickRandom(remaining), newRound: false};
    const curPos = playContext.indexOf(playingFullRel);
    const after = remaining.find(rel => playContext.indexOf(rel) > curPos);
    return {rel: after || remaining[0], newRound: false};
  }

  if (repeatMode === 0) return null;

  if (isShuffle) {
    const candidates = pool.length > 1
      ? pool.filter(rel => rel !== playingFullRel)
      : pool;
    return {rel: pickRandom(candidates), newRound: true};
  }
  return {rel: pool[0], newRound: true};
}

function nextTrack(fromEnded = false) {
  if (!playContext.length) {
    startCheckedPlayback();
    return;
  }

  // '이전'으로 돌아갔던 경우, 원래 듣던 곡으로 먼저 복귀
  while (forwardStack.length) {
    const back = forwardStack.pop();
    if (!uncheckedSet.has(back)) {
      playTrack(back);
      return;
    }
  }

  const n = computeNext();
  if (!n) {
    if (fromEnded) roundFinished = true;
    return;
  }
  if (n.newRound) roundPlayed = new Set();
  playTrack(n.rel);
}

function prevTrack() {
  if (!playContext.length) return;

  const prev = playHistory.pop();
  if (prev) {
    if (playingFullRel) forwardStack.push(playingFullRel);
    playTrack(prev, false);
    return;
  }

  // 기록이 없으면: 순서 재생은 목록상 이전 곡, 셔플은 현재 곡 처음부터
  const pool = activePool();
  if (!isShuffle && pool.length > 1) {
    const pos = pool.indexOf(playingFullRel);
    const target = pool[pos <= 0 ? pool.length - 1 : pos - 1];
    if (playingFullRel) forwardStack.push(playingFullRel);
    playTrack(target, false);
  } else {
    v.currentTime = 0;
    v.play().catch(()=>{});
  }
}

function cycleRepeat() {
  const btn = document.getElementById('repeat-btn');
  const lbl = document.getElementById('repeat-label');
  if (repeatMode === 1) {
    repeatMode = 2;
    btn.className = "ctrl active one";
    lbl.textContent = "1곡 반복";
  } else if (repeatMode === 2) {
    repeatMode = 0;
    btn.className = "ctrl off";
    lbl.textContent = "반복 해제";
  } else {
    repeatMode = 1;
    btn.className = "ctrl active";
    lbl.textContent = "반복";
  }
}

function toggleShuffle() {
  isShuffle = !isShuffle;
  const btn = document.getElementById('shuffle-btn');
  btn.className = isShuffle ? "ctrl active" : "ctrl off";
}

function onSubToggle() {
  includeSub = subChk.checked;
  localStorage.setItem('tm_include_sub', includeSub ? '1' : '0');
  subLabel.classList.toggle('checked', includeSub);
  rebuildBrowseList();
}

function toggleDrawer() {
  const d = document.getElementById('drawer');
  d.style.display = (d.style.display === 'none') ? 'flex' : 'none';
}

let fsHintTimer = null;
let lastFsTap = 0;

function showFsHint() {
  const hint = document.getElementById('fs-hint');
  if (!hint) return;
  hint.classList.add('show');
  if (fsHintTimer) clearTimeout(fsHintTimer);
  fsHintTimer = setTimeout(() => {
    hint.classList.remove('show');
  }, 3000);
}

function hideFsHint() {
  const hint = document.getElementById('fs-hint');
  if (hint) hint.classList.remove('show');
  if (fsHintTimer) {
    clearTimeout(fsHintTimer);
    fsHintTimer = null;
  }
}

function isAnyFullscreen() {
  return document.body.classList.contains('pseudo-fs') || !!(document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement || document.msFullscreenElement);
}

let exitFsBtnTimer = null;
function revealExitFsBtn(duration = 3000) {
  if (!document.body.classList.contains('pseudo-fs')) return;
  document.body.classList.add('show-exit-btn');
  clearTimeout(exitFsBtnTimer);
  exitFsBtnTimer = setTimeout(() => {
    document.body.classList.remove('show-exit-btn');
  }, duration);
}

function enterPseudoFsWithHistory() {
  if (!document.body.classList.contains('pseudo-fs')) {
    document.body.classList.add('pseudo-fs');
    if (!(history.state && history.state.fs)) {
      history.pushState({dir: curDir, fs: true}, "", location.href);
    }
  }
  revealExitFsBtn(3000);
}

function enterPseudoFsWithHistory() {
  if (!document.body.classList.contains('pseudo-fs')) {
    document.body.classList.add('pseudo-fs');
    if (!(history.state && history.state.fs)) {
      history.pushState({dir: curDir, fs: true}, "", location.href);
    }
  }
}

function exitFullscreenSafe(fromPopState = false) {
  hideFsHint();
  const wasPseudo = document.body.classList.contains('pseudo-fs');
  document.body.classList.remove('pseudo-fs', 'show-exit-btn');
  clearTimeout(exitFsBtnTimer);
  if (document.fullscreenElement && document.exitFullscreen) {
    document.exitFullscreen().catch(()=>{});
  } else if (document.webkitFullscreenElement && document.webkitExitFullscreen) {
    document.webkitExitFullscreen();
  }
  if (!fromPopState && wasPseudo && history.state && history.state.fs) {
    history.back();
  }
}

document.addEventListener('fullscreenchange', () => {
  if (!isAnyFullscreen()) hideFsHint();
});
document.addEventListener('webkitfullscreenchange', () => {
  if (!isAnyFullscreen()) hideFsHint();
});

const stageEl = document.getElementById('stage');
stageEl.addEventListener('click', (e) => {
  if (!isAnyFullscreen()) return;
  if (e.target.closest('button, .viz-selector, .audio-bar, aside, input')) return;

  const now = Date.now();
  if (now - lastFsTap < 420) {
    lastFsTap = 0;
    exitFullscreenSafe(false);
    return;
  }
  lastFsTap = now;
  revealExitFsBtn(3000);
  showFsHint();
}, true);

function goFull() {
  if (isAnyFullscreen()) {
    exitFullscreenSafe(false);
  } else {
    enterPseudoFsWithHistory();
  }
}

function goTeslaTrueFull() {
  const isMobilePhone = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  if (isMobilePhone) {
    if (isAnyFullscreen()) {
      exitFullscreenSafe(false);
      return;
    }
    const el = document.documentElement;
    if (el.requestFullscreen) el.requestFullscreen().catch(() => { enterPseudoFsWithHistory(); });
    else if (el.webkitRequestFullscreen) el.webkitRequestFullscreen();
    else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();
    enterPseudoFsWithHistory();
  } else {
    const targetUrl = window.location.href;
    window.location.href = "https://www.youtube.com/redirect?q=" + encodeURIComponent(targetUrl);
  }
}

function togglePlayPause() {
  if (!v.getAttribute('src') || !playingFullRel) {
    startCheckedPlayback();
    return;
  }
  // 반복 해제 상태에서 라운드가 끝난 뒤 재생을 누르면 새 라운드 시작
  if (roundFinished && v.ended) {
    roundPlayed = new Set();
    forwardStack = [];
    const pool = activePool();
    if (pool.length) playTrack(isShuffle ? pickRandom(pool) : pool[0]);
    return;
  }
  if (v.paused) {
    if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
    v.play().catch(()=>{});
  } else {
    v.pause();
  }
}

const seekWrap = document.getElementById('seek-wrap');
let isSeeking = false;
let seekRatio = null;

// 끄는 동안에는 막대와 시간 표시만 움직이고, 손을 뗄 때 한 번만 재생 위치를 바꾼다.
// (움직일 때마다 바꾸면 그때마다 Pi 에 파일을 새로 요청해서 끌기가 멈칫거린다)
function pointerRatio(clientX) {
  const rect = seekWrap.getBoundingClientRect();
  return Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
}

function showSeek(ratio) {
  document.getElementById('seek-fill').style.width = (ratio * 100) + "%";
  document.getElementById('time-txt').textContent =
    `${fmtTime(ratio * v.duration)} / ${fmtTime(v.duration)}`;
}

function endSeek(commit) {
  if (!isSeeking) return;
  isSeeking = false;
  if (commit && seekRatio !== null && v.duration && isFinite(v.duration)) {
    v.currentTime = seekRatio * v.duration;
  }
  seekRatio = null;
}

seekWrap.addEventListener('pointerdown', (e) => {
  e.stopPropagation();
  if (!v.duration || !isFinite(v.duration)) return;
  e.preventDefault();
  isSeeking = true;
  try { seekWrap.setPointerCapture(e.pointerId); } catch (err) {}
  seekRatio = pointerRatio(e.clientX);
  showSeek(seekRatio);
});
seekWrap.addEventListener('pointermove', (e) => {
  if (!isSeeking) return;
  e.preventDefault();
  seekRatio = pointerRatio(e.clientX);
  showSeek(seekRatio);
});
seekWrap.addEventListener('pointerup', (e) => {
  if (!isSeeking) return;
  seekRatio = pointerRatio(e.clientX);
  endSeek(true);
  try { seekWrap.releasePointerCapture(e.pointerId); } catch (err) {}
});
// 브라우저가 드래그를 가로채면(스크롤 등) 마지막 위치로 옮기고 끝낸다
seekWrap.addEventListener('pointercancel', () => endSeek(true));
seekWrap.addEventListener('lostpointercapture', () => endSeek(true));
seekWrap.addEventListener('click', (e) => e.stopPropagation());

function fmtTime(sec) {
  if (!sec || !isFinite(sec)) return "00:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return String(m).padStart(2, '0') + ":" + String(s).padStart(2, '0');
}

v.addEventListener('timeupdate', () => {
  const fill = document.getElementById('seek-fill');
  const tTxt = document.getElementById('time-txt');
  if (isSeeking) return;  // 끄는 동안에는 손가락 위치를 보여 준다
  if (v.duration && isFinite(v.duration)) {
    fill.style.width = ((v.currentTime / v.duration) * 100) + "%";
  } else {
    fill.style.width = "0%";
  }
  tTxt.textContent = `${fmtTime(v.currentTime)} / ${fmtTime(v.duration)}`;
});

v.addEventListener('play', () => {
  if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
  document.getElementById('play-pause-btn').innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" fill="none" stroke-width="2"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>`;
});

v.addEventListener('pause', () => {
  document.getElementById('play-pause-btn').innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" fill="none" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>`;
});

v.addEventListener('ended', () => {
  if (repeatMode === 2) {
    v.currentTime = 0;
    v.play();
  } else {
    nextTrack(true);
  }
});

let audioCtx = null, analyser = null, dataArray = null, timeArray = null;
let vizStarted = false, phase = 0;
const offCanvas = document.createElement('canvas');

// 고해상도 분석기 (EQ/워터폴용) 와 EQ 막대 상태
let analyserHi = null, hiData = null;
const EQ_BANDS = 24;
const FLOW_BANDS = 96;
const eqLevels = new Float32Array(EQ_BANDS);
const eqPeaks = new Float32Array(EQ_BANDS);
const eqPeakHold = new Float32Array(EQ_BANDS);

// 주파수를 로그 간격 n개 대역으로 나눠 0~1 세기로 반환
function bandLevels(n, fMin, fMax, real, fallback) {
  const out = new Float32Array(n);
  if (real && analyserHi && hiData) {
    analyserHi.getByteFrequencyData(hiData);
    const nyq = audioCtx.sampleRate / 2;
    const count = hiData.length;
    for (let b = 0; b < n; b++) {
      const f0 = fMin * Math.pow(fMax / fMin, b / n);
      const f1 = fMin * Math.pow(fMax / fMin, (b + 1) / n);
      const i0 = Math.min(count - 1, Math.floor(f0 / nyq * count));
      const i1 = Math.min(count, Math.max(i0 + 1, Math.ceil(f1 / nyq * count)));
      let m = 0;
      for (let i = i0; i < i1; i++) if (hiData[i] > m) m = hiData[i];
      out[b] = m / 255;
    }
  } else {
    for (let b = 0; b < n; b++) out[b] = fallback(Math.round(b * 64 / n));
  }
  return out;
}

// EQ 칸 색: 아래(진한 파랑) -> 테마 파랑(#3e6ae1) -> 위(밝은 하늘색)
const EQ_SEG_COUNT = 28;
const EQ_SEG_COLORS = Array.from({length: EQ_SEG_COUNT}, (_, s) => {
  const r = s / (EQ_SEG_COUNT - 1);
  const stops = [[0, [30, 58, 160]], [0.5, [62, 106, 225]], [1, [150, 196, 255]]];
  const i = r <= 0.5 ? 1 : 2;
  const [p0, c0] = stops[i - 1], [p1, c1] = stops[i];
  const t = (r - p0) / (p1 - p0);
  return c0.map((c, k) => Math.round(c + (c1[k] - c) * t)).join(',');
});

// 윈앰프 스타일 그래픽 이퀄라이저: LED 칸 막대 + 천천히 떨어지는 피크
function drawClassicEq(ctx, w, h, levels) {
  ctx.fillStyle = '#000000';
  ctx.fillRect(0, 0, w, h);

  const n = levels.length;
  const top = Math.max(64, h * 0.12);
  const bottom = h - (h < 420 ? 96 : 124);
  const areaH = Math.max(60, Math.min(440, bottom - top));
  const areaW = Math.min(w * 0.86, 960);
  const x0 = (w - areaW) / 2;
  const slot = areaW / n;
  const gap = Math.max(2, slot * 0.2);
  const barW = slot - gap;
  const segCount = EQ_SEG_COUNT;
  const segH = areaH / segCount;
  const segGap = Math.max(1, segH * 0.3);

  for (let b = 0; b < n; b++) {
    const target = levels[b];
    // 빠르게 오르고 천천히 내려옴
    eqLevels[b] = target > eqLevels[b] ? target : Math.max(target, eqLevels[b] - 0.028);
    const lit = Math.round(eqLevels[b] * segCount);
    const x = x0 + b * slot + gap / 2;

    for (let s = 0; s < segCount; s++) {
      const color = EQ_SEG_COLORS[s];
      ctx.fillStyle = s < lit ? `rgb(${color})` : `rgba(${color},0.08)`;
      ctx.fillRect(x, bottom - (s + 1) * segH + segGap / 2, barW, segH - segGap);
    }

    // 피크: 잠시 머물렀다가 천천히 떨어짐
    if (eqLevels[b] >= eqPeaks[b]) {
      eqPeaks[b] = eqLevels[b];
      eqPeakHold[b] = 24;
    } else if (eqPeakHold[b] > 0) {
      eqPeakHold[b]--;
    } else {
      eqPeaks[b] = Math.max(0, eqPeaks[b] - 0.012);
    }
    const peakSeg = Math.max(1, Math.round(eqPeaks[b] * segCount));
    ctx.fillStyle = '#e6edff';
    ctx.fillRect(x, bottom - peakSeg * segH - Math.max(2, segH * 0.35), barW, Math.max(2, segH * 0.35));
  }
}

// 스펙트럼 워터폴: 오른쪽에서 새 소리가 들어와 왼쪽으로 흘러감 (아래=저음, 위=고음)
const FLOW_STOPS = [
  [0.00, [0, 0, 6]],
  [0.30, [36, 18, 110]],
  [0.55, [170, 30, 120]],
  [0.75, [245, 105, 30]],
  [0.90, [255, 215, 60]],
  [1.00, [255, 255, 230]]
];
function flowColor(v) {
  v = Math.pow(Math.max(0, Math.min(1, v)), 1.6);
  for (let i = 1; i < FLOW_STOPS.length; i++) {
    const [p1, c1] = FLOW_STOPS[i];
    const [p0, c0] = FLOW_STOPS[i - 1];
    if (v <= p1) {
      const t = (v - p0) / (p1 - p0);
      return `rgb(${Math.round(c0[0] + (c1[0] - c0[0]) * t)},${Math.round(c0[1] + (c1[1] - c0[1]) * t)},${Math.round(c0[2] + (c1[2] - c0[2]) * t)})`;
    }
  }
  return 'rgb(255,255,230)';
}

function drawSpectrumFlow(ctx, levels, moving, dpr) {
  const W = offCanvas.width, H = offCanvas.height;
  if (!W || !H) return;
  const fctx = offCanvas.getContext('2d');
  if (moving) {
    const step = Math.max(2, Math.round(2 * dpr));
    fctx.drawImage(offCanvas, -step, 0);
    const n = levels.length;
    const rowH = H / n;
    for (let b = 0; b < n; b++) {
      fctx.fillStyle = flowColor(levels[b]);
      fctx.fillRect(W - step, Math.floor(H - (b + 1) * rowH), step, Math.ceil(rowH) + 1);
    }
  }
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(offCanvas, 0, 0);
  ctx.restore();
}

function startVizLoop() {
  if (!vizStarted) {
    vizStarted = true;
    requestAnimationFrame(renderVisualizer);
  }
}

function initAudioVisualizer() {
  if (!audioCtx) {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      audioCtx = new AC();
      const src = audioCtx.createMediaElementSource(v);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      analyserHi = audioCtx.createAnalyser();
      analyserHi.fftSize = 2048;
      analyserHi.smoothingTimeConstant = 0.55;
      analyserHi.minDecibels = -90;
      analyserHi.maxDecibels = -22;
      hiData = new Uint8Array(analyserHi.frequencyBinCount);
      src.connect(analyserHi);
      analyserHi.connect(analyser);
      analyser.connect(audioCtx.destination);
      dataArray = new Uint8Array(analyser.frequencyBinCount);
      timeArray = new Uint8Array(analyser.fftSize);
    } catch (e) {
      analyser = null;
    }
  } else if (audioCtx.state === 'suspended') {
    audioCtx.resume().catch(()=>{});
  }
  startVizLoop();
}

function renderVisualizer() {
  requestAnimationFrame(renderVisualizer);
  if (vizWrap.style.display === 'none') return;

  const canvas = document.getElementById('viz-canvas');
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;
  if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    offCanvas.width = canvas.width;
    offCanvas.height = canvas.height;
  }

  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  let bass = 0, mid = 0, high = 0, hasRealSignal = false;
  if (analyser && !v.paused) {
    analyser.getByteFrequencyData(dataArray);
    analyser.getByteTimeDomainData(timeArray);
    let sum = 0;
    for (let i = 0; i < 96; i++) sum += dataArray[i];
    if (sum > 10) {
      hasRealSignal = true;
      for (let i = 0; i < 12; i++) bass += dataArray[i];
      for (let i = 12; i < 48; i++) mid += dataArray[i];
      for (let i = 48; i < 96; i++) high += dataArray[i];
      bass /= (12 * 255);
      mid /= (36 * 255);
      high /= (48 * 255);
    }
  }

  if (!hasRealSignal) {
    const t = v.currentTime || (performance.now() * 0.001);
    const activeMul = (!v.paused && v.getAttribute('src')) ? 1.0 : 0.22;
    bass = (0.28 + Math.abs(Math.sin(t * 3.8)) * 0.45) * activeMul;
    mid  = (0.22 + Math.abs(Math.cos(t * 5.3)) * 0.35) * activeMul;
    high = (0.18 + Math.abs(Math.sin(t * 8.1)) * 0.30) * activeMul;
  }

  phase += 0.018 + bass * 0.055;
  const cx = w * 0.5;
  const cy = h * 0.47;
  const minDim = Math.min(w, h);

  const getBin = (idxBin) => {
    if (hasRealSignal && dataArray) return dataArray[idxBin % 96] / 255;
    const t = v.currentTime || (performance.now() * 0.001);
    const activeMul = (!v.paused && v.getAttribute('src')) ? 1.0 : 0.20;
    return (0.2 + 0.55 * Math.abs(Math.sin(t * 4.2 + idxBin * 0.23) * Math.cos(t * 2.1 - idxBin * 0.11))) * activeMul;
  };

  if (currentVizMode === 'vj') {
    ctx.fillStyle = 'rgba(3, 5, 10, 0.28)';
    ctx.fillRect(0, 0, w, h);

    const glow = ctx.createRadialGradient(cx, cy, 10, cx, cy, minDim * 0.48);
    glow.addColorStop(0, `rgba(62, 106, 225, ${0.22 + bass * 0.35})`);
    glow.addColorStop(0.6, `rgba(168, 85, 247, ${0.08 + mid * 0.18})`);
    glow.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, w, h);

    const bars = 80;
    const innerR = minDim * (0.14 + bass * 0.06);
    for (let i = 0; i < bars; i++) {
      const val = getBin(i % 64);
      const ang = (i / bars) * Math.PI * 2 - Math.PI / 2;
      const len = 8 + val * (minDim * 0.24);
      const hue = 205 + (i / bars) * 95 + bass * 40;
      ctx.strokeStyle = `hsla(${hue}, 95%, 64%, ${0.4 + val * 0.6})`;
      ctx.lineWidth = Math.max(2, (minDim / bars) * 1.4);
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(ang) * innerR, cy + Math.sin(ang) * innerR);
      ctx.lineTo(cx + Math.cos(ang) * (innerR + len), cy + Math.sin(ang) * (innerR + len));
      ctx.stroke();
    }
  } else if (currentVizMode === 'eq') {
    drawClassicEq(ctx, w, h, bandLevels(EQ_BANDS, 40, 16000, hasRealSignal, getBin));
  } else {
    drawSpectrumFlow(ctx, bandLevels(FLOW_BANDS, 30, 16000, hasRealSignal, getBin), !v.paused, dpr);
  }
}

setVizMode(currentVizMode);
updateRootButton();
updateMediaTypeButton();
startVizLoop();
rebuildBrowseList();
loadServerSelection();
</script></body></html>"""


def safe_manage_dir(root, rel=""):
    if root not in ("MV", "mp3"):
        raise ValueError("잘못된 폴더입니다.")

    parts = rel.replace("\\", "/").split("/") if rel else []
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("잘못된 경로입니다.")

    library = os.path.realpath(LIBRARY_DIR)
    base = os.path.realpath(os.path.join(library, root))

    if os.path.commonpath([library, base]) != library or base == library:
        raise ValueError("허용되지 않은 최상위 경로입니다.")

    target = os.path.realpath(os.path.join(base, *parts))

    if target != base and os.path.commonpath([base, target]) != base:
        raise ValueError("허용되지 않은 경로입니다.")

    return target


def rewrite_unchecked_paths(root, changes):
    """changes: [(old_rel, new_rel_or_None)] paths relative to media root."""
    state = load_sel()
    unchecked = state.get("unchecked", [])
    if not isinstance(unchecked, list):
        unchecked = []
    rewritten = []
    for entry in unchecked:
        value = entry
        for old_rel, new_rel in changes:
            old_full = root + "/" + old_rel.replace("\\", "/").strip("/")
            if value == old_full or value.startswith(old_full + "/"):
                if new_rel is None:
                    value = None
                else:
                    suffix = value[len(old_full):]
                    value = root + "/" + new_rel.replace("\\", "/").strip("/") + suffix
                break
        if value is not None and value not in rewritten:
            rewritten.append(value)
    save_sel({"unchecked": rewritten})


def rename_mp3_counterpart(rel, old_name, new_name, is_dir):
    """MV 항목의 이름이 바뀌면 mp3 쪽 짝도 함께 바꾼다.
    - 동영상 파일: 같은 폴더 구조의 '이름.mp3'
    - 폴더: mp3 쪽의 같은 이름 폴더
    결과 안내 문구(또는 None)를 반환하며, 실패해도 예외를 내지 않는다."""
    try:
        if is_dir:
            old_mp3, new_mp3 = old_name, new_name
        else:
            if os.path.splitext(old_name)[1].lower() not in VIDEO_EXTS:
                return None
            if os.path.splitext(new_name)[1].lower() not in VIDEO_EXTS:
                return None
            old_mp3 = os.path.splitext(old_name)[0] + ".mp3"
            new_mp3 = os.path.splitext(new_name)[0] + ".mp3"
        if old_mp3 == new_mp3:
            return None

        mp3_parent = safe_manage_dir("mp3", rel)
        src = os.path.join(mp3_parent, old_mp3)
        dst = os.path.join(mp3_parent, new_mp3)
        if os.path.islink(src) or not os.path.lexists(src):
            return None
        if is_dir != os.path.isdir(src):
            return None
        if os.path.lexists(dst):
            return "mp3 쪽에 같은 이름이 이미 있어 MP3는 바꾸지 않았습니다: " + new_mp3

        os.rename(src, dst)
        old_rel = (rel + "/" if rel else "") + old_mp3
        new_rel = (rel + "/" if rel else "") + new_mp3
        rewrite_unchecked_paths("mp3", [(old_rel, new_rel)])
        return "MP3도 함께 변경: " + new_mp3
    except Exception as e:
        return "MP3 이름 변경 실패: " + str(e)


def validate_manage_name(name):
    if (not isinstance(name, str) or not name or name in (".", "..")
        or "/" in name or "\\" in name or "\x00" in name):
        raise ValueError("항목 이름이 올바르지 않습니다.")
    return name


def video_sidecars(parent, filename):
    if os.path.splitext(filename)[1].lower() not in VIDEO_EXTS:
        return []
    stem = os.path.splitext(filename)[0]
    found = []
    for ext in (".smi", ".srt"):
        path = os.path.join(parent, stem + ext)
        if os.path.lexists(path):
            if os.path.islink(path) or not os.path.isfile(path):
                raise ValueError("자막 파일이 일반 파일이 아닙니다: " + os.path.basename(path))
            found.append(path)
    marker = os.path.join(parent, "." + filename + ".auto-mp3")
    if os.path.lexists(marker):
        if os.path.islink(marker) or not os.path.isfile(marker):
            raise ValueError("자동변환 표시 파일이 올바르지 않습니다.")
        found.append(marker)
    return found



MANAGER_HTML = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ggomtplayer 파일 관리</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#101012;color:#f4f4f5;font-family:Arial,sans-serif;padding:20px}
main{max-width:850px;margin:auto}
h2{margin-top:0}
.panel{background:#1b1b1e;border:1px solid #333;border-radius:12px;padding:16px;margin:14px 0}
button,select{background:#303035;color:white;border:1px solid #555;border-radius:7px;padding:11px;font-size:14px}
button{cursor:pointer}
button.primary{background:#3e6ae1;border-color:#3e6ae1}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.convert-option{display:inline-flex;align-items:center;gap:6px;color:#ddd;font-size:14px;padding:0 5px}
.convert-option input{width:16px;height:16px;accent-color:#3e6ae1}
select{min-width:130px}
.path{margin:14px 0;color:#aaa;overflow-wrap:anywhere}
.item{padding:13px 8px;border-bottom:1px solid #333;display:flex;gap:10px;align-items:center}
.item button{margin-left:auto}
.item .name{overflow-wrap:anywhere;flex:1;cursor:pointer;user-select:none;-webkit-user-select:none;touch-action:pan-y}
.item.folder-item .folder-name::before{content:"";display:inline-block;width:17px;height:14px;margin-right:9px;vertical-align:-2px;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='20' height='16' viewBox='0 0 20 16' fill='none' stroke='%238fa2b8' stroke-width='1.5' stroke-linejoin='round'%3E%3Cpath d='M1.5 4.5h6l2 2h9v7.2a.8.8 0 0 1-.8.8H2.3a.8.8 0 0 1-.8-.8z' fill='%2329333f'/%3E%3Cpath d='M1.5 4.5V2.8a.8.8 0 0 1 .8-.8h4.5l2 2h8.9a.8.8 0 0 1 .8.8v1.7'/%3E%3C/svg%3E");background-repeat:no-repeat;background-position:center;background-size:contain}
.item.parent-item{cursor:pointer;color:#b8c5d4;border-radius:6px}
.item.parent-item:hover{background:#252a31}
.item.parent-item .name{cursor:pointer}
.item.managed-selected{background:#263b68;border-radius:7px}
.item .select-mark{width:18px;height:18px;border:1px solid #888;border-radius:5px;flex:0 0 18px;display:inline-flex;align-items:center;justify-content:center;color:white}
.item.managed-selected .select-mark{background:#3e6ae1;border-color:#3e6ae1}
.toolbar #selectionCount{min-width:110px}
#status{white-space:pre-wrap;color:#9cc4ff;margin-top:12px}
progress{width:100%;height:18px;margin-top:12px}
.small{color:#999;font-size:13px;line-height:1.5}
a{color:#9bb8ff}
input.pin{background:#0d0d0f;color:#fff;border:1px solid #555;border-radius:7px;padding:11px;font-size:18px;width:180px;letter-spacing:4px}
.warn{background:#4a3410;border:1px solid #a8741a;color:#ffd58a;border-radius:10px;padding:12px 14px;margin:14px 0;line-height:1.5}
.msg{margin-top:10px;color:#ff9b9b;white-space:pre-wrap}
.panel h3{margin-top:0}
input.text{background:#0d0d0f;color:#fff;border:1px solid #555;border-radius:7px;padding:11px;font-size:15px;width:min(360px,100%)}
.wifi-item{padding:11px 10px;border:1px solid #333;border-radius:8px;margin:5px 0;cursor:pointer;display:flex;gap:10px;align-items:center}
.wifi-item:hover{background:#252a31}
.wifi-item.on{background:#263b68;border-color:#3e6ae1}
.wifi-item .meta{margin-left:auto;color:#aaa;font-size:12px;white-space:nowrap}
</style>
</head>
<body>
<main>
<h2>ggomtplayer 파일 관리</h2>
<div id="pinGate" class="panel" hidden>
  <h3>PIN 입력</h3>
  <div class="small">
    파일 관리(업로드·삭제·이름 변경·이동)는 PIN 을 입력해야 쓸 수 있습니다.<br>
    처음 설치했을 때 PIN 은 <b>123456</b> 입니다.
  </div>
  <form class="toolbar" style="margin-top:12px" onsubmit="submitPin(event)">
    <input id="pinInput" class="pin" type="password" inputmode="numeric" pattern="[0-9]*"
      maxlength="6" autocomplete="off" placeholder="숫자 6자리">
    <button class="primary" type="submit">확인</button>
  </form>
  <div id="pinMsg" class="msg"></div>
  <div class="small" style="margin-top:14px"><a href="/">미디어 플레이어로 돌아가기</a></div>
</div>
<div id="defaultPinWarn" class="warn" hidden>
  ⚠️ 기본 PIN(123456)을 쓰고 있습니다. 핫스팟에는 비밀번호가 없어서, 차 근처의 누구나
  이 PIN 으로 파일을 지우거나 올릴 수 있습니다. <b>PIN 변경</b> 을 눌러 바꿔 주세요.
</div>
<div id="managerApp" hidden>
<div id="pinPanel" class="panel" hidden>
  <h3>PIN 변경</h3>
  <div class="toolbar">
    <input id="pinCur" class="pin" type="password" inputmode="numeric" pattern="[0-9]*"
      maxlength="6" autocomplete="off" placeholder="지금 PIN">
    <input id="pinNew" class="pin" type="password" inputmode="numeric" pattern="[0-9]*"
      maxlength="6" autocomplete="off" placeholder="새 PIN">
    <input id="pinNew2" class="pin" type="password" inputmode="numeric" pattern="[0-9]*"
      maxlength="6" autocomplete="off" placeholder="새 PIN 확인">
    <button class="primary" onclick="changePin()">변경</button>
    <button onclick="togglePinPanel(false)">닫기</button>
  </div>
  <div class="small" style="margin-top:8px">새 PIN 은 숫자 6자리입니다. 잊으면 SSH 로 초기화해야 하니 적어 두세요.</div>
  <div id="pinChangeMsg" class="msg"></div>
</div>
<div id="wifiPanel" class="panel" hidden>
  <h3>집 Wi-Fi 바꾸기</h3>
  <div id="wifiStatus" class="small">불러오는 중...</div>
  <div class="small" style="margin-top:10px">
    이사하거나 공유기를 바꿨을 때 씁니다. <b>새 집에서</b> 휴대폰을 핫스팟에 연결한 상태로 하세요.<br>
    • 5GHz Wi-Fi 는 쓸 수 없습니다 (2.4GHz 만 목록에 나옵니다).<br>
    • 저장하면 <b>기존 집 Wi-Fi 설정은 지워지고</b>, 핫스팟 채널이 새 Wi-Fi 채널로 바뀝니다.
      공유기의 2.4GHz 채널은 "자동" 이 아닌 고정값으로 두세요.<br>
    • 저장하면 Pi 가 다시 시작합니다 (약 2분). 그동안 핫스팟이 꺼집니다.
  </div>
  <div class="toolbar" style="margin-top:12px">
    <button onclick="scanWifi()">주변 Wi-Fi 검색</button>
    <button onclick="toggleWifiPanel(false)">닫기</button>
  </div>
  <div id="wifiList" style="margin-top:10px"></div>
  <div class="toolbar" style="margin-top:10px">
    <input id="wifiSsid" class="text" type="text" autocomplete="off" placeholder="Wi-Fi 이름 (목록에서 고르거나 직접 입력)">
    <input id="wifiChannel" type="hidden">
  </div>
  <div class="toolbar" style="margin-top:8px">
    <input id="wifiPass" class="text" type="password" autocomplete="off" placeholder="Wi-Fi 비밀번호">
    <label class="convert-option"><input type="checkbox" onchange="document.getElementById('wifiPass').type = this.checked ? 'text' : 'password'"> 비밀번호 보기</label>
  </div>
  <div class="toolbar" style="margin-top:10px">
    <button class="primary" onclick="saveWifi()">저장하고 다시 시작</button>
  </div>
  <div id="wifiMsg" class="msg"></div>
</div>
<div id="netlogPanel" class="panel" hidden>
  <h3>진단 기록</h3>
  <div class="small">
    차에서 핫스팟에 있었던 일(차가 찾은 주소, 인터넷 확인 응답, 막힌 접속, 연결·끊김)입니다.
    전원이 꺼져도 남습니다. 문제를 물어볼 때 이 내용을 함께 보내 주세요.<br>
    시각은 Pi 에 시계 전지가 없어 틀릴 수 있으니 <b>부팅+초</b> 를 기준으로 보세요.
  </div>
  <div class="toolbar" style="margin-top:12px">
    <button onclick="loadNetlog()">새로고침</button>
    <button onclick="copyNetlog()">복사</button>
    <button onclick="clearNetlog()">지우기</button>
    <button onclick="toggleNetlogPanel(false)">닫기</button>
  </div>
  <div id="netlogMsg" class="msg"></div>
  <pre id="netlogText" style="margin-top:10px;max-height:60vh;overflow:auto;white-space:pre-wrap;word-break:break-all;font-size:12px;line-height:1.45"></pre>
</div>
<div class="panel">
  <div class="toolbar">
    <select id="root" onchange="changeRoot()">
      <option value="MV">MV - 동영상</option>
      <option value="mp3">mp3 - 음악</option>
    </select>
    <button onclick="newFolder()">＋ 새 폴더</button>
    <button class="primary" onclick="document.getElementById('files').click()">파일 업로드</button>
    <label class="convert-option">
      <input type="checkbox" id="autoConvert">
      mp3 자동변환
    </label>
    <button onclick="refresh()">새로고침</button>
    <button onclick="togglePinPanel(true)">PIN 변경</button>
    <button onclick="toggleWifiPanel(true)">집 Wi-Fi</button>
    <button onclick="toggleNetlogPanel(true)">진단 기록</button>
    <span id="selectionCount" class="small">항목을 길게 눌러 선택</span>
    <button id="moveBtn" onclick="moveSelected()" hidden>이동</button>
    <button id="renameBtn" onclick="renameSelected()" hidden>이름 변경</button>
    <button id="deleteBtn" class="primary" onclick="deleteSelected()" hidden>삭제</button>
    <button id="cancelSelectBtn" onclick="clearManagementSelection()" hidden>선택 취소</button>
    <input id="files" type="file" multiple hidden
      accept=".mp4,.webm,.mp3,.flac,.wav,.m4a,.ogg"
      onchange="uploadFiles(this.files)">
  </div>
  <div class="path" id="path">/MV</div>
  <div class="small">
    MV에는 MP4·WEBM 동영상을, mp3에는 음악 파일을 업로드하세요.
    MV 동영상은 'mp3 자동변환'을 체크한 경우에만 MP3가 생성됩니다.
  </div>
</div>
<div class="panel">
  <div id="listing">불러오는 중...</div>
  <progress id="progress" value="0" max="100" hidden></progress>
  <div id="status"></div>
</div>
<div class="small">
  <a href="/">미디어 플레이어로 돌아가기</a>
</div>
</div>
</main>
<script>
const TOKEN_KEY = "ggomt_manage_token";
let authToken = sessionStorage.getItem(TOKEN_KEY) || "";

function setToken(token){
  authToken = token || "";
  if(authToken) sessionStorage.setItem(TOKEN_KEY, authToken);
  else sessionStorage.removeItem(TOKEN_KEY);
}

function showGate(message){
  setToken("");
  document.getElementById("managerApp").hidden = true;
  document.getElementById("defaultPinWarn").hidden = true;
  document.getElementById("pinGate").hidden = false;
  document.getElementById("pinMsg").textContent = message || "";
  const input = document.getElementById("pinInput");
  input.value = "";
  input.focus();
}

function showApp(isDefault){
  document.getElementById("pinGate").hidden = true;
  document.getElementById("managerApp").hidden = false;
  document.getElementById("defaultPinWarn").hidden = !isDefault;
}

async function readJson(r){
  try{ return await r.json(); }catch(e){ return {}; }
}

// 파일 관리 API 호출: PIN 토큰을 붙이고, 401 이면 PIN 입력 화면으로
async function apiFetch(url, options){
  const opts = Object.assign({}, options || {});
  opts.headers = Object.assign({"X-GGOMT-Token": authToken}, opts.headers || {});
  const r = await fetch(url, opts);
  if(r.status === 401){
    showGate("PIN 을 다시 입력해 주세요.");
    throw new Error("PIN 확인이 필요합니다.");
  }
  return r;
}

async function submitPin(e){
  e.preventDefault();
  const input = document.getElementById("pinInput");
  const msg = document.getElementById("pinMsg");
  const pin = input.value.trim();
  if(!/^[0-9]{6}$/.test(pin)){
    msg.textContent = "PIN 은 숫자 6자리입니다.";
    return;
  }
  msg.textContent = "확인 중...";
  try{
    const r = await fetch("/api/pin/login",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({pin:pin})
    });
    const d = await readJson(r);
    if(!r.ok){
      msg.textContent = d.error || "PIN 을 확인하지 못했습니다.";
      input.value = "";
      input.focus();
      return;
    }
    msg.textContent = "";
    setToken(d.token);
    showApp(d.is_default);
    syncAutoConvertControl();
    refresh();
  }catch(err){
    msg.textContent = "Pi 에 연결하지 못했습니다 (" + err.message + "). " +
      "핫스팟(Wi-Fi)에 연결되어 있는지 확인하고 다시 시도하세요.";
  }
}

function togglePinPanel(open){
  document.getElementById("pinPanel").hidden = !open;
  document.getElementById("pinChangeMsg").textContent = "";
  ["pinCur","pinNew","pinNew2"].forEach(id => document.getElementById(id).value = "");
  if(open) document.getElementById("pinCur").focus();
}

async function changePin(){
  const cur = document.getElementById("pinCur").value.trim();
  const n1 = document.getElementById("pinNew").value.trim();
  const n2 = document.getElementById("pinNew2").value.trim();
  const msg = document.getElementById("pinChangeMsg");
  if(!/^[0-9]{6}$/.test(cur)){ msg.textContent = "지금 PIN(숫자 6자리)을 입력하세요."; return; }
  if(!/^[0-9]{6}$/.test(n1)){ msg.textContent = "새 PIN 은 숫자 6자리여야 합니다."; return; }
  if(n1 !== n2){ msg.textContent = "새 PIN 과 새 PIN 확인이 서로 다릅니다."; return; }
  if(n1 === "123456"){ msg.textContent = "기본 PIN(123456)과 다른 번호를 쓰세요."; return; }
  msg.textContent = "변경 중...";
  try{
    const r = await apiFetch("/api/manage/pin",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({current:cur,new_pin:n1})
    });
    const d = await readJson(r);
    if(!r.ok){ msg.textContent = d.error || "PIN 을 바꾸지 못했습니다."; return; }
    setToken(d.token);
    togglePinPanel(false);
    showApp(false);
    document.getElementById("status").textContent =
      "PIN 을 바꿨습니다. 새 PIN 을 잊지 않게 적어 두세요.";
  }catch(e){
    if(document.getElementById("pinGate").hidden) msg.textContent = "오류: " + e.message;
  }
}

// ---- 진단 기록 ----
function toggleNetlogPanel(open){
  document.getElementById("netlogPanel").hidden = !open;
  document.getElementById("netlogMsg").textContent = "";
  if(open) loadNetlog();
}

async function loadNetlog(){
  const pre = document.getElementById("netlogText");
  const msg = document.getElementById("netlogMsg");
  msg.textContent = "불러오는 중...";
  msg.style.color = "";
  try{
    const r = await apiFetch("/api/manage/netlog");
    if(!r.ok){
      const d = await readJson(r);
      throw new Error(d.error || "기록을 불러오지 못했습니다.");
    }
    const t = await r.text();
    pre.textContent = t || "(기록이 없습니다)";
    pre.scrollTop = pre.scrollHeight;
    msg.textContent = t ? (t.split("\n").length - 1) + "줄" : "";
    msg.style.color = "#9aa0a6";
  }catch(e){
    msg.textContent = e.message;
    msg.style.color = "#ff8a80";
  }
}

async function copyNetlog(){
  const t = document.getElementById("netlogText").textContent;
  const msg = document.getElementById("netlogMsg");
  try{
    await navigator.clipboard.writeText(t);
    msg.textContent = "복사했습니다.";
  }catch(e){
    // http 주소에서는 클립보드 API 가 막힐 수 있다: 글자를 선택해 둔다
    const range = document.createRange();
    range.selectNodeContents(document.getElementById("netlogText"));
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    msg.textContent = "전체를 선택했습니다. 길게 눌러 복사하세요.";
  }
}

async function clearNetlog(){
  if(!confirm("진단 기록을 모두 지울까요?")) return;
  const r = await apiFetch("/api/manage/netlog/clear", {method: "POST"});
  if(r.ok) loadNetlog();
}

// ---- 집 Wi-Fi 바꾸기 ----
function toggleWifiPanel(open){
  document.getElementById("wifiPanel").hidden = !open;
  document.getElementById("wifiMsg").textContent = "";
  document.getElementById("wifiMsg").style.color = "";
  if(open){
    document.getElementById("wifiList").innerHTML = "";
    document.getElementById("wifiSsid").value = "";
    document.getElementById("wifiPass").value = "";
    document.getElementById("wifiChannel").value = "";
    loadWifiStatus();
  }
}

async function loadWifiStatus(){
  const box = document.getElementById("wifiStatus");
  box.textContent = "불러오는 중...";
  try{
    const r = await apiFetch("/api/manage/wifi");
    const d = await readJson(r);
    if(!r.ok) throw new Error(d.error || "상태를 불러오지 못했습니다.");
    const lines = [];
    lines.push("지금 연결된 집 Wi-Fi: " + (d.connected
      ? d.connected + (d.channel ? " (채널 " + d.channel + ")" : "") + (d.address ? ", 주소 " + d.address : "")
      : "없음"));
    lines.push("저장된 집 Wi-Fi: " + (d.saved && d.saved.length ? d.saved.join(", ") : "없음"));
    if(d.ap_ssid) lines.push("핫스팟: " + d.ap_ssid + (d.ap_channel ? " (채널 " + d.ap_channel + ")" : ""));
    box.textContent = lines.join("\n");
    box.style.whiteSpace = "pre-wrap";
  }catch(e){
    if(!document.getElementById("pinGate").hidden) return;
    box.textContent = "오류: " + e.message;
  }
}

async function scanWifi(){
  const list = document.getElementById("wifiList");
  list.textContent = "검색 중... (10초쯤 걸립니다)";
  try{
    const r = await apiFetch("/api/manage/wifi/scan");
    const d = await readJson(r);
    if(!r.ok) throw new Error(d.error || "검색하지 못했습니다.");
    list.innerHTML = "";
    if(!d.networks || !d.networks.length){
      list.textContent = "2.4GHz Wi-Fi 를 찾지 못했습니다. 공유기 근처에서 다시 검색하거나 이름을 직접 입력하세요.";
      return;
    }
    d.networks.forEach(n => {
      const item = document.createElement("div");
      item.className = "wifi-item";
      const name = document.createElement("span");
      name.textContent = (n.secured ? "🔒 " : "") + n.ssid;
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = "채널 " + n.channel + " · 신호 " + n.signal + "%";
      item.appendChild(name);
      item.appendChild(meta);
      item.onclick = () => {
        [...list.children].forEach(c => c.classList.remove("on"));
        item.classList.add("on");
        document.getElementById("wifiSsid").value = n.ssid;
        document.getElementById("wifiChannel").value = String(n.channel);
        document.getElementById("wifiPass").focus();
      };
      list.appendChild(item);
    });
  }catch(e){
    if(!document.getElementById("pinGate").hidden) return;
    list.textContent = "오류: " + e.message;
  }
}

async function saveWifi(){
  const ssid = document.getElementById("wifiSsid").value;
  const pass = document.getElementById("wifiPass").value;
  const chInput = document.getElementById("wifiChannel");
  const msg = document.getElementById("wifiMsg");
  // 목록에서 고른 뒤 이름을 고쳤으면 채널을 모른다
  const picked = document.querySelector("#wifiList .wifi-item.on span");
  let channel = chInput.value;
  if(!picked || picked.textContent.replace(/^🔒 /, "") !== ssid) channel = "";
  if(!ssid.trim()){ msg.textContent = "Wi-Fi 이름을 고르거나 입력하세요."; return; }
  if(pass && (pass.length < 8 || pass.length > 64)){ msg.textContent = "Wi-Fi 비밀번호는 8~63자입니다."; return; }
  let warn = "'" + ssid + "' 로 바꾸고 Pi 를 다시 시작할까요?\n기존 집 Wi-Fi 설정은 지워집니다.";
  if(!channel) warn += "\n\n목록에서 고르지 않아 채널을 모릅니다. 핫스팟 채널은 그대로 두니, 새 Wi-Fi 채널이 다르면 핫스팟이 불안정할 수 있습니다.";
  if(!pass) warn += "\n\n비밀번호 없이 저장합니다 (비밀번호 없는 Wi-Fi 일 때만).";
  if(!confirm(warn)) return;
  msg.textContent = "저장 중...";
  try{
    const r = await apiFetch("/api/manage/wifi", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ssid: ssid, password: pass, channel: channel ? parseInt(channel, 10) : null})
    });
    const d = await readJson(r);
    if(!r.ok){ msg.textContent = d.error || "저장하지 못했습니다."; return; }
    msg.style.color = "#9cc4ff";
    msg.textContent = "저장했습니다. Pi 가 다시 시작합니다 (약 2분).\n" +
      (d.ap_channel_changed ? "핫스팟 채널: " + d.channel + "\n" : "") +
      "다시 켜지면 휴대폰을 핫스팟에 다시 연결하고, 이 화면의 '집 Wi-Fi' 에서 연결됐는지 확인하세요.";
  }catch(e){
    if(!document.getElementById("pinGate").hidden) return;
    msg.textContent = "오류: " + e.message;
  }
}

async function startManager(){
  if(!authToken){ showGate(""); return; }
  try{
    const r = await apiFetch("/api/manage/pin");
    const d = await readJson(r);
    showApp(d.is_default);
    syncAutoConvertControl();
    refresh();
  }catch(e){
    // 토큰이 만료되었으면 apiFetch 가 이미 PIN 입력 화면을 띄웠다
    if(document.getElementById("pinGate").hidden){
      showGate("서버에 연결하지 못했습니다: " + e.message);
    }
  }
}

let currentRoot = "MV";
let currentDir = "";
let selectedItems = new Set();
let longPressTimer = null;
let longPressTriggered = false;

function showPath(){
  document.getElementById("path").textContent =
    "/" + currentRoot + (currentDir ? "/" + currentDir : "");
  updateManagementActions();
}

function syncAutoConvertControl(){
  const checkbox = document.getElementById("autoConvert");
  if(!checkbox) return;
  checkbox.disabled = currentRoot !== "MV";
  if(currentRoot !== "MV") checkbox.checked = false;
}

function changeRoot(){
  currentRoot = document.getElementById("root").value;
  currentDir = "";
  clearManagementSelection();
  syncAutoConvertControl();
  refresh();
}

function updateManagementActions(){
  const count = selectedItems.size;
  document.getElementById("selectionCount").textContent =
    count ? count + "개 선택됨" : "항목을 길게 눌러 선택";
  document.getElementById("moveBtn").hidden = !count;
  document.getElementById("renameBtn").hidden = count !== 1;
  document.getElementById("deleteBtn").hidden = !count;
  document.getElementById("cancelSelectBtn").hidden = !count;
}

function clearManagementSelection(){
  selectedItems.clear();
  document.querySelectorAll(".item.managed-selected").forEach(el => {
    el.classList.remove("managed-selected");
    const mark = el.querySelector(".select-mark");
    if(mark) mark.textContent = "";
  });
  updateManagementActions();
}

function toggleManagementSelection(name, div){
  if(selectedItems.has(name)){
    selectedItems.delete(name);
    div.classList.remove("managed-selected");
    const mark = div.querySelector(".select-mark");
    if(mark) mark.textContent = "";
  }else{
    selectedItems.add(name);
    div.classList.add("managed-selected");
    const mark = div.querySelector(".select-mark");
    if(mark) mark.textContent = "✓";
  }
  updateManagementActions();
}

async function refresh(){
  clearManagementSelection();
  showPath();
  const listing = document.getElementById("listing");
  listing.textContent = "불러오는 중...";
  try{
    const q = new URLSearchParams({root:currentRoot,dir:currentDir});
    const r = await apiFetch("/api/manage/list?" + q);
    const data = await r.json();
    if(!r.ok) throw new Error(data.error || "목록을 불러오지 못했습니다.");
    listing.innerHTML = "";

    if(currentDir){
      addItem("↩ 상위 폴더", "", true, () => {
        const a = currentDir.split("/");
        a.pop();
        currentDir = a.join("/");
        refresh();
      }, false);
    }
    data.folders.forEach(name => {
      addItem(name, name, true, () => {
        currentDir = currentDir ? currentDir + "/" + name : name;
        refresh();
      });
    });
    data.files.forEach(name => addItem("📄 " + name, name, false));
    if(!data.folders.length && !data.files.length){
      listing.textContent = "이 폴더는 비어 있습니다.";
    }
  }catch(e){
    listing.textContent = "오류: " + e.message;
  }
}

function addItem(label, name, folder, action, selectable=true){
  const div = document.createElement("div");
  div.className = "item";

  if(selectable){
    const mark = document.createElement("span");
    mark.className = "select-mark";
    mark.setAttribute("aria-hidden","true");
    div.appendChild(mark);

    const span = document.createElement("span");
    span.className = "name" + (folder ? " folder-name" : "");
    span.textContent = label;
    div.classList.toggle("folder-item", !!folder);
    div.appendChild(span);

    const begin = (e) => {
      if(e.type === "mousedown" && e.button !== 0) return;
      longPressTriggered = false;
      clearTimeout(longPressTimer);
      longPressTimer = setTimeout(() => {
        longPressTriggered = true;
        if(!selectedItems.has(name)) toggleManagementSelection(name, div);
      }, 550);
    };
    const cancel = () => clearTimeout(longPressTimer);
    div.addEventListener("touchstart", begin, {passive:true});
    div.addEventListener("touchend", cancel);
    div.addEventListener("touchmove", cancel);
    div.addEventListener("touchcancel", cancel);
    div.addEventListener("mousedown", begin);
    div.addEventListener("mouseup", cancel);
    div.addEventListener("mouseleave", cancel);
    div.addEventListener("contextmenu", e => {
      e.preventDefault();
      if(!selectedItems.has(name)) toggleManagementSelection(name, div);
    });
    div.addEventListener("click", e => {
      if(longPressTriggered){
        e.preventDefault();
        e.stopPropagation();
        longPressTriggered = false;
        return;
      }
      if(selectedItems.size){
        toggleManagementSelection(name, div);
      }else if(folder && action){
        action();
      }
    });
  }else{
    const span = document.createElement("span");
    span.className = "name";
    span.textContent = label;
    div.appendChild(span);
    if(action){
      div.classList.add("parent-item");
      div.setAttribute("role", "button");
      div.tabIndex = 0;
      div.addEventListener("click", action);
      div.addEventListener("keydown", e => {
        if(e.key === "Enter" || e.key === " "){
          e.preventDefault();
          action();
        }
      });
    }
  }
  document.getElementById("listing").appendChild(div);
}

async function postManage(endpoint, payload){
  const r = await apiFetch(endpoint,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify(payload)
  });
  const data = await r.json();
  if(!r.ok) throw new Error(data.error || "요청에 실패했습니다.");
  return data;
}

async function deleteSelected(){
  const items = Array.from(selectedItems);
  if(!items.length) return;
  const message = items.map(name => "• " + name).join("\n") +
    "\n\n선택한 항목과 폴더 안의 모든 내용이 삭제됩니다.\n정말 삭제하시겠습니까?";
  if(!confirm(message)) return;
  const status = document.getElementById("status");
  try{
    const data = await postManage("/api/manage/delete",{
      root:currentRoot,dir:currentDir,items:items
    });
    let result = "삭제 완료: " + data.deleted.length + "개";
    if(data.errors && data.errors.length){
      result += "\n삭제하지 못한 항목:\n" +
        data.errors.map(x => x.name + ": " + x.error).join("\n");
    }
    status.textContent = result;
    refresh();
  }catch(e){status.textContent = "삭제 오류: " + e.message;}
}

async function renameSelected(){
  const items = Array.from(selectedItems);
  if(items.length !== 1) return;
  const oldName = items[0];
  const newName = prompt("새 이름을 입력하세요.",oldName);
  if(!newName || newName === oldName) return;
  try{
    const data = await postManage("/api/manage/rename",{
      root:currentRoot,dir:currentDir,name:oldName,new_name:newName
    });
    document.getElementById("status").textContent =
      "이름 변경 완료: " + data.name + (data.mp3 ? "\n" + data.mp3 : "");
    refresh();
  }catch(e){document.getElementById("status").textContent = "이름 변경 오류: " + e.message;}
}

async function moveSelected(){
  const items = Array.from(selectedItems);
  if(!items.length) return;
  const destination = prompt(
    "이동할 폴더 경로를 입력하세요.\n현재 " + currentRoot +
    " 폴더 기준 상대 경로입니다.\n최상위 폴더로 이동하려면 비워 두세요.",
    currentDir
  );
  if(destination === null) return;
  try{
    const data = await postManage("/api/manage/move",{
      root:currentRoot,dir:currentDir,items:items,destination:destination
    });
    let msg = "이동 완료: " + data.moved.length + "개";
    if(data.errors && data.errors.length){
      msg += "\n이동하지 못한 항목:\n" +
        data.errors.map(x => x.name + ": " + x.error).join("\n");
    }
    document.getElementById("status").textContent = msg;
    currentDir = destination.replace(/\\/g,"/").replace(/^\/+|\/+$/g,"");
    refresh();
  }catch(e){document.getElementById("status").textContent = "이동 오류: " + e.message;}
}

async function newFolder(){
  const name = prompt("새 폴더 이름을 입력하세요.");
  if(!name) return;
  const status = document.getElementById("status");
  try{
    const r = await apiFetch("/api/manage/folder",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({root:currentRoot,dir:currentDir,name:name})
    });
    const d = await r.json();
    if(!r.ok) throw new Error(d.error || "폴더 생성 실패");
    status.textContent = "폴더를 만들었습니다.";
    refresh();
  }catch(e){status.textContent = "오류: " + e.message;}
}

function uploadOne(file, autoConvert){
  return new Promise((resolve,reject)=>{
    const q = new URLSearchParams({
      root:currentRoot,
      dir:currentDir,
      auto_convert:autoConvert ? "1" : "0"
    });
    const xhr = new XMLHttpRequest();
    xhr.open("POST","/api/manage/upload?" + q);
    xhr.setRequestHeader("X-File-Name",encodeURIComponent(file.name));
    xhr.setRequestHeader("Content-Type","application/octet-stream");
    xhr.setRequestHeader("X-GGOMT-Token",authToken);
    xhr.upload.onprogress = e => {
      if(e.lengthComputable){
        document.getElementById("progress").value =
          Math.round(e.loaded/e.total*100);
      }
    };
    xhr.onload = ()=>{
      let d={};
      try{d=JSON.parse(xhr.responseText);}catch(e){}
      if(xhr.status===401){
        showGate("PIN 을 다시 입력해 주세요.");
        reject(new Error("PIN 확인이 필요합니다."));
        return;
      }
      if(xhr.status>=200 && xhr.status<300) resolve(d);
      else reject(new Error(d.error || file.name + " 업로드 실패"));
    };
    xhr.onerror = ()=>reject(new Error("네트워크 오류: " + file.name));
    xhr.send(file);
  });
}

async function uploadFiles(files){
  const list = Array.from(files || []);
  if(!list.length) return;

  const status = document.getElementById("status");
  const progress = document.getElementById("progress");
  const autoConvert =
    currentRoot === "MV" &&
    document.getElementById("autoConvert").checked;

  progress.hidden = false;
  progress.value = 0;

  for(let i=0;i<list.length;i++){
    status.textContent = "업로드 중 ("+(i+1)+"/"+list.length+"): "+list[i].name;
    try{
      const result = await uploadOne(list[i], autoConvert);
      status.textContent += " 완료";
      if(result.auto_convert_queued){
        status.textContent += " (MP3 변환 대기)";
      }
    }catch(e){
      status.textContent += "\n오류: " + e.message;
      break;
    }
  }

  progress.hidden = true;
  document.getElementById("files").value = "";
  refresh();
}

startManager();
</script>
</body>
</html>"""



DASHCAM_HTML = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ggomtplayer 블랙박스</title>
<style>
:root{
  --bg:#000000;
  --surface:#141416;
  --btn:#222225;
  --btn-hover:#2c2c30;
  --border:#2e2e32;
  --tesla-blue:#3e6ae1;
  --text-primary:#f4f4f5;
  --text-secondary:#8e8e93;
  --text-muted:#5c5c61;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;margin:0;padding:0}
[hidden]{display:none !important}
html,body{height:100%;height:100dvh;max-height:100dvh}
body{
  background:var(--bg);
  color:var(--text-primary);
  font-family:"Gotham SSm",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  display:flex;
  flex-direction:column;
  overflow:hidden;
  letter-spacing:-0.01em;
}
header{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:8px;
  background:var(--surface);
  padding:10px 14px;
  border-bottom:1px solid var(--border);
  flex-shrink:0;
}
.group{display:flex;align-items:center;gap:6px}
.ctrl,button,select{
  height:42px;
  padding:0 13px;
  background:var(--btn);
  color:var(--text-primary);
  border:1px solid transparent;
  border-radius:8px;
  font-size:13px;
  font-weight:500;
  font-family:inherit;
  cursor:pointer;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:6px;
  white-space:nowrap;
  text-decoration:none;
  transition:background .15s ease, color .15s ease;
  user-select:none;
}
.ctrl:hover,button:hover{background:var(--btn-hover)}
.ctrl:active,button:active{opacity:0.8}
.ctrl.active,button.on,button.primary{background:var(--tesla-blue);color:#ffffff}
select{padding:0 10px}
.ctrl svg,button svg{
  width:16px;height:16px;stroke:currentColor;fill:none;stroke-width:1.8;
  stroke-linecap:round;stroke-linejoin:round;flex-shrink:0;
}
.track-pill{
  flex:1;
  min-width:120px;
  max-width:460px;
  height:42px;
  padding:0 14px;
  background:#0c0c0e;
  border:1px solid var(--border);
  border-radius:8px;
  display:flex;
  align-items:center;
  gap:10px;
  font-size:13px;
  overflow:hidden;
}
.track-pill .dot{width:7px;height:7px;border-radius:50%;background:var(--tesla-blue);flex-shrink:0}
.track-pill .name{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.warnbar{
  background:#3a2a0c;
  color:#ffd58a;
  border-bottom:1px solid #6b4c14;
  padding:9px 14px;
  font-size:13px;
  line-height:1.45;
  flex-shrink:0;
}
.warnbar a{color:#ffe2a8}
.gate-wrap{flex:1;display:flex;align-items:center;justify-content:center;padding:20px}
.panel{
  background:var(--surface);
  border:1px solid var(--border);
  border-radius:12px;
  padding:22px;
  width:100%;
  max-width:440px;
}
.panel h3{font-size:17px;margin-bottom:10px}
.small{color:var(--text-secondary);font-size:12px;line-height:1.55}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
input.pin{
  height:42px;background:#0c0c0e;color:#fff;border:1px solid var(--border);border-radius:8px;
  padding:0 12px;font-size:18px;width:170px;letter-spacing:4px;font-family:inherit;
}
input.pin:focus{outline:none;border-color:var(--tesla-blue)}
input.pin::placeholder{letter-spacing:0;font-size:14px;color:var(--text-muted)}
.msg{margin-top:10px;color:#ff9b9b;font-size:13px;white-space:pre-wrap}
.workspace{display:flex;flex:1;min-height:0;overflow:hidden;background:var(--bg)}
#viewer{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column;background:#000}
#videos{flex:1;min-height:0;display:grid;gap:2px;background:#000}
#videos.grid{grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr}
#videos.single{grid-template-columns:1fr;grid-template-rows:1fr}
.placeholder{
  grid-column:1 / -1;grid-row:1 / -1;display:flex;align-items:center;justify-content:center;
  color:var(--text-muted);font-size:14px;
}
.cell{position:relative;background:#000;cursor:pointer;min-height:0;overflow:hidden}
.cell video{width:100%;height:100%;display:block;object-fit:contain;background:#000}
.cam{
  position:absolute;left:8px;top:8px;background:rgba(0,0,0,.6);color:#fff;
  padding:3px 9px;border-radius:6px;font-size:11px;font-weight:600;letter-spacing:.02em;
}
.none{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:var(--text-muted);font-size:13px}
.bar{
  display:flex;align-items:center;gap:6px;flex-wrap:wrap;
  padding:8px 12px;background:var(--surface);border-top:1px solid var(--border);flex-shrink:0;
}
#seek{flex:1;min-width:120px;accent-color:var(--tesla-blue);height:28px;cursor:pointer}
.clock{font-size:15px;font-weight:600;font-variant-numeric:tabular-nums;min-width:74px;text-align:right}
.seginfo{font-size:11px;color:var(--text-secondary);font-variant-numeric:tabular-nums;min-width:40px}
.tools{
  display:flex;align-items:center;gap:10px;padding:0 12px 10px;
  background:var(--surface);flex-shrink:0;min-width:0;
}
.tabs{display:flex;gap:5px;flex-wrap:wrap}
.tools .tabs button,.drawer-top .tabs button{height:32px;padding:0 10px;font-size:12px}
.segs{display:flex;gap:4px;overflow-x:auto;flex:1;min-width:0;padding-bottom:2px}
.segs button{height:32px;padding:0 9px;font-size:12px;flex-shrink:0;font-variant-numeric:tabular-nums}
.segs::-webkit-scrollbar{height:4px}
.segs::-webkit-scrollbar-thumb{background:#323236;border-radius:2px}
aside{
  width:340px;background:var(--surface);border-left:1px solid var(--border);
  display:flex;flex-direction:column;overflow:hidden;
}
.drawer-top{padding:12px 12px 10px;border-bottom:1px solid var(--border)}
#list{flex:1;overflow-y:auto;padding:8px;display:flex;flex-direction:column;gap:2px}
#list::-webkit-scrollbar{width:4px}
#list::-webkit-scrollbar-thumb{background:#323236;border-radius:2px}
.ev{
  min-height:56px;padding:8px 10px;border-radius:8px;cursor:pointer;
  display:flex;align-items:center;gap:10px;transition:background .12s ease;
}
.ev:hover{background:var(--btn)}
.ev.on{background:rgba(62,106,225,0.16)}
.ev img{width:64px;height:48px;object-fit:cover;border-radius:6px;background:#0c0c0e;flex:0 0 64px}
.evtime{font-size:14px;font-weight:600;font-variant-numeric:tabular-nums}
.ev.on .evtime{color:#ffffff}
.evsub{font-size:11px;color:var(--text-secondary);margin-top:3px;line-height:1.35}
.empty{padding:40px 16px;text-align:center;font-size:13px;color:var(--text-muted);line-height:1.5}
.drawer-foot{padding:10px 12px 12px;border-top:1px solid var(--border);display:flex;flex-direction:column;gap:8px}
.drawer-foot button{height:36px}
@media (orientation: portrait) and (max-width: 900px){
  header{padding:8px 10px;gap:6px;flex-wrap:wrap}
  header .group{flex-wrap:wrap;gap:5px}
  .ctrl,button,select{height:36px;padding:0 9px;font-size:12px}
  .track-pill{order:3;flex:1 1 100%;max-width:100%;height:36px}
  .workspace{flex-direction:column}
  #viewer{flex:none;height:58%;min-height:260px}
  .tools{flex-wrap:wrap}
  aside{width:100%;flex:1;border-left:none;border-top:1px solid var(--border)}
}
@media (orientation: landscape) and (max-width: 860px){
  header{padding:8px 10px;gap:6px}
  .ctrl,button,select{padding:0 9px;font-size:12px}
  aside{width:40%;min-width:230px}
}
</style>
</head>
<body>
<header>
  <div class="group">
    <a class="ctrl" href="/?root=mp3">음악 MP3</a>
    <a class="ctrl" href="/?root=MV">동영상 MV</a>
    <a class="ctrl active" href="/dashcam">블랙박스</a>
  </div>
  <div class="track-pill">
    <span class="dot"></span>
    <span id="evTitle" class="name">목록에서 영상을 고르세요</span>
  </div>
  <div class="group">
    <button onclick="start()" title="목록 새로고침">
      <svg viewBox="0 0 24 24"><polyline points="23 4 23 10 17 10"></polyline><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path></svg>
      <span>새로고침</span>
    </button>
  </div>
</header>
<div id="defaultPinWarn" class="warnbar" hidden>
  ⚠️ 기본 PIN(123456)을 쓰고 있습니다. 핫스팟에는 비밀번호가 없어서, 차 근처의 누구나 이 PIN 으로
  블랙박스 영상을 볼 수 있습니다. <a href="/manage">파일 관리</a> 의 <b>PIN 변경</b> 에서 바꿔 주세요.
</div>
<div id="gate" class="gate-wrap" hidden>
  <div class="panel">
    <h3>PIN 입력</h3>
    <div class="small">
      블랙박스 영상은 PIN 을 입력해야 볼 수 있습니다 (파일 관리와 같은 PIN).<br>
      처음 설치했을 때 PIN 은 <b>123456</b> 입니다.
    </div>
    <form class="row" style="margin-top:14px" onsubmit="submitPin(event)">
      <input id="pinInput" class="pin" type="password" inputmode="numeric" pattern="[0-9]*"
        maxlength="6" autocomplete="off" placeholder="숫자 6자리">
      <button class="primary" type="submit">확인</button>
    </form>
    <div id="pinMsg" class="msg"></div>
  </div>
</div>
<div id="app" class="workspace" hidden>
  <section id="viewer">
    <div id="videos" class="single"><div class="placeholder">오른쪽 목록에서 영상을 고르세요</div></div>
    <div class="bar">
      <button onclick="prevSeg()" title="이전 1분">
        <svg viewBox="0 0 24 24"><polygon points="19 20 9 12 19 4 19 20"></polygon><line x1="5" y1="19" x2="5" y2="5"></line></svg>
      </button>
      <button onclick="skip(-10)" title="10초 뒤로">-10초</button>
      <button id="playBtn" class="primary" onclick="togglePlay()">▶ 재생</button>
      <button onclick="skip(10)" title="10초 앞으로">+10초</button>
      <button onclick="nextSeg(true)" title="다음 1분">
        <svg viewBox="0 0 24 24"><polygon points="5 4 15 12 5 20 5 4"></polygon><line x1="19" y1="5" x2="19" y2="19"></line></svg>
      </button>
      <input id="seek" type="range" min="0" max="1000" value="0">
      <span id="clock" class="clock"></span>
      <span id="segInfo" class="seginfo"></span>
      <select id="speed" onchange="applySpeed()" title="재생 속도">
        <option value="1">1배속</option>
        <option value="2">2배속</option>
        <option value="4">4배속</option>
        <option value="0.5">0.5배속</option>
      </select>
    </div>
    <div class="tools">
      <div id="camBtns" class="tabs"></div>
      <div id="segs" class="segs" title="1분 단위 영상 (★ 이벤트가 일어난 시각)"></div>
    </div>
  </section>
  <aside>
    <div class="drawer-top">
      <div id="cats" class="tabs"></div>
    </div>
    <div id="list"></div>
    <div class="drawer-foot">
      <div class="small">
        TeslaUSB 가 약 1시간마다 차의 녹화를 가져옵니다. 방금 녹화한 장면은 아직 안 보일 수 있습니다.
        ★ 는 이벤트가 일어난 시각입니다. 차 화면에서는 주차 중에만 재생됩니다.
      </div>
    </div>
  </aside>
</div>
<script>
const TOKEN_KEY = "ggomt_manage_token";
let authToken = sessionStorage.getItem(TOKEN_KEY) || "";
const CAM_LABEL = {
  front: "전방", back: "후방", left_repeater: "왼쪽", right_repeater: "오른쪽",
  left_pillar: "왼쪽 필러", right_pillar: "오른쪽 필러"
};
const GRID_CAMS = ["front", "back", "left_repeater", "right_repeater"];
let categories = [];
let curCat = "";
let ev = null;        // 고른 이벤트(서버의 상세 정보)
let segIdx = 0;       // 지금 1분 영상 번호
let view = "grid";    // "grid" 또는 카메라 이름
let cells = {};       // 카메라 → {wrap, v, none}
let loadSeq = 0;
let seeking = false;

function $(id){ return document.getElementById(id); }

function setToken(token){
  authToken = token || "";
  if(authToken) sessionStorage.setItem(TOKEN_KEY, authToken);
  else sessionStorage.removeItem(TOKEN_KEY);
}

function showGate(message){
  setToken("");
  stopAll();
  $("app").hidden = true;
  $("defaultPinWarn").hidden = true;
  $("evTitle").textContent = "PIN 을 입력하세요";
  $("gate").hidden = false;
  $("pinMsg").textContent = message || "";
  $("pinInput").value = "";
  $("pinInput").focus();
}

async function readJson(r){
  try{ return await r.json(); }catch(e){ return {}; }
}

async function apiFetch(url){
  const r = await fetch(url, {headers: {"X-GGOMT-Token": authToken}});
  if(r.status === 401){
    showGate("PIN 을 다시 입력해 주세요.");
    throw new Error("PIN 확인이 필요합니다.");
  }
  return r;
}

async function submitPin(e){
  e.preventDefault();
  const pin = $("pinInput").value.trim();
  if(!/^[0-9]{6}$/.test(pin)){ $("pinMsg").textContent = "PIN 은 숫자 6자리입니다."; return; }
  $("pinMsg").textContent = "확인 중...";
  try{
    const r = await fetch("/api/pin/login", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({pin: pin})
    });
    const d = await readJson(r);
    if(!r.ok){
      $("pinMsg").textContent = d.error || "PIN 을 확인하지 못했습니다.";
      $("pinInput").value = "";
      $("pinInput").focus();
      return;
    }
    $("pinMsg").textContent = "";
    setToken(d.token);
    start();
  }catch(err){
    // 요청이 Pi 에 닿지 못한 경우 (차가 핫스팟을 떠나 다른 Wi-Fi·LTE 로 옮긴 경우가 대부분)
    $("pinMsg").textContent = "Pi 에 연결하지 못했습니다 (" + err.message + "). " +
      "차가 핫스팟(Wi-Fi)에 연결되어 있는지 확인하고 다시 시도하세요.";
  }
}

function fileUrl(rel){
  return "/dashcam/" + rel.split("/").map(encodeURIComponent).join("/") +
    "?t=" + encodeURIComponent(authToken);
}

function parseTime(s){
  const m = /(\d{4})-(\d{2})-(\d{2})[T_](\d{2})[-:](\d{2})[-:](\d{2})/.exec(s || "");
  if(!m) return null;
  return new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
}
function pad(n){ return String(n).padStart(2, "0"); }
function fmtClock(d){ return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds()); }
function fmtDay(d){ return (d.getMonth() + 1) + "/" + d.getDate() + " " + pad(d.getHours()) + ":" + pad(d.getMinutes()); }

function reasonLabel(r){
  if(!r) return "";
  if(r.indexOf("sentry_aware_object_detection") === 0) return "센트리: 주변 움직임";
  if(r.indexOf("sentry_aware_accel") === 0) return "센트리: 충격 감지";
  if(r.indexOf("sentry") === 0) return "센트리";
  if(r.indexOf("user_interaction_honk") === 0) return "경적으로 저장";
  if(r.indexOf("user_interaction") === 0) return "직접 저장";
  if(r.indexOf("vehicle_auto_emergency_braking") === 0) return "긴급 제동";
  return r;
}

async function start(){
  if(!authToken){ showGate(""); return; }
  $("gate").hidden = true;
  $("app").hidden = false;
  $("list").innerHTML = '<div class="empty">불러오는 중...</div>';
  try{
    const r = await apiFetch("/api/dashcam/events");
    const d = await readJson(r);
    if(!r.ok) throw new Error(d.error || "목록을 불러오지 못했습니다.");
    $("defaultPinWarn").hidden = !d.is_default;
    categories = d.categories || [];
    if(!d.available){
      $("cats").innerHTML = "";
      $("list").innerHTML = '<div class="empty">TeslaUSB 의 블랙박스 폴더(/mutable/TeslaCam)를 찾지 못했습니다.</div>';
      return;
    }
    if(!categories.some(c => c.name === curCat)){
      const first = categories.find(c => c.events.length) || categories[0];
      curCat = first ? first.name : "";
    }
    renderCats();
    renderList();
  }catch(e){
    if($("gate").hidden) $("list").innerHTML = "";
    if($("gate").hidden) $("list").textContent = "오류: " + e.message;
  }
}

function renderCats(){
  const box = $("cats");
  box.innerHTML = "";
  categories.forEach(c => {
    const b = document.createElement("button");
    b.textContent = c.label + " (" + c.events.length + ")";
    if(c.name === curCat) b.className = "on";
    b.onclick = () => { curCat = c.name; renderCats(); renderList(); };
    box.appendChild(b);
  });
}

function renderList(){
  const box = $("list");
  box.innerHTML = "";
  const cat = categories.find(c => c.name === curCat);
  if(!cat || !cat.events.length){
    box.innerHTML = '<div class="empty">아직 가져온 영상이 없습니다.</div>';
    return;
  }
  cat.events.forEach(e => {
    const item = document.createElement("div");
    item.className = "ev" + (ev && ev.id === e.id ? " on" : "");
    if(e.thumb){
      const img = document.createElement("img");
      img.loading = "lazy";
      img.alt = "";
      img.src = fileUrl(e.id + "/thumb.png");
      item.appendChild(img);
    }
    const txt = document.createElement("div");
    const t = parseTime(e.time);
    const title = document.createElement("div");
    title.className = "evtime";
    title.textContent = t ? fmtDay(t) : e.name;
    const sub = document.createElement("div");
    sub.className = "evsub";
    sub.textContent = [reasonLabel(e.reason), e.city, "약 " + e.segments + "분"].filter(Boolean).join(" · ");
    txt.appendChild(title);
    txt.appendChild(sub);
    item.appendChild(txt);
    item.onclick = () => openEvent(e.id);
    box.appendChild(item);
  });
}

async function openEvent(id){
  stopAll();
  $("evTitle").textContent = "불러오는 중...";
  let d;
  try{
    const r = await apiFetch("/api/dashcam/event?id=" + encodeURIComponent(id));
    d = await readJson(r);
    if(!r.ok) throw new Error(d.error || "영상을 불러오지 못했습니다.");
  }catch(e){
    $("evTitle").textContent = "오류: " + e.message;
    return;
  }
  ev = d;
  renderList();
  if(!ev.segments.length){
    $("evTitle").textContent = "재생할 영상이 없습니다.";
    $("videos").innerHTML = "";
    cells = {};
    return;
  }
  buildCells();
  renderCamButtons();

  // 이벤트 시각이 있으면 15초 전부터, 없으면 처음부터
  let idx = 0, offset = 0;
  const et = parseTime(ev.event.timestamp);
  if(et){
    const target = new Date(et.getTime() - 15000);
    ev.segments.forEach((s, i) => {
      const st = parseTime(s.start);
      if(st && st <= target){ idx = i; offset = (target - st) / 1000; }
    });
    offset = Math.min(Math.max(offset, 0), 55);
  }
  const cat = categories.find(c => c.name === ev.id.split("/")[0]);
  const t0 = et || parseTime(ev.segments[0].start);
  $("evTitle").textContent = [cat ? cat.label : "", t0 ? fmtDay(t0) : "",
    reasonLabel(ev.event.reason), ev.event.city].filter(Boolean).join(" · ");
  loadSegment(idx, offset, true);
  if(window.innerWidth < 800) $("viewer").scrollIntoView({behavior: "smooth"});
}

function buildCells(){
  const box = $("videos");
  box.innerHTML = "";
  cells = {};
  ev.cameras.forEach(cam => {
    const wrap = document.createElement("div");
    wrap.className = "cell";
    const v = document.createElement("video");
    v.muted = true;
    v.playsInline = true;
    v.setAttribute("playsinline", "");
    v.preload = "metadata";
    const lab = document.createElement("span");
    lab.className = "cam";
    lab.textContent = CAM_LABEL[cam] || cam;
    const none = document.createElement("div");
    none.className = "none";
    none.textContent = "이 시간의 영상 없음";
    none.hidden = true;
    wrap.appendChild(v);
    wrap.appendChild(lab);
    wrap.appendChild(none);
    // 4분할에서 화면을 누르면 그 카메라만 크게
    wrap.onclick = () => { if(view === "grid") setView(cam); };
    v.addEventListener("timeupdate", () => { if(v === master()) onTime(); });
    v.addEventListener("ended", () => { if(v === master()) nextSeg(true); });
    v.addEventListener("play", updatePlayBtn);
    v.addEventListener("pause", updatePlayBtn);
    box.appendChild(wrap);
    cells[cam] = {wrap: wrap, v: v, none: none};
  });
  if(view !== "grid" && !cells[view]) view = "grid";
}

function activeCams(){
  if(!ev) return [];
  if(view !== "grid") return cells[view] ? [view] : [];
  const g = GRID_CAMS.filter(c => cells[c]);
  return g.length ? g : ev.cameras.slice(0, 4);
}

function activeVideos(){
  return activeCams().map(c => cells[c].v).filter(v => v.getAttribute("src"));
}

function master(){
  const cams = activeCams();
  const seg = ev && ev.segments[segIdx];
  for(const c of cams){
    if(seg && seg.cams[c]) return cells[c].v;
  }
  return cams.length ? cells[cams[0]].v : null;
}

function speed(){ return parseFloat($("speed").value) || 1; }

function loadSegment(idx, offset, play){
  if(!ev || idx < 0 || idx >= ev.segments.length) return;
  segIdx = idx;
  const seg = ev.segments[idx];
  const act = activeCams();
  const myLoad = ++loadSeq;
  const startAt = offset || 0;
  $("videos").className = view === "grid" ? "grid" : "single";
  Object.keys(cells).forEach(cam => {
    const c = cells[cam];
    const on = act.indexOf(cam) >= 0;
    c.wrap.hidden = !on;
    if(!on || !seg.cams[cam]){
      c.v.onloadedmetadata = null;
      c.v.pause();
      c.v.removeAttribute("src");
      c.v.load();
      c.none.hidden = !on;
      return;
    }
    c.none.hidden = true;
    c.v.defaultPlaybackRate = speed();
    c.v.onloadedmetadata = () => {
      if(myLoad !== loadSeq) return;
      if(startAt > 0) c.v.currentTime = Math.min(startAt, Math.max((c.v.duration || 60) - 1, 0));
      c.v.playbackRate = speed();
      if(play) c.v.play().catch(() => {});
      if(c.v === master()) onTime();
    };
    c.v.src = fileUrl(seg.cams[cam]);
  });
  renderSegs();
  onTime();
  updatePlayBtn();
}

function stopAll(){
  Object.keys(cells).forEach(cam => {
    const v = cells[cam].v;
    v.onloadedmetadata = null;
    v.pause();
    v.removeAttribute("src");
    v.load();
  });
}

function setView(next){
  if(!ev) return;
  const m = master();
  const t = m ? m.currentTime : 0;
  const playing = m ? !m.paused : false;
  view = next;
  renderCamButtons();
  loadSegment(segIdx, t, playing);
}

function renderCamButtons(){
  const box = $("camBtns");
  box.innerHTML = "";
  const opts = [["grid", "4분할"]].concat(ev.cameras.map(c => [c, CAM_LABEL[c] || c]));
  opts.forEach(o => {
    const b = document.createElement("button");
    b.textContent = o[1];
    if(o[0] === view) b.className = "on";
    b.onclick = () => setView(o[0]);
    box.appendChild(b);
  });
}

function renderSegs(){
  const box = $("segs");
  box.innerHTML = "";
  if(!ev) return;
  const et = parseTime(ev.event.timestamp);
  ev.segments.forEach((s, i) => {
    const st = parseTime(s.start);
    const nx = i + 1 < ev.segments.length ? parseTime(ev.segments[i + 1].start) : null;
    const hasEvent = et && st && et >= st && (!nx || et < nx);
    const b = document.createElement("button");
    b.textContent = (hasEvent ? "★ " : "") + (st ? pad(st.getHours()) + ":" + pad(st.getMinutes()) : s.start);
    if(i === segIdx) b.className = "on";
    b.onclick = () => loadSegment(i, 0, true);
    box.appendChild(b);
  });
}

function onTime(){
  const m = master();
  const seg = ev && ev.segments[segIdx];
  if(!m || !seg) return;
  const dur = m.duration || 60;
  if(!seeking) $("seek").value = Math.round((m.currentTime / dur) * 1000) || 0;
  const st = parseTime(seg.start);
  $("clock").textContent = st ? fmtClock(new Date(st.getTime() + m.currentTime * 1000)) : "";
  $("segInfo").textContent = (segIdx + 1) + " / " + ev.segments.length;
}

function updatePlayBtn(){
  const m = master();
  $("playBtn").textContent = (m && !m.paused) ? "⏸ 일시정지" : "▶ 재생";
}

function togglePlay(){
  const m = master();
  if(!m) return;
  const vs = activeVideos();
  if(m.paused) vs.forEach(v => v.play().catch(() => {}));
  else vs.forEach(v => v.pause());
}

function skip(sec){
  const m = master();
  if(!m) return;
  let t = m.currentTime + sec;
  if(m.duration && t >= m.duration - 0.2){ nextSeg(!m.paused); return; }
  if(t < 0) t = 0;
  activeVideos().forEach(v => { v.currentTime = t; });
}

function nextSeg(play){
  if(ev && segIdx + 1 < ev.segments.length) loadSegment(segIdx + 1, 0, play);
  else updatePlayBtn();
}

function prevSeg(){
  const m = master();
  if(ev && segIdx > 0) loadSegment(segIdx - 1, 0, m ? !m.paused : true);
}

function applySpeed(){
  const s = speed();
  activeVideos().forEach(v => { v.playbackRate = s; });
}

$("seek").addEventListener("input", () => {
  seeking = true;
  const m = master();
  const seg = ev && ev.segments[segIdx];
  if(!m || !seg) return;
  const st = parseTime(seg.start);
  const t = ($("seek").value / 1000) * (m.duration || 60);
  if(st) $("clock").textContent = fmtClock(new Date(st.getTime() + t * 1000));
});
$("seek").addEventListener("change", () => {
  const m = master();
  seeking = false;
  if(!m) return;
  const t = ($("seek").value / 1000) * (m.duration || 60);
  activeVideos().forEach(v => { v.currentTime = Math.min(t, Math.max((v.duration || 60) - 0.2, 0)); });
});

// 여러 카메라를 기준 화면(master)에 맞춰 함께 재생
setInterval(() => {
  const m = master();
  if(!m || !ev) return;
  activeCams().forEach(cam => {
    const v = cells[cam].v;
    if(v === m || !v.getAttribute("src") || v.readyState < 1) return;
    if(Math.abs(v.currentTime - m.currentTime) > 0.4) v.currentTime = m.currentTime;
    if(m.paused && !v.paused) v.pause();
    if(!m.paused && v.paused && !v.ended) v.play().catch(() => {});
  });
}, 500);

start();
</script>
</body>
</html>
"""


def decode_subtitle_file(path):
    with open(path, "rb") as f:
        raw = f.read()

    for encoding in ("utf-8-sig", "cp949", "euc-kr", "utf-16"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue

    return raw.decode("utf-8", errors="replace")


def parse_srt_subtitles(text):
    cues = []
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())

    time_re = re.compile(
        r"(\d{2}):(\d{2}):(\d{2})[,.](\d{1,3})"
        r"\s*-->\s*"
        r"(\d{2}):(\d{2}):(\d{2})[,.](\d{1,3})"
    )

    def to_seconds(h, m, s, ms):
        return (
            int(h) * 3600
            + int(m) * 60
            + int(s)
            + int(ms.ljust(3, "0")) / 1000
        )

    for block in blocks:
        lines = block.splitlines()
        for index, line in enumerate(lines):
            match = time_re.search(line)
            if not match:
                continue

            values = match.groups()
            start = to_seconds(*values[:4])
            end = to_seconds(*values[4:])

            content = "\n".join(lines[index + 1:])
            content = re.sub(r"<br\s*/?>", "\n", content, flags=re.I)
            content = re.sub(r"<[^>]*>", "", content)
            content = html.unescape(content)
            content = "\n".join(
                part.strip() for part in content.splitlines()
                if part.strip()
            )

            if content and end > start:
                cues.append({
                    "start": start,
                    "end": end,
                    "text": content
                })
            break

    return cues


def parse_smi_subtitles(text):
    cues = []

    sync_re = re.compile(
        r"<sync\b[^>]*\bstart\s*=\s*[\"']?(\d+)[\"']?[^>]*>"
        r"(.*?)(?=<sync\b|$)",
        re.I | re.S
    )

    matches = list(sync_re.finditer(text))

    for index, match in enumerate(matches):
        start_ms = int(match.group(1))
        end_ms = (
            int(matches[index + 1].group(1))
            if index + 1 < len(matches)
            else start_ms + 5000
        )

        content = match.group(2)
        content = re.sub(r"<br\s*/?>", "\n", content, flags=re.I)
        content = re.sub(
            r"</p\s*>", "\n", content, flags=re.I
        )
        content = re.sub(r"<[^>]*>", "", content)
        content = html.unescape(content)
        content = content.replace("\xa0", " ")

        lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in content.splitlines()
        ]
        content = "\n".join(line for line in lines if line)

        if content and end_ms > start_ms:
            cues.append({
                "start": start_ms / 1000,
                "end": end_ms / 1000,
                "text": content
            })

    return cues


def get_subtitle_tracks(root, video_rel):
    if root not in ("MV", "mp3"):
        raise ValueError("잘못된 미디어 폴더입니다.")

    video_rel = video_rel.replace("\\", "/").strip("/")
    parts = video_rel.split("/")

    if (
        not parts
        or any(part in ("", ".", "..") for part in parts)
        or os.path.splitext(parts[-1])[1].lower() not in VIDEO_EXTS
    ):
        raise ValueError("잘못된 동영상 경로입니다.")

    base = os.path.realpath(
        MV_DIR if root == "MV" else MP3_DIR
    )
    video_path = os.path.realpath(os.path.join(base, *parts))

    if os.path.commonpath([base, video_path]) != base:
        raise ValueError("허용되지 않은 동영상 경로입니다.")

    if not os.path.isfile(video_path) or os.path.islink(
        os.path.join(base, *parts)
    ):
        raise FileNotFoundError("동영상 파일이 없습니다.")

    parent = os.path.dirname(video_path)
    stem = os.path.splitext(os.path.basename(video_path))[0]
    tracks = []

    for ext in (".smi", ".srt"):
        subtitle_path = os.path.join(parent, stem + ext)

        if not os.path.isfile(subtitle_path):
            continue
        if os.path.islink(subtitle_path):
            continue

        real_subtitle = os.path.realpath(subtitle_path)
        if os.path.commonpath([base, real_subtitle]) != base:
            continue

        try:
            text = decode_subtitle_file(real_subtitle)

            if ext == ".srt":
                cues = parse_srt_subtitles(text)
            else:
                cues = parse_smi_subtitles(text)

            if cues:
                tracks.append({
                    "name": os.path.basename(subtitle_path),
                    "ext": ext[1:].upper(),
                    "cues": cues
                })
        except Exception:
            continue

    return tracks


class MediaHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=LIBRARY_DIR, **kwargs)

    def translate_path(self, path):
        parsed = urllib.parse.urlsplit(path)
        decoded = urllib.parse.unquote(parsed.path)
        parts = decoded.strip("/").split("/")

        if len(parts) >= 2 and parts[0] == "dashcam":
            # 블랙박스 영상·썸네일 (PIN 확인은 send_head 에서)
            rel_parts = parts[1:]
            if (any(p in ("", ".", "..") or "\\" in p for p in rel_parts)
                    or not rel_parts[-1].lower().endswith(DASHCAM_FILE_EXTS)):
                return os.path.join(LIBRARY_DIR, "__not_found__")
            try:
                return safe_dashcam_path("/".join(rel_parts))
            except Exception:
                return os.path.join(LIBRARY_DIR, "__not_found__")

        if len(parts) < 2 or parts[0] not in ("MV", "mp3"):
            return os.path.join(LIBRARY_DIR, "__not_found__")

        root = parts[0]
        rel_parts = parts[1:]

        if any(part in ("", ".", "..") or "\\" in part for part in rel_parts):
            return os.path.join(LIBRARY_DIR, "__not_found__")

        try:
            base = media_base(root)
            target = os.path.join(base, *rel_parts)
            real = os.path.realpath(target)

            if os.path.commonpath([base, real]) != base:
                return os.path.join(LIBRARY_DIR, "__not_found__")

            current = base
            for part in rel_parts:
                current = os.path.join(current, part)
                if os.path.islink(current):
                    return os.path.join(LIBRARY_DIR, "__not_found__")

            return real
        except Exception:
            return os.path.join(LIBRARY_DIR, "__not_found__")

    # 테슬라 인터넷 확인(ConnMan 방식) 응답
    #  차는 Wi-Fi 에 붙으면 30초마다 http://connman.vn.tesla.services/online/status.html 을
    #  요청하고, 200 + "X-ConnMan-Status: online" 이 아니면 핫스팟을 버리고 LTE 로 돌아간다.
    #  설치 스크립트가 핫스팟 DNS·방화벽으로 이 요청을 여기로 보낸다.
    #  응답 뒤 연결을 바로 닫아야 한다 (안 닫으면 차가 기다리다 핫스팟을 끊는다).
    CONNMAN_BODY = b"<html>\n<head>\n</head>\n<body>\n</body>\n</html>\n\n"

    def note_client(self, what, path=None):
        """진단 기록: 누가(주소) 어떤 이름(Host)으로, 어떤 프로그램(User-Agent)으로 왔는지"""
        netlog(what, "%s %s host=%s%s ua=%s" % (
            self.client_address[0], self.command, self.headers.get("Host", "-"),
            (" path=" + path) if path else "",
            (self.headers.get("User-Agent") or "-")[:120]))

    def handle_probe_host(self, head=False):
        """테슬라의 두 번째 인터넷 확인(인기 사이트 80번 접속)에 답한다.
        차가 아닌 기기(휴대폰)에는 답하지 않고 연결만 끊는다: 휴대폰이 인터넷이 있다고
        믿거나 로그인 화면(캡티브 포털)을 띄우지 않게. 처리했으면 True."""
        host = (self.headers.get("Host") or "").split(":")[0].strip().lower().rstrip(".")
        if host not in PROBE_HOSTS:
            return False
        path = urllib.parse.urlsplit(self.path).path
        self.close_connection = True
        tesla = is_tesla_client(self.client_address[0])
        if tesla is False or (tesla is None and path in OS_PROBE_PATHS):
            self.note_client("확인무시", path)
            return True
        self.note_client("인터넷확인", path)
        if path in ("/generate_204", "/gen_204"):
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return True
        if path in ("/library/test/success.html", "/hotspot-detect.html"):
            body = b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
        else:
            body = b"<html><body>online</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if not head:
            self.wfile.write(body)
        return True

    def send_connman_online(self, head=False):
        self.note_client("인터넷확인")
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("X-ConnMan-Status", "online")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(self.CONNMAN_BODY)))
        self.send_header("Connection", "close")
        self.end_headers()
        if not head:
            self.wfile.write(self.CONNMAN_BODY)

    def do_HEAD(self):
        if self.handle_probe_host(head=True):
            return
        if urllib.parse.urlsplit(self.path).path == "/online/status.html":
            self.send_connman_online(head=True)
            return
        super().do_HEAD()

    def log_message(self, format, *args):
        # 블랙박스 영상 주소의 토큰(?t=...)은 로그에 남기지 않는다
        msg = re.sub(r"([?&]t=)[^&\s\"]+", r"\1***", format % args)
        super().log_message("%s", msg)

    def send_head(self):
        split = urllib.parse.urlsplit(self.path)
        if split.path.startswith("/dashcam/"):
            token = urllib.parse.parse_qs(split.query).get("t", [""])[0]
            if not session_valid(token):
                self.send_error(401, "PIN required")
                return None
        path = self.translate_path(self.path)
        if not os.path.isfile(path):
            self.send_error(404, "File not found")
            return None
        ctype = self.guess_type(path)
        try:
            f = open(path, 'rb')
        except OSError:
            self.send_error(404, "File not found")
            return None
        fs = os.fstat(f.fileno())
        size = fs[6]
        range_header = self.headers.get('Range')
        if range_header and range_header.startswith('bytes='):
            try:
                parts = range_header.replace('bytes=', '').split('-')
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if len(parts) > 1 and parts[1] else size - 1
                if start >= size or end >= size or start > end:
                    f.close()
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return None
                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.send_header("Last-Modified", self.date_time_string(fs.st_mtime))
                self.end_headers()
                f.seek(start)
                self._range_rem = length
                return f
            except Exception:
                f.seek(0)
        self.send_response(200)
        self.send_header("Content-type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(size))
        self.send_header("Last-Modified", self.date_time_string(fs.st_mtime))
        self.end_headers()
        self._range_rem = None
        return f

    def copyfile(self, source, outputfile):
        rem = getattr(self, '_range_rem', None)
        if rem is None:
            return super().copyfile(source, outputfile)
        bufsize = 64 * 1024
        while rem > 0:
            chunk = source.read(min(bufsize, rem))
            if not chunk:
                break
            try:
                outputfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                break
            rem -= len(chunk)

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_small_json(self, limit=4096):
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0 or length > limit:
            raise ValueError("요청 크기가 올바르지 않습니다.")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def require_session(self):
        """파일 관리 API 는 PIN 확인 후 받은 토큰이 있어야 한다."""
        if session_valid(self.headers.get("X-GGOMT-Token", "")):
            return True
        # 업로드 본문을 읽지 않고 거절하므로 연결을 닫는다
        self.close_connection = True
        self.send_json(401, {"error": "PIN 을 입력해야 쓸 수 있습니다.", "need_pin": True})
        return False

    def handle_pin_login(self):
        try:
            pin = str(self.read_small_json().get("pin", ""))
        except Exception:
            self.send_json(400, {"error": "요청이 올바르지 않습니다."})
            return
        ok, wait = verify_pin(pin)
        if ok:
            self.send_json(200, {"token": new_session(), "is_default": pin_is_default()})
        elif wait:
            self.send_json(429, {
                "error": "PIN 을 여러 번 틀려 잠시 잠겼습니다. %d초 뒤에 다시 시도하세요." % wait,
                "retry_after": wait,
            })
        else:
            self.send_json(401, {"error": "PIN 이 맞지 않습니다."})

    def handle_pin_change(self):
        try:
            data = self.read_small_json()
            current = str(data.get("current", ""))
            new_pin = str(data.get("new_pin", ""))
        except Exception:
            self.send_json(400, {"error": "요청이 올바르지 않습니다."})
            return
        if not PIN_RE.match(new_pin):
            self.send_json(400, {"error": "새 PIN 은 숫자 6자리여야 합니다."})
            return
        if new_pin == DEFAULT_PIN:
            self.send_json(400, {"error": "기본 PIN(123456)과 다른 번호를 쓰세요."})
            return
        ok, wait = verify_pin(current)
        if not ok:
            if wait:
                msg = "PIN 을 여러 번 틀려 잠시 잠겼습니다. %d초 뒤에 다시 시도하세요." % wait
            else:
                msg = "지금 PIN 이 맞지 않습니다."
            # 401 은 화면이 PIN 입력으로 돌아가므로, 현재 PIN 오류는 403 으로 알린다
            self.send_json(403, {"error": msg})
            return
        try:
            save_pin(new_pin)
        except Exception as e:
            self.send_json(500, {"error": "PIN 을 저장하지 못했습니다: " + str(e)})
            return
        clear_sessions()
        self.send_json(200, {"ok": True, "token": new_session(), "is_default": False})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/api/pin/login":
            self.handle_pin_login()
            return

        if parsed.path.startswith("/api/manage/") and not self.require_session():
            return

        if parsed.path == "/api/manage/pin":
            self.handle_pin_change()
            return

        if parsed.path == "/api/manage/netlog/clear":
            clear_netlog()
            netlog("기록", "=== 기록을 지움 ===")
            self.send_json(200, {"ok": True})
            return

        if parsed.path == "/api/manage/wifi":
            try:
                data = self.read_small_json()
                ch = data.get("channel")
                if ch in ("", None):
                    ch = None
                elif isinstance(ch, str) and ch.isdigit():
                    ch = int(ch)
                result = apply_home_wifi(data.get("ssid", ""), data.get("password", ""), ch)
            except ValueError as e:
                self.send_json(400, {"error": str(e)})
                return
            except Exception as e:
                self.send_json(500, {"error": "Wi-Fi 를 저장하지 못했습니다: " + str(e)})
                return
            result["reboot"] = True
            self.send_json(200, result)
            reboot_soon()
            return

        if parsed.path == "/api/selection":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                save_sel({"unchecked": data.get("unchecked", [])})
            except Exception:
                pass
            self.send_json(200, {"ok": True})
            return

        if parsed.path == "/api/manage/folder":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > 65536:
                    raise ValueError("요청 크기가 너무 큽니다.")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                root = data.get("root", "")
                rel = data.get("dir", "")
                name = data.get("name", "").strip()

                if not name or name in (".", "..") or "/" in name or "\\" in name:
                    raise ValueError("폴더 이름을 확인해 주세요.")

                parent = safe_manage_dir(root, rel)
                os.makedirs(parent, exist_ok=True)
                os.mkdir(os.path.join(parent, name))
                self.send_json(200, {"ok": True})
            except FileExistsError:
                self.send_json(409, {"error": "같은 이름의 폴더가 이미 있습니다."})
            except Exception as e:
                self.send_json(400, {"error": str(e)})
            return

        if parsed.path == "/api/manage/rename":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length <= 0 or length > 65536:
                    raise ValueError("요청 크기가 올바르지 않습니다.")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                root = data.get("root", "")
                rel = data.get("dir", "")
                old_name = validate_manage_name(data.get("name"))
                new_name = validate_manage_name(data.get("new_name"))
                if old_name == new_name:
                    raise ValueError("새 이름이 기존 이름과 같습니다.")
                parent = safe_manage_dir(root, rel)
                source = os.path.join(parent, old_name)
                target = os.path.join(parent, new_name)
                if os.path.islink(source) or not os.path.lexists(source):
                    raise FileNotFoundError("이동/이름 변경할 항목이 없습니다.")
                if os.path.lexists(target):
                    raise FileExistsError("같은 이름의 항목이 이미 있습니다.")
                sidecars = video_sidecars(parent, old_name) if root == "MV" else []
                sidecar_targets = []
                for sidecar in sidecars:
                    if os.path.basename(sidecar) == "." + old_name + ".auto-mp3":
                        side_name = "." + new_name + ".auto-mp3"
                    else:
                        side_name = os.path.splitext(new_name)[0] + os.path.splitext(sidecar)[1]
                    side_target = os.path.join(parent, side_name)
                    if os.path.lexists(side_target):
                        raise FileExistsError("이름 변경 대상에 같은 이름의 자막/표시 파일이 있습니다: " + side_name)
                    sidecar_targets.append((sidecar, side_target))
                os.rename(source, target)
                moved_sidecars = []
                try:
                    for old_side, new_side in sidecar_targets:
                        os.rename(old_side, new_side)
                        moved_sidecars.append((old_side, new_side))
                except Exception:
                    for old_side, new_side in reversed(moved_sidecars):
                        os.rename(new_side, old_side)
                    os.rename(target, source)
                    raise
                old_rel = (rel + "/" if rel else "") + old_name
                new_rel = (rel + "/" if rel else "") + new_name
                rewrite_unchecked_paths(root, [(old_rel, new_rel)])
                mp3_note = None
                if root == "MV":
                    mp3_note = rename_mp3_counterpart(
                        rel, old_name, new_name, os.path.isdir(target)
                    )
                self.send_json(200, {"ok": True, "name": new_name, "mp3": mp3_note})
            except FileExistsError as e:
                self.send_json(409, {"error": str(e)})
            except Exception as e:
                self.send_json(400, {"error": str(e)})
            return

        if parsed.path == "/api/manage/move":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length <= 0 or length > 65536:
                    raise ValueError("요청 크기가 올바르지 않습니다.")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                root = data.get("root", "")
                rel = data.get("dir", "")
                items = data.get("items", [])
                destination_rel = data.get("destination", "")
                if not isinstance(items, list) or not items or len(items) > 200:
                    raise ValueError("이동할 항목을 확인해 주세요.")
                source_parent = safe_manage_dir(root, rel)
                destination = safe_manage_dir(root, destination_rel)
                if not os.path.isdir(destination):
                    raise FileNotFoundError("이동할 대상 폴더가 없습니다.")
                names = [validate_manage_name(x) for x in items]
                if len(set(names)) != len(names):
                    raise ValueError("중복된 항목이 있습니다.")
                # 상위 폴더와 그 하위 항목을 동시에 선택한 경우 방지
                for a in names:
                    for b in names:
                        if a != b and os.path.isdir(os.path.join(source_parent, a)):
                            if os.path.commonpath([
                                os.path.realpath(os.path.join(source_parent, a)),
                                os.path.realpath(os.path.join(source_parent, b))
                            ]) == os.path.realpath(os.path.join(source_parent, a)):
                                raise ValueError("폴더와 그 안의 항목을 함께 선택할 수 없습니다.")
                plan = []
                for name in names:
                    source = os.path.join(source_parent, name)
                    if os.path.islink(source) or not os.path.lexists(source):
                        raise FileNotFoundError("항목이 없거나 심볼릭 링크입니다: " + name)
                    real_source = os.path.realpath(source)
                    dest_path = os.path.join(destination, name)
                    if os.path.lexists(dest_path):
                        raise FileExistsError("대상 폴더에 같은 이름이 있습니다: " + name)
                    if os.path.isdir(source):
                        if os.path.commonpath([real_source, os.path.realpath(destination)]) == real_source:
                            raise ValueError("폴더를 자기 자신 또는 하위 폴더로 이동할 수 없습니다: " + name)
                        sidecars = []
                    else:
                        sidecars = video_sidecars(source_parent, name) if root == "MV" else []
                    side_plan = []
                    for side in sidecars:
                        side_name = os.path.basename(side)
                        side_target = os.path.join(destination, side_name)
                        if os.path.lexists(side_target):
                            raise FileExistsError("대상 폴더에 같은 자막/표시 파일이 있습니다: " + side_name)
                        side_plan.append((side, side_target))
                    plan.append((name, source, dest_path, side_plan))
                completed = []
                try:
                    for name, source, dest_path, side_plan in plan:
                        os.rename(source, dest_path)
                        moved_sides = []
                        try:
                            for old_side, new_side in side_plan:
                                os.rename(old_side, new_side)
                                moved_sides.append((old_side, new_side))
                        except Exception:
                            for old_side, new_side in reversed(moved_sides):
                                os.rename(new_side, old_side)
                            os.rename(dest_path, source)
                            raise
                        completed.append((source, dest_path, moved_sides))
                except Exception:
                    for source, dest_path, moved_sides in reversed(completed):
                        for old_side, new_side in reversed(moved_sides):
                            os.rename(new_side, old_side)
                        os.rename(dest_path, source)
                    raise
                changes = []
                for name in names:
                    old_rel = (rel + "/" if rel else "") + name
                    new_rel = (destination_rel.strip("/") + "/" if destination_rel.strip("/") else "") + name
                    changes.append((old_rel, new_rel))
                rewrite_unchecked_paths(root, changes)
                self.send_json(200, {"ok": True, "moved": names})
            except FileExistsError as e:
                self.send_json(409, {"error": str(e)})
            except Exception as e:
                self.send_json(400, {"error": str(e)})
            return

        if parsed.path == "/api/manage/delete":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length <= 0 or length > 65536:
                    raise ValueError("요청 크기가 올바르지 않습니다.")

                data = json.loads(self.rfile.read(length).decode("utf-8"))
                root = data.get("root", "")
                rel = data.get("dir", "")
                items = data.get("items", [])

                if not isinstance(items, list) or not items or len(items) > 200:
                    raise ValueError("삭제할 항목을 확인해 주세요.")

                parent = safe_manage_dir(root, rel)
                parent_real = os.path.realpath(parent)
                deleted = []
                deleted_subtitles = []
                errors = []

                for name in items:
                    try:
                        if (not isinstance(name, str) or not name
                            or name in (".", "..")
                            or "/" in name or "\\" in name
                            or "\x00" in name):
                            raise ValueError("잘못된 항목 이름입니다.")

                        target = os.path.join(parent_real, name)

                        if os.path.islink(target):
                            os.unlink(target)
                        else:
                            real_target = os.path.realpath(target)
                            if os.path.commonpath(
                                [parent_real, real_target]
                            ) != parent_real:
                                raise ValueError("허용되지 않은 경로입니다.")

                            if os.path.isdir(target):
                                shutil.rmtree(target)
                            elif os.path.isfile(target):
                                os.remove(target)
                            else:
                                raise FileNotFoundError("항목이 없습니다.")

                        deleted.append(name)

                        # MV 동영상 삭제 시 자동변환 표시 파일도 제거
                        if (
                            root == "MV"
                            and os.path.splitext(name)[1].lower() in VIDEO_EXTS
                        ):
                            marker_path = os.path.join(
                                parent_real, "." + name + ".auto-mp3"
                            )
                            try:
                                if os.path.lexists(marker_path):
                                    os.unlink(marker_path)
                            except Exception as marker_error:
                                errors.append({
                                    "name": os.path.basename(marker_path),
                                    "error": str(marker_error)
                                })

                        # MV 동영상 삭제 시 같은 폴더의 동명 SMI/SRT 자막도 삭제
                        if (
                            root == "MV"
                            and os.path.splitext(name)[1].lower() in VIDEO_EXTS
                        ):
                            video_stem = os.path.splitext(name)[0]

                            for subtitle_name in os.listdir(parent_real):
                                subtitle_stem, subtitle_ext = os.path.splitext(subtitle_name)

                                if (
                                    subtitle_stem != video_stem
                                    or subtitle_ext.lower() not in (".smi", ".srt")
                                ):
                                    continue

                                subtitle_path = os.path.join(parent_real, subtitle_name)

                                try:
                                    # 심볼릭 링크는 대상이 아닌 링크 자체만 삭제
                                    if os.path.islink(subtitle_path):
                                        os.unlink(subtitle_path)
                                    elif os.path.isfile(subtitle_path):
                                        real_subtitle = os.path.realpath(subtitle_path)
                                        if os.path.commonpath(
                                            [parent_real, real_subtitle]
                                        ) != parent_real:
                                            raise ValueError("허용되지 않은 자막 경로입니다.")
                                        os.remove(subtitle_path)
                                    else:
                                        continue

                                    deleted_subtitles.append(subtitle_name)

                                except Exception as subtitle_error:
                                    errors.append({
                                        "name": subtitle_name,
                                        "error": str(subtitle_error)
                                    })

                    except Exception as e:
                        errors.append({"name": str(name), "error": str(e)})

                if deleted:
                    removed_paths = [
                        ((rel + "/" if rel else "") + name, None)
                        for name in deleted
                    ]
                    rewrite_unchecked_paths(root, removed_paths)

                self.send_json(200, {
                    "ok": True,
                    "deleted": deleted,
                    "deleted_subtitles": deleted_subtitles,
                    "errors": errors
                })

            except Exception as e:
                self.send_json(400, {"error": str(e)})
            return

        if parsed.path == "/api/manage/upload":
            temp = None
            try:
                root = qs.get("root", [""])[0]
                rel = qs.get("dir", [""])[0]
                filename = urllib.parse.unquote(self.headers.get("X-File-Name", ""))

                if (not filename or filename in (".", "..")
                    or "/" in filename or "\\" in filename
                    or "\x00" in filename):
                    raise ValueError("파일 이름이 올바르지 않습니다.")

                ext = os.path.splitext(filename)[1].lower()
                allowed = (
                    {".mp4", ".webm"} if root == "MV"
                    else {".mp3", ".flac", ".wav", ".m4a", ".ogg"}
                    if root == "mp3" else set()
                )
                if ext not in allowed:
                    raise ValueError("이 폴더에서 허용하지 않는 파일 형식입니다.")

                auto_convert = qs.get("auto_convert", ["0"])[0] == "1"
                if auto_convert and (root != "MV" or ext not in VIDEO_EXTS):
                    raise ValueError("동영상 파일만 MP3 자동변환을 요청할 수 있습니다.")

                target_dir = safe_manage_dir(root, rel)
                os.makedirs(target_dir, exist_ok=True)
                target = os.path.join(target_dir, filename)

                if os.path.exists(target):
                    raise FileExistsError("같은 이름의 파일이 이미 있습니다.")

                marker_path = os.path.join(
                    target_dir, "." + filename + ".auto-mp3"
                )

                # 동영상 파일이 없는 상태에서 남은 이전 표시 파일은 고아 파일이므로 정리
                if os.path.lexists(marker_path):
                    os.unlink(marker_path)

                marker = marker_path if auto_convert else None

                length = int(self.headers.get("Content-Length", 0))
                if length <= 0:
                    raise ValueError("빈 파일은 업로드할 수 없습니다.")

                temp = os.path.join(
                    target_dir, "." + filename + "." + uuid.uuid4().hex + ".uploading"
                )

                remaining = length
                with open(temp, "xb") as f:
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise IOError("업로드 연결이 중단되었습니다.")
                        f.write(chunk)
                        remaining -= len(chunk)

                if os.path.exists(target):
                    raise FileExistsError("같은 이름의 파일이 이미 있습니다.")

                os.link(temp, target)
                os.remove(temp)
                temp = None

                if marker:
                    try:
                        with open(marker, "x", encoding="utf-8") as f:
                            f.write("auto-mp3\n")
                    except Exception:
                        if os.path.exists(target):
                            os.remove(target)
                        raise

                self.send_json(200, {
                    "ok": True,
                    "filename": filename,
                    "auto_convert_queued": bool(marker)
                })
            except FileExistsError as e:
                self.send_json(409, {"error": str(e)})
            except Exception as e:
                self.send_json(400, {"error": str(e)})
            finally:
                if temp and os.path.exists(temp):
                    os.remove(temp)
            return

        self.send_error(404)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if self.handle_probe_host():
            return

        if parsed.path == "/online/status.html":
            self.send_connman_online()
            return

        if parsed.path in ("/", "/dashcam"):
            # 차 브라우저가 실제로 Pi 까지 왔는지 진단 기록에 남긴다
            self.note_client("화면열기")

        if (parsed.path.startswith("/api/manage/") or parsed.path.startswith("/api/dashcam/")) \
                and not self.require_session():
            return

        if parsed.path == "/api/manage/pin":
            self.send_json(200, {"is_default": pin_is_default()})
            return

        if parsed.path == "/api/manage/netlog":
            body = read_netlog().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/manage/wifi":
            try:
                self.send_json(200, wifi_status())
            except Exception as e:
                self.send_json(500, {"error": str(e)})
            return

        if parsed.path == "/api/manage/wifi/scan":
            try:
                self.send_json(200, {"networks": wifi_scan()})
            except Exception as e:
                self.send_json(500, {"error": "Wi-Fi 를 검색하지 못했습니다: " + str(e)})
            return

        if parsed.path == "/dashcam":
            body = DASHCAM_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/dashcam/events":
            try:
                data = list_dashcam_events()
                data["is_default"] = pin_is_default()
                self.send_json(200, data)
            except Exception as e:
                self.send_json(500, {"error": str(e)})
            return

        if parsed.path == "/api/dashcam/event":
            try:
                self.send_json(200, dashcam_event_detail(qs.get("id", [""])[0]))
            except FileNotFoundError as e:
                self.send_json(404, {"error": str(e)})
            except Exception as e:
                self.send_json(400, {"error": str(e)})
            return

        if parsed.path == "/manage":
            body = MANAGER_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/manage/list":
            try:
                root = qs.get("root", [""])[0]
                rel = qs.get("dir", [""])[0]
                target = safe_manage_dir(root, rel)
                folders, files = [], []

                if os.path.isdir(target):
                    allowed = (
                        {".mp4", ".webm"} if root == "MV"
                        else {".mp3", ".flac", ".wav", ".m4a", ".ogg"}
                    )
                    for name in sorted(os.listdir(target)):
                        if name.startswith("."):
                            continue
                        full = os.path.join(target, name)
                        if os.path.islink(full):
                            continue
                        if os.path.isdir(full):
                            folders.append(name)
                        elif os.path.isfile(full):
                            if os.path.splitext(name)[1].lower() in allowed:
                                files.append(name)

                self.send_json(200, {"folders": folders, "files": files})
            except Exception as e:
                self.send_json(400, {"error": str(e)})
            return
        if parsed.path == "/api/subtitles":
            try:
                root = qs.get("root", [""])[0]
                video_rel = qs.get("video", [""])[0]
                tracks = get_subtitle_tracks(root, video_rel)
                self.send_json(200, {"tracks": tracks})
            except FileNotFoundError as e:
                self.send_json(404, {"error": str(e), "tracks": []})
            except Exception as e:
                self.send_json(400, {"error": str(e), "tracks": []})
            return

        if parsed.path == "/":
            root = qs.get("root", ["mp3"])[0]
            if root not in ("MV", "mp3"):
                root = "mp3"
            req_dir = qs.get("dir", [""])[0]
            cur_dir, folders, files = get_dir_contents(root, req_dir)
            html = (HTML_TEMPLATE
                .replace("__ROOT_JSON__", json.dumps(root))
                .replace("__CUR_DIR_JSON__", json.dumps(cur_dir, ensure_ascii=False))
                .replace("__FOLDERS_JSON__", json.dumps(folders, ensure_ascii=False))
                .replace("__FILES_JSON__", json.dumps(files, ensure_ascii=False))
                .encode("utf-8"))
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
        elif parsed.path == "/api/dir":
            root = qs.get("root", [""])[0]
            req_dir = qs.get("dir", [""])[0]
            cur_dir, folders, files = get_dir_contents(root, req_dir)
            body = json.dumps({"root": root, "curDir": cur_dir, "folders": folders, "files": files}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/api/selection":
            body = json.dumps(load_sel(), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/api/recursive":
            root = qs.get("root", [""])[0]
            req_dir = qs.get("dir", [""])[0]
            rec_files = get_recursive_files(root, req_dir)
            body = json.dumps(rec_files, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

if __name__ == "__main__":
    for d in (MV_DIR, MP3_DIR):
        os.makedirs(d, exist_ok=True)
    HTTPServer(("0.0.0.0", PORT), MediaHandler).serve_forever()
