# ggomtplayer

**TeslaUSB 위에서 돌아가는 차량용 웹 미디어 플레이어** · v0.1

Raspberry Pi Zero 2 W 에 [TeslaUSB](https://github.com/marcone/teslausb) 를 설치했다면, 명령 한 줄로 ggomtplayer 를 추가할 수 있습니다.
테슬라 브라우저로 Pi 안의 MP3·뮤직비디오를 재생하고, 블랙박스(TeslaCam) 기능은 그대로 씁니다.

<p align="center">
  <img src="docs/images/classic-eq.png" width="49%" alt="Classic EQ 시각화">
  <img src="docs/images/spectrum-flow.png" width="49%" alt="Spectrum Flow 시각화">
</p>

## 주요 기능

- 🎵 **MP3 / 동영상(MP4·WEBM) 재생**: 폴더 탐색, 체크한 곡만 재생, 하위 폴더 포함
- 🔀 **셔플·반복**: 한 바퀴 안에서 같은 곡이 다시 나오지 않는 라운드 방식 셔플, 재생 중 체크한 곡도 바로 반영
- 📊 **음악 시각화**: Classic EQ(그래픽 이퀄라이저), VJ Visuals, Spectrum Flow(스펙트럼 워터폴)
- 🎬 **MV → MP3 자동 변환**: 업로드할 때 'mp3 자동변환'을 체크하면 FFmpeg 로 MP3 생성
- 📝 **자막**: 동영상과 같은 이름의 `.smi` / `.srt` 자동 표시
- 📁 **파일 관리 화면**: 업로드, 새 폴더, 이름 변경(MP3도 함께), 이동, 삭제
- 📶 **차량용 핫스팟**: 집 Wi-Fi 연결은 유지한 채, 차에서 접속할 Wi-Fi 를 동시에 운영
- 🖥️ **테슬라 전체화면**: '모니터 전체' 버튼

> ⚠️ **안전 운전**: 동영상은 주차 중에만 보세요. 주행 중에는 음악(MP3)만 사용하세요.

---

## 설치 흐름 한눈에

ggomtplayer 는 **SD 카드를 컴퓨터에 꽂은 채로 설치하는 것이 아닙니다.**
SD 카드에 TeslaUSB 를 구운 뒤 Pi 에 꽂아 켜고, Pi 가 집 Wi-Fi 에 연결되면 **컴퓨터에서 Wi-Fi 로 Pi 에 원격 접속(SSH)** 해서 명령 한 줄을 실행합니다.

```
 [컴퓨터]                         [Raspberry Pi]                         [차]
 ① SD 카드에 TeslaUSB 굽기   →   ③ SD 꽂고 전원 연결 (집 안)
 ② 설정 파일(Wi-Fi) 만들기        ④ TeslaUSB 자동 설치 (5~10분)
                                  ⑤ 컴퓨터에서 SSH 접속
                                  ⑥ ggomtplayer 설치 명령 한 줄   →   ⑧ USB 포트에 연결
                                  ⑦ 재부팅                              핫스팟 접속 → 재생
```

- 설치는 **집 안에서**, Pi 가 **집 Wi-Fi(인터넷)** 에 닿는 곳에서 합니다. 차에 꽂을 필요는 없습니다.
- 설치하는 동안 Pi 전원은 휴대폰 충전기나 컴퓨터 USB 포트 어느 쪽이든 됩니다.
- 컴퓨터와 Pi 는 **같은 집 Wi-Fi** 에 있어야 합니다.

## 준비물

| 항목 | 설명 |
|---|---|
| Raspberry Pi Zero 2 W | 시험한 보드입니다 |
| microSD 카드 + 카드 리더 | **64GB 이상** (TeslaUSB 는 OS 외에 32GB 이상의 빈 공간이 없으면 설치를 멈춥니다. 32GB 카드는 안 됩니다) |
| 데이터 전송 USB 케이블 | 차와 연결할 때 사용 (충전 전용 케이블은 안 됨) |
| 컴퓨터 | Windows / macOS / Linux. SD 카드 굽기와 SSH 접속에 사용 |
| 집 Wi-Fi (2.4GHz) | 설치할 때 인터넷이 필요합니다 (TeslaUSB·FFmpeg 다운로드). Pi Zero 2 W 는 **5GHz 를 지원하지 않습니다** |

---

## 설치 (처음부터)

### ① 컴퓨터: SD 카드에 TeslaUSB 굽기

1. [TeslaUSB 릴리스 페이지](https://github.com/marcone/teslausb/releases)에서 최신 이미지를 내려받습니다.
2. [Raspberry Pi Imager](https://www.raspberrypi.com/software/) 를 열고 **운영체제 → 맨 아래 "Use custom"** 으로 그 이미지를 선택해 SD 카드에 굽습니다.
3. 굽기 전에 **"OS 커스터마이징 설정을 적용할까요?"** 라고 물으면 **아니요(No)** 를 누르세요. 여기서 사용자·Wi-Fi 를 설정하면 TeslaUSB 자동 설치와 충돌할 수 있습니다. Wi-Fi 는 ② 에서 설정합니다.

### ② 컴퓨터: 설정 파일 고치기

굽기가 끝나면 SD 카드를 컴퓨터에서 뺐다가 다시 꽂습니다. **`bootfs`** 라는 드라이브가 보입니다.

> ⚠️ Windows 에서 **"드라이브를 사용하려면 포맷해야 합니다"** 창이 뜨면 반드시 **취소** 를 누르세요. Windows 가 읽지 못하는 Linux 파티션이라 뜨는 창이며, 포맷하면 SD 카드를 처음부터 다시 구워야 합니다.

`bootfs` 안에 이미 있는 **`teslausb_setup_variables.conf`** 파일을 메모장 등으로 열어, **내용을 모두 지우고** 아래 4줄로 바꾼 뒤 저장합니다.

```bash
export SSID='우리집와이파이이름'
export WIFIPASS='우리집와이파이비밀번호'
export CAM_SIZE=20G
export ARCHIVE_SYSTEM=none
```

- `SSID`, `WIFIPASS` 에는 **집 Wi-Fi** 를 넣습니다. 따옴표(`'`)로 감싸세요.
- 공유기가 2.4GHz 와 5GHz 이름을 따로 쓰면 (예: `우리집`, `우리집_5G`) **2.4GHz 쪽 이름**을 넣으세요. 5GHz 이름을 넣으면 Wi-Fi 연결에 실패해 설치가 진행되지 않습니다.
- 비밀번호에 작은따옴표(`'`)가 들어 있으면 `export WIFIPASS=$'pass\'word'` 처럼 `$'…'` 로 감싸고 `'` 앞에 `\` 를 붙입니다.
- ❌ **`AP_SSID`, `AP_PASS` 는 넣지 마세요.** TeslaUSB 내장 핫스팟은 비밀번호를 쓰는데, Pi Zero 2 W 에서는 통신이 되지 않는 경우가 많습니다. 핫스팟은 ggomtplayer 가 대신 만듭니다.
- 새 파일을 만들지 말고 있는 파일을 고치세요. 새로 만들면 Windows 에서 `.conf.txt` 로 저장되기 쉽습니다.
- 저장한 뒤 **꺼내기(안전하게 제거)** 를 하고 SD 카드를 뺍니다.
- 파티션은 따로 나눌 필요가 없습니다. ggomtplayer 는 TeslaUSB 가 만든 `/backingfiles` 안에 폴더를 만들어 씁니다. 다만 `CAM_SIZE`(블랙박스)와 `MUSIC_SIZE`(USB 음악)가 클수록 동영상 넣을 공간이 줄어듭니다. 설치 프로그램이 남는 공간을 알려 줍니다.

### ③ Pi: SD 카드 꽂고 전원 연결

SD 카드를 Pi 에 꽂고 전원을 연결합니다. 집 Wi-Fi 가 닿는 곳이면 됩니다.

### ④ Pi: TeslaUSB 자동 설치 기다리기 (10~20분)

Pi 가 스스로 집 Wi-Fi 에 접속해 TeslaUSB 를 내려받아 설치하고 몇 번 재부팅합니다. 인터넷 속도에 따라 더 걸릴 수 있으니 전원을 뽑지 말고 기다리세요.
초록 LED 가 단계별로 2·3·4·5번씩 깜빡이다가, 마지막 재부팅 후 **1초 간격으로 일정하게 깜빡이면** 끝난 것입니다.

- LED 가 **빠르게 계속 번쩍이면** 설치 중 오류입니다. 전원을 뽑고 SD 카드를 컴퓨터에 꽂아 `bootfs` 의 **`teslausb-headless-setup.log`** 마지막 부분을 확인하세요 (대부분 Wi-Fi 이름·비밀번호 오류).

### ⑤ 컴퓨터: Pi 에 원격 접속 (SSH)

컴퓨터에서 터미널을 엽니다 (Windows: 시작 → **PowerShell**, macOS: **터미널**).

```bash
ssh pi@teslausb.local
```

- 처음 접속할 때 `Are you sure you want to continue connecting` 이 나오면 `yes` 입력
- 기본 아이디 / 비밀번호: **`pi`** / **`raspberry`** (TeslaUSB 이미지 기본값. 비밀번호는 입력해도 화면에 표시되지 않습니다)
- 접속되면 화면 앞부분이 `pi@teslausb:~ $` 로 바뀝니다. 이제부터 입력하는 명령은 Pi 에서 실행됩니다.
- 기본 비밀번호는 바꾸는 것을 권장합니다. TeslaUSB 는 시스템을 읽기 전용으로 잠가 두므로 먼저 쓰기 가능으로 풀어야 합니다:
  ```bash
  sudo /root/bin/remountfs_rw
  passwd
  ```
- `teslausb.local` 로 접속이 안 되면, 공유기 관리 화면에서 Pi 의 IP 주소를 찾아 `ssh pi@192.168.x.x` 로 접속하세요. 컴퓨터가 5GHz, Pi 가 2.4GHz 에 붙어 있으면 공유기에 따라 `teslausb.local` 이름을 찾지 못합니다 (IP 로는 접속됩니다).

### ⑥ Pi: ggomtplayer 설치 (명령 한 줄)

`pi@teslausb:~ $` 화면에서 그대로 붙여 넣습니다.

```bash
curl -fsSL https://raw.githubusercontent.com/ggomcode/ggomtplayer/main/install.sh | sudo bash
```

설치 프로그램이 순서대로 묻습니다. 대부분 **Enter** 만 누르면 기본값으로 진행됩니다.

1. 핫스팟을 설정할지 (기본: 예)
2. 핫스팟 이름(SSID) (기본: `ggomtplayer`)
3. 핫스팟 주소 (기본: `192.168.0.1`, 집 공유기가 `192.168.0.x` 를 쓰면 자동으로 `192.168.50.1`)
4. 핫스팟 채널 (기본: 지금 집 Wi-Fi 채널)
5. 요약을 확인하고 **`yes`** 입력

설치가 끝나면 **집에서 접속**·**차에서 접속** 주소가 표시됩니다. 차에서 접속 주소는 ⑧ 에서 쓰니 적어 두세요.

### ⑦ Pi: 재부팅

```bash
sudo reboot
```

1~2분 뒤 휴대폰으로 확인합니다.

1. Wi-Fi 목록에서 핫스팟(예: `ggomtplayer`)에 연결합니다. "인터넷 없음" 경고가 나오면 **연결 유지** 를 고르세요.
2. 휴대폰 브라우저에서 **차에서 접속** 주소(예: `http://192.168.0.1:8080`)를 열어 플레이어가 보이면 성공입니다.

### ⑧ 차: 연결하고 재생

1. Pi 의 **USB 데이터 포트**(PWR 가 아닌 쪽)를 데이터 케이블로 차량 USB 포트에 연결합니다.
2. 테슬라 화면 → Wi-Fi → 설치할 때 정한 핫스팟(예: `ggomtplayer`)에 연결합니다.
3. 테슬라 브라우저에서 설치가 끝날 때 표시된 **차에서 접속** 주소를 엽니다 (예: `http://192.168.0.1:8080`, ipTIME 등 `192.168.0.x` 공유기를 쓰는 집이면 `http://192.168.50.1:8080`).

---

## 설치 프로그램이 하는 일

| 단계 | 내용 |
|---|---|
| 사전 점검 | TeslaUSB 설치 여부, 저장 공간, Python, 보드 확인 |
| FFmpeg | 보드에 맞는 정적 빌드를 내려받아 MD5 검증 후 설치 (라이선스 문서 함께 보관) |
| 플레이어 | 웹 플레이어·자동 변환기 설치, 부팅 시 자동 실행 등록 |
| 핫스팟 | 필요한 패키지(`iw`, `nftables`, `dnsmasq-base`)가 없으면 설치, NetworkManager 상태 폴더를 `/mutable` 로 이동(읽기 전용 루트에서 DHCP 동작), 부팅 시 가상 Wi-Fi(`ap0`) 생성, 비밀번호 없는 핫스팟, 방화벽 |

여러 번 실행해도 안전합니다. **업데이트할 때도 같은 명령을 다시 실행**하면 됩니다.
미디어·체크 상태·FFmpeg 는 그대로 남고, 이전에 정한 핫스팟 이름·주소가 기본값으로 나옵니다.

질문 없이 설치하려면 옵션을 붙이세요 (`curl … | sudo bash -s -- --yes --ssid "내차"`).

| 옵션 | 뜻 |
|---|---|
| `--ssid NAME` | 핫스팟 이름 |
| `--ap-ip ADDR` | 핫스팟 주소 (끝자리 1~9) |
| `--channel N` | 핫스팟 채널 (1~13) |
| `--no-hotspot` | 핫스팟 없이 플레이어만 (이미 있으면 정리) |
| `--ffmpeg FILE` | 내려받지 않고 이 FFmpeg 사용 |
| `--skip-ffmpeg` | FFmpeg 설치 안 함 (MP3 변환 꺼짐) |
| `--yes` | 확인 질문 없이 진행 |

---

## 사용법

### 접속 주소

| 어디서 | 주소 |
|---|---|
| 차 (핫스팟) | `http://<핫스팟 주소>:8080` (설치할 때 정한 주소, 기본 `192.168.0.1` 또는 `192.168.50.1`) |
| 집 (같은 Wi-Fi) | `http://<Pi 주소>:8080` (설치가 끝날 때 표시) |

### 미디어 넣기

플레이어 화면의 **파일 관리** 에서 올립니다. 집 Wi-Fi 에서 휴대폰이나 컴퓨터로 올리면 빠릅니다.

| 폴더 | 넣는 파일 |
|---|---|
| `MV` | 동영상 (`.mp4`, `.webm`) + 같은 이름의 자막 (`.smi`, `.srt`) |
| `mp3` | 음악 (`.mp3`, `.flac`, `.wav`, `.m4a`, `.ogg`) |

`MV` 에 올릴 때 **'mp3 자동변환'** 을 체크하면 1~2분 뒤 `mp3` 폴더의 같은 위치에 MP3 가 생깁니다.

---

## 핫스팟에 비밀번호가 없는 이유

Raspberry Pi Zero 2 W 중 일부 보드의 Wi-Fi 칩(BCM43430/2, 펌웨어 9.88.4.77)은 **집 Wi-Fi 와 핫스팟을 동시에 쓸 때 암호화(WPA) 통신이 깨지는 문제**가 있습니다 ([RPi-Distro/firmware-nonfree#59](https://github.com/RPi-Distro/firmware-nonfree/issues/59)). 비밀번호를 걸면 접속과 IP 할당까지는 되는데, 플레이어가 열리지 않습니다.

그래서 ggomtplayer 는 비밀번호 없는 핫스팟을 만들고, 대신 **방화벽**으로 보호합니다.

| 핫스팟 쪽에서 | |
|---|---|
| ✅ 허용 | 플레이어(8080), DHCP, DNS |
| ⛔ 차단 | SSH, TeslaUSB 웹(블랙박스 영상), 집 네트워크·인터넷으로의 통과 |

근처 사람이 핫스팟에 접속하면 플레이어는 볼 수 있다는 점을 알아 두세요.

---

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| `ssh pi@teslausb.local` 접속 안 됨 | TeslaUSB 설치가 끝났는지(LED), 컴퓨터와 Pi 가 같은 Wi-Fi 인지. 공유기에서 Pi IP 를 찾아 IP 로 접속 |
| 설치 중 "TeslaUSB 가 설치된 Pi 가 아닙니다" | TeslaUSB 이미지가 아닌 일반 Raspberry Pi OS 에서 실행한 경우. ① 단계부터 진행 |
| 설치 중 "AP_SSID 가 설정되어 있습니다" | 설정 파일은 설치 후 Pi 안으로 옮겨집니다. `sudo /root/bin/remountfs_rw` 후 `sudo nano /root/teslausb_setup_variables.conf` 에서 `AP_SSID`·`AP_PASS` 줄 앞에 `#` 을 붙이고 저장한 뒤 설치를 다시 실행 |
| TeslaUSB 설치가 끝나지 않음 (LED 가 빠르게 번쩍임) | SD 카드를 컴퓨터에 꽂아 `bootfs` 의 `teslausb-headless-setup.log` 확인. Wi-Fi 이름(2.4GHz)·비밀번호, SD 카드 용량(64GB 이상) 확인 |
| 핫스팟이 안 보임 | 재부팅했는지. `ip -br addr` 에 `ap0` 가 있는지 |
| 핫스팟에 붙는데 IP 를 못 받음 | `ls -ld /var/lib/NetworkManager` 가 `/mutable/...` 링크인지. 아니면 설치를 다시 실행 |
| 핫스팟에 붙는데 페이지가 안 열림 | 주소 앞에 `http://` 를 붙였는지. 휴대폰이 "인터넷 없음" 으로 연결을 끊지 않았는지 |
| 핫스팟이 가끔 끊김 | 공유기 2.4GHz 채널을 **고정**하고, 같은 채널로 설치를 다시 실행 |
| MP3 변환이 안 됨 | `sudo tail -20 /mutable/ggomtplayer/logs/auto-convert.log`. FFmpeg 경고가 있었다면 인터넷 연결 후 설치를 다시 실행 |
| 차가 USB 를 인식하지 못함 | Pi 의 **PWR 포트가 아닌 USB 포트**에 꽂았는지, 데이터 케이블인지 |

상태 확인:

```bash
systemctl status ggomtplayer ggomtplayer-convert --no-pager
sudo journalctl -u ggomtplayer -n 50 --no-pager
```

---

## 제거

```bash
sudo /mutable/ggomtplayer/uninstall.sh           # 프로그램·핫스팟 제거 (미디어는 남김)
sudo /mutable/ggomtplayer/uninstall.sh --purge   # 미디어와 FFmpeg 까지 모두 삭제
sudo reboot
```

---

## 파일 위치

| 경로 | 내용 |
|---|---|
| `/mutable/ggomtplayer/` | 프로그램, 로그, 체크 상태, 설정(`ggomtplayer.env`) |
| `/backingfiles/ggomtplayer/library/MV` | 동영상 |
| `/backingfiles/ggomtplayer/library/mp3` | 음악 |
| `/backingfiles/ggomtplayer/tools/ffmpeg` | FFmpeg 와 라이선스 문서(`ffmpeg-*.txt`) |
| `/etc/systemd/system/ggomtplayer*.service` | 서비스 4개 (플레이어, 변환기, ap0, 방화벽) |

---

## 라이선스

**ggomtplayer** 는 [MIT 라이선스](LICENSE)로 배포됩니다.

**FFmpeg 에 대하여**

- ggomtplayer 저장소는 FFmpeg 를 **포함하거나 재배포하지 않습니다.**
- 설치 프로그램이 사용자의 Pi 에서 [johnvansickle.com](https://johnvansickle.com/ffmpeg/) 의 FFmpeg 정적 빌드를 **직접 내려받습니다.** 이 빌드는 [GNU GPL 버전 3](https://www.gnu.org/licenses/gpl-3.0.html) 으로 배포되며, 소스 코드와 빌드 정보는 배포처에서 확인할 수 있습니다.
- ggomtplayer 는 FFmpeg 를 라이브러리로 링크하지 않고, **별도 프로그램(명령줄)으로 실행**만 합니다.
- 설치 후 FFmpeg 라이선스 전문은 `/backingfiles/ggomtplayer/tools/ffmpeg-GPLv3.txt` 에 보관됩니다.
- ggomtplayer 가 미리 설치된 SD 카드 이미지처럼 **FFmpeg 를 포함해 재배포하는 경우에는**, 재배포하는 사람이 GPLv3 의무(대응하는 소스 제공, 라이선스 고지 등)를 지켜야 합니다.

**상표**

Tesla 는 Tesla, Inc. 의, FFmpeg 는 Fabrice Bellard 의 상표입니다. ggomtplayer 는 Tesla, Inc., TeslaUSB 프로젝트, FFmpeg 프로젝트와 관련이 없는 개인 프로젝트입니다.
