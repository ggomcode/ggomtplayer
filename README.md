# ggomtplayer

**TeslaUSB 위에서 돌아가는 차량용 웹 미디어 플레이어** · v0.1

Raspberry Pi Zero 2 W 에 [TeslaUSB](https://github.com/marcone/teslausb) 를 구울 때 파일 하나를 더 넣거나(간편 설치), 설치 후 명령 한 줄로 ggomtplayer 를 추가할 수 있습니다.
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
- 📁 **파일 관리 화면**: 업로드, 새 폴더, 이름 변경(MP3도 함께), 이동, 삭제 (6자리 PIN 으로 보호)
- 📶 **차량용 핫스팟**: 집 Wi-Fi 연결은 유지한 채, 차에서 접속할 Wi-Fi 를 동시에 운영
- 🖥️ **테슬라 전체화면**: '모니터 전체' 버튼

> ⚠️ **안전 운전**: 동영상은 주차 중에만 보세요. 주행 중에는 음악(MP3)만 사용하세요.

---

## 설치 방법 고르기

ggomtplayer 는 [TeslaUSB](https://github.com/marcone/teslausb) 를 구운 SD 카드에 덧붙여 설치합니다. 방법은 두 가지입니다.

| | 간편 설치 (베타) | 일반 설치 |
|---|---|---|
| 하는 일 | SD 카드를 준비할 때 **파일 하나를 더 복사**하고 기다리기 | Pi 에 **원격 접속(SSH)** 해서 명령 한 줄 실행 |
| 터미널(명령어) | 필요 없음 | 필요함 |
| 걸리는 시간 | 30~40분 (대부분 기다리기) | 30분 안팎 |
| 상태 | 새 방법이라 아직 실제 기기 시험 전입니다. 안 되면 일반 설치로 이어서 하면 됩니다 | 기존 방법 |

**방법은 SD 카드를 준비할 때 정해집니다.** Pi 를 켠 뒤에는 고르는 화면이 없습니다.

- ③ 에서 `bootfs` 의 **`run_once` 파일을 ggomtplayer 것으로 바꾸면 → 간편 설치.** TeslaUSB 설치가 끝나면 ggomtplayer 가 아무것도 묻지 않고 기본값(핫스팟 이름 `ggomtplayer`)으로 자동 설치됩니다.
- **`run_once` 를 그대로 두면 → 일반 설치.** TeslaUSB 만 설치되고, ⑤·⑥ 에서 직접 SSH 로 접속해 설치합니다. 이때 핫스팟 이름 등을 고를 수 있습니다.

①·② 는 두 방법이 같습니다. 간편 설치를 했더라도 나중에 ⑤·⑥ 처럼 설치 명령을 다시 실행해 핫스팟 이름을 바꿀 수 있고 (`--ssid "새이름"`), 간편 설치가 실패했을 때도 ⑤·⑥ 으로 이어서 하면 됩니다.

- 설치는 **집 안에서**, Pi 가 **집 Wi-Fi(인터넷)** 에 닿는 곳에서 합니다. 차에 꽂을 필요는 없습니다.
- 설치하는 동안 Pi 전원은 휴대폰 충전기나 컴퓨터 USB 포트 어느 쪽이든 됩니다 (아래 [포트 구분](#pi-의-포트-두-개-구분하기) 참고).

## 준비물

### 사야 할 것

| 항목 | 고르는 법 |
|---|---|
| **Raspberry Pi Zero 2 W** | 이름에 **Zero 2 W** 가 들어간 제품인지 확인하세요 (Zero, Zero W 는 다른 제품입니다). 핀이 납땜된 **Zero 2 WH** 도 됩니다 (핀은 쓰지 않음). 케이스는 있으면 좋지만 없어도 됩니다 |
| **microSD 카드** | **64GB 이상** (TeslaUSB 는 OS 외에 32GB 이상의 빈 공간이 없으면 설치를 멈춥니다. 32GB 카드는 안 됩니다). 블랙박스가 계속 기록하므로 **고내구성(High Endurance)** 제품을 권장합니다 |
| **microSD 카드 리더** | 컴퓨터에 microSD 슬롯이 없을 때 |
| **차량 연결용 데이터 케이블** | **micro USB (B) ↔ USB-A** 케이블. 반드시 **데이터 전송이 되는** 케이블이어야 합니다 (아래 설명 참고) |
| 설치용 전원 (선택) | 집에서 설치할 때 쓸 휴대폰 충전기(5V 2A 이상)와 micro-USB 케이블. 이미 있는 것을 써도 되고, 컴퓨터 USB 포트에 연결해도 됩니다 |

#### 데이터 케이블 고르기

Pi 는 이 케이블 하나로 차에서 **전원도 받고, 차와 데이터도 주고받습니다** (차는 Pi 를 블랙박스용 USB 저장장치로 인식합니다).

- **모양:** Pi 쪽은 **micro USB (B)**, 차 쪽은 **USB-A** (흔히 보는 넓적한 직사각형 단자).
  - 차의 USB 포트가 USB-C 뿐이라면 **micro USB ↔ USB-C** 데이터 케이블을 사세요.
- **데이터 전송 지원 여부가 가장 중요합니다.** 생김새가 같아도 **충전 전용** 케이블은 안쪽에 데이터 선이 없어서, Pi 에 전원은 들어가지만 차가 Pi 를 인식하지 못합니다 (블랙박스·음악 모두 동작 안 함).
  - 살 때 상품 설명에 **"데이터 전송"**, **"데이터 + 충전"**, **"Sync"** 같은 표시가 있는 것을 고르세요. "충전 전용"이라고 적힌 것은 피하세요.
  - 휴대폰 살 때 들어 있던 케이블은 대부분 데이터 전송이 되지만, 저가 케이블·보조배터리 번들 케이블은 충전 전용인 경우가 많습니다.
  - 너무 긴 케이블보다 **1m 이하**가 전원·신호가 안정적입니다.
- **확인 방법:** TeslaUSB 설치(④)가 끝난 뒤, 이 케이블로 Pi 의 **USB 포트**(가운데 쪽)를 컴퓨터에 연결해 보세요. 1~2분 뒤 컴퓨터에 `CAM` 드라이브가 나타나면 데이터 케이블이 맞습니다.

### 이미 있어야 할 것

| 항목 | 설명 |
|---|---|
| 컴퓨터 | Windows / macOS / Linux. SD 카드 굽기에 사용 |
| 휴대폰 | 설치가 끝났는지 확인할 때 사용 |
| 집 Wi-Fi (2.4GHz) | 설치할 때 인터넷이 필요합니다 (TeslaUSB·FFmpeg 다운로드). Pi Zero 2 W 는 **5GHz 를 지원하지 않습니다** |

### Pi 의 포트 두 개 구분하기

Pi Zero 2 W 의 긴 쪽 가장자리에 micro-USB 포트가 두 개 있고, 보드에 글씨가 인쇄되어 있습니다.

| 포트 | 위치 | 쓰임 |
|---|---|---|
| **PWR IN** | 모서리 쪽 | 전원만 들어갑니다. 집에서 설치할 때 충전기를 여기에 꽂으면 편합니다 |
| **USB** | 가운데 쪽 | 데이터와 전원이 함께 들어갑니다. **차에는 반드시 이 포트**에 꽂습니다 (이 포트 하나로 전원도 들어오므로 PWR IN 에는 아무것도 꽂지 않습니다) |

SD 카드 슬롯은 반대쪽 짧은 가장자리에 있습니다. 카드는 글씨 면이 위로 오게 끝까지 밀어 넣습니다.

---

## 설치

### ① 컴퓨터: SD 카드에 TeslaUSB 굽기

1. [TeslaUSB 릴리스 페이지](https://github.com/marcone/teslausb/releases/latest) 아래쪽 **Assets** 에서 이름이 `teslausb` 로 시작하는 **이미지 파일**(수백 MB, `.zip` 또는 `.xz`)을 내려받습니다. `Source code` 는 받지 마세요. 압축은 풀지 않아도 됩니다.
2. [Raspberry Pi Imager](https://www.raspberrypi.com/software/) 를 설치해 열고 순서대로 고릅니다.
   - **장치**: Raspberry Pi Zero 2 W
   - **운영체제**: 목록 맨 아래 **Use custom** → 1 에서 받은 파일
   - **저장소**: SD 카드
3. **"OS 커스터마이징 설정을 적용할까요?"** 라고 물으면 **아니요(No)** 를 누르세요. 여기서 사용자·Wi-Fi 를 설정하면 TeslaUSB 자동 설치와 충돌할 수 있습니다. Wi-Fi 는 ② 에서 설정합니다.
4. 굽기가 끝날 때까지 기다립니다.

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

- `SSID`, `WIFIPASS` 에는 **집 Wi-Fi** 이름과 비밀번호를 넣습니다. 앞뒤 따옴표(`'`)는 그대로 두세요.
- 공유기가 2.4GHz 와 5GHz 이름을 따로 쓰면 (예: `우리집`, `우리집_5G`) **2.4GHz 쪽 이름**을 넣으세요. 5GHz 이름을 넣으면 Wi-Fi 연결에 실패해 설치가 진행되지 않습니다.
- `CAM_SIZE` 는 블랙박스 영상에 쓸 크기입니다. 나머지 공간에 음악·동영상을 넣습니다.

  | SD 카드 | `CAM_SIZE` | 음악·동영상에 쓸 수 있는 양 (대략) |
  |---|---|---|
  | 64GB | `20G` | 약 25GB |
  | 128GB | `40G` | 약 60GB |
  | 256GB 이상 | `60G` | 약 150GB 이상 |

- 비밀번호에 작은따옴표(`'`)가 들어 있으면 `export WIFIPASS=$'pass\'word'` 처럼 `$'…'` 로 감싸고 `'` 앞에 `\` 를 붙입니다.
- ❌ **`AP_SSID`, `AP_PASS`, `MUSIC_SIZE` 는 넣지 마세요.** 핫스팟은 ggomtplayer 가 만들고 (TeslaUSB 내장 핫스팟은 Pi Zero 2 W 에서 통신이 안 되는 경우가 많습니다), 음악은 ggomtplayer 로 듣습니다.
- 새 파일을 만들지 말고 있는 파일을 고치세요. 새로 만들면 Windows 에서 `.conf.txt` 로 저장되기 쉽습니다.

### ③ 간편 설치만: `run_once` 파일 바꾸기 (베타)

> 일반 설치(SSH)로 할 거라면 이 단계를 건너뛰세요.

1. [easy-install/run_once](https://github.com/ggomcode/ggomtplayer/blob/main/easy-install/run_once) 페이지를 열고, 오른쪽 위 **다운로드 버튼(Download raw file, ↓ 모양)** 을 누릅니다.
2. 받은 파일 이름이 정확히 **`run_once`** (확장자 없음)인지 확인합니다. `run_once.txt` 로 받아졌다면 이름에서 `.txt` 를 지웁니다.
3. 그 파일을 `bootfs` 에 복사합니다. 같은 이름의 파일이 이미 있으니 **덮어쓰기(바꾸기)** 를 고릅니다.

- ⚠️ `run_once` 는 **메모장으로 열어 저장하지 마세요.** 줄바꿈 형식이 바뀌어 실행되지 않습니다.
- TeslaUSB 설치가 끝나면 이 파일이 ggomtplayer 를 **기본값**으로 설치합니다. 핫스팟 이름은 `ggomtplayer` 이고, 비밀번호는 없습니다. 이름은 나중에 바꿀 수 있습니다.

모든 파일을 저장했으면 **꺼내기(안전하게 제거)** 를 하고 SD 카드를 뺍니다.

### ④ Pi: SD 카드 꽂고 전원 연결, 기다리기

SD 카드를 Pi 에 꽂고 전원을 연결합니다 (충전기는 **PWR IN** 포트에). 전원 버튼은 없고, 전원을 꽂으면 바로 켜집니다. Pi 가 스스로 집 Wi-Fi 에 접속해 설치를 진행하고 몇 번 재부팅합니다. **전원을 뽑지 말고 기다리세요.**

| | 끝난 것을 확인하는 방법 |
|---|---|
| **간편 설치** | 30~40분 뒤 휴대폰 Wi-Fi 목록에 **`ggomtplayer`** 가 보이면 끝입니다 → **⑦ 로** |
| **일반 설치** | 15~20분 뒤 컴퓨터 브라우저에서 **`http://teslausb.local`** 을 열어 TeslaUSB 화면이 나오면 TeslaUSB 설치가 끝난 것입니다 (안 열리면 ⑤ 의 IP 찾기 참고) → **⑤ 로** |

- 인터넷 속도에 따라 더 걸릴 수 있습니다. 1시간이 지나도 안 되면 아래를 확인하세요.
- 초록 LED 가 **빠르게 계속 번쩍이면** TeslaUSB 설치 중 오류입니다.
- 확인할 때는 전원을 뽑고 SD 카드를 컴퓨터에 꽂아 `bootfs` 의 로그 파일 마지막 부분을 봅니다.
  - **`teslausb-headless-setup.log`**: TeslaUSB 설치 기록 (대부분 Wi-Fi 이름·비밀번호 오류)
  - **`ggomtplayer-install.log`**: 간편 설치 기록. 3번 실패하면 자동 설치를 멈추니, 그때는 ⑤·⑥ 일반 설치로 이어서 하세요.

### ⑤ 일반 설치만: 컴퓨터에서 Pi 에 원격 접속 (SSH)

컴퓨터에서 터미널을 엽니다 (Windows: 시작 → **PowerShell**, macOS: **터미널**). 아래 명령을 복사해 붙여 넣고 Enter 를 누릅니다. PowerShell 에서는 **마우스 오른쪽 클릭**이 붙여넣기입니다.

```bash
ssh pi@teslausb.local
```

- 처음 접속할 때 `Are you sure you want to continue connecting` 이 나오면 `yes` 입력
- 기본 아이디 / 비밀번호: **`pi`** / **`raspberry`** (TeslaUSB 이미지 기본값. 비밀번호는 입력해도 화면에 표시되지 않습니다)
- 접속되면 화면 앞부분이 `pi@teslausb:~ $` 로 바뀝니다. 이제부터 입력하는 명령은 Pi 에서 실행됩니다.
- `teslausb.local` 로 접속이 안 되면 Pi 의 IP 주소로 접속합니다 (`ssh pi@192.168.x.x`). IP 는 공유기 관리 화면·공유기 앱, 또는 휴대폰의 네트워크 검색 앱(예: Fing)에서 `teslausb` 기기를 찾으면 나옵니다. 컴퓨터가 5GHz, Pi 가 2.4GHz 에 붙어 있으면 공유기에 따라 `teslausb.local` 이름을 찾지 못합니다.
- SD 카드를 다시 구운 뒤 `REMOTE HOST IDENTIFICATION HAS CHANGED` 오류가 나오면 컴퓨터에서 `ssh-keygen -R teslausb.local` 을 실행하고 다시 접속하세요.
- 기본 비밀번호는 바꾸는 것을 권장합니다 (간편 설치를 했어도 같습니다). TeslaUSB 는 시스템을 읽기 전용으로 잠가 두므로 먼저 쓰기 가능으로 풀어야 합니다:
  ```bash
  sudo /root/bin/remountfs_rw
  passwd
  ```

### ⑥ 일반 설치만: ggomtplayer 설치 (명령 한 줄)

`pi@teslausb:~ $` 화면에서 그대로 붙여 넣습니다.

```bash
curl -fsSL https://raw.githubusercontent.com/ggomcode/ggomtplayer/main/install.sh | sudo bash
```

설치 프로그램이 몇 가지를 묻습니다. **잘 모르겠으면 전부 Enter** 를 누르고, 마지막 확인에서만 **`yes`** 를 입력하세요.

1. 핫스팟을 설정할지 (기본: 예)
2. 핫스팟 이름(SSID) (기본: `ggomtplayer`)
3. 핫스팟 주소 (기본: `192.168.0.1`, 집 공유기가 `192.168.0.x` 를 쓰면 자동으로 `192.168.50.1`)
4. 핫스팟 채널 (기본: 지금 집 Wi-Fi 채널)
5. 요약을 확인하고 **`yes`** 입력

설치가 끝나면 **집에서 접속**·**차에서 접속** 주소가 표시됩니다. 적어 둔 뒤 재부팅합니다.

```bash
sudo reboot
```

### ⑦ 휴대폰으로 확인

재부팅 1~2분 뒤 휴대폰으로 확인합니다.

1. 휴대폰의 **모바일 데이터를 잠시 끕니다.** 켜 두면 휴대폰이 인터넷 없는 Wi-Fi 대신 모바일 데이터로 접속을 시도해 페이지가 열리지 않을 수 있습니다.
2. Wi-Fi 목록에서 핫스팟(기본 `ggomtplayer`)에 연결합니다. "인터넷 없음" 경고가 나오면 **연결 유지** 를 고르세요.
3. 브라우저에서 **`http://192.168.0.1:8080`** 을 엽니다. 안 열리면 **`http://192.168.50.1:8080`** 을 엽니다 (집 공유기가 `192.168.0.x` 를 쓰면 이 주소가 됩니다). 플레이어가 보이면 성공입니다.

### ⑧ 차: 연결하고 재생

1. Pi 의 **USB 포트**(가운데 쪽, PWR IN 아님)를 데이터 케이블로 차량 USB 포트에 연결합니다. 이 케이블 하나로 전원도 들어갑니다.
   - 테슬라는 블랙박스용 USB 장치를 **글로브박스 안의 USB 포트**에 꽂도록 안내합니다 (차종·연식에 따라 위치가 다를 수 있습니다). 앞쪽 포트 중에는 충전만 되는 포트도 있습니다.
   - 처음 꽂으면 차 화면 위쪽에 블랙박스(Dashcam) 아이콘이 나타납니다. 안 보이면 차량 설정에서 블랙박스 기능이 켜져 있는지 확인하세요.
2. 테슬라 화면 → Wi-Fi → 핫스팟(기본 `ggomtplayer`)에 연결합니다. Pi 가 켜지는 데 1~2분 걸리니 목록에 없으면 잠시 기다리세요.
3. ⚠️ **"주행 중 연결 상태 유지" 를 켜세요 (꼭 필요).** Wi-Fi 설정 화면에서 연결된 `ggomtplayer` 를 선택하고 **주행 중 연결 상태 유지** (영문 화면: *Remain connected in Drive*) 를 누릅니다.
   - 이 설정이 꺼져 있으면 기어를 D·R 로 바꾸는 순간 테슬라가 핫스팟 연결을 끊어 **주행 중 음악이 멈춥니다.**
   - 한 번 켜 두면 다음부터는 자동으로 유지됩니다. 자세한 내용은 [테슬라 Wi-Fi 연결 안내](https://www.tesla.com/ko_kr/support/connect-to-wifi)를 참고하세요.
4. 테슬라 브라우저에서 ⑦ 에서 열린 주소를 엽니다. **즐겨찾기**에 추가해 두면 다음부터 편합니다.
5. 기어를 D 로 바꾼 뒤에도 음악이 계속 나오는지 한 번 확인하세요 (주차 상태에서 브레이크를 밟고 확인).

> ⚠️ 동영상은 주차 중에만 보세요. 주행 중에는 음악(MP3)만 사용하세요.

### ⑨ 음악·동영상 넣기

플레이어 화면의 **파일 관리** 에서 올립니다. 자세한 내용은 아래 [미디어 넣기](#미디어-넣기)를 보세요.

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

### 파일 관리 PIN

**파일 관리** 에 들어갈 때는 숫자 6자리 PIN 을 묻습니다. 재생은 PIN 없이 됩니다.

- 처음 PIN 은 **`123456`** 입니다. 기본 PIN 으로 들어가면 화면 위에 변경 안내가 나옵니다.
- 파일 관리 화면의 **PIN 변경** 버튼에서 지금 PIN 과 새 PIN(숫자 6자리, `123456` 제외)을 넣어 바꿉니다. 바꾸면 다른 기기에서 열려 있던 파일 관리 화면은 PIN 을 다시 묻습니다.
- 한 번 넣으면 그 브라우저 탭에서는 12시간 동안 다시 묻지 않습니다.
- 5번 연속 틀리면 30초 동안 잠기고, 계속 틀리면 잠금 시간이 두 배씩 늘어납니다(최대 1시간).

**PIN 을 잊었을 때**: 집 Wi-Fi 에서 SSH 로 접속해 아래를 실행하면 `123456` 으로 돌아갑니다.

```bash
sudo rm /mutable/ggomtplayer/state/pin.json
sudo systemctl restart ggomtplayer
```

---

## 핫스팟에 비밀번호가 없는 이유

Raspberry Pi Zero 2 W 중 일부 보드의 Wi-Fi 칩(BCM43430/2, 펌웨어 9.88.4.77)은 **집 Wi-Fi 와 핫스팟을 동시에 쓸 때 암호화(WPA) 통신이 깨지는 문제**가 있습니다 ([RPi-Distro/firmware-nonfree#59](https://github.com/RPi-Distro/firmware-nonfree/issues/59)). 비밀번호를 걸면 접속과 IP 할당까지는 되는데, 플레이어가 열리지 않습니다.

그래서 ggomtplayer 는 비밀번호 없는 핫스팟을 만들고, 대신 **방화벽**으로 보호합니다.

| 핫스팟 쪽에서 | |
|---|---|
| ✅ 허용 | 플레이어(8080), DHCP, DNS |
| 🔒 PIN 필요 | 파일 관리(업로드, 이름 변경, 이동, 삭제) |
| ⛔ 차단 | SSH, TeslaUSB 웹(블랙박스 영상), 집 네트워크·인터넷으로의 통과 |

근처 사람이 핫스팟에 접속하면 플레이어로 음악과 동영상을 재생할 수는 있습니다. 파일을 올리거나 지우려면 PIN 이 필요하니 **기본 PIN `123456` 은 꼭 바꿔 두세요.**

---

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| `ssh pi@teslausb.local` 접속 안 됨 | TeslaUSB 설치가 끝났는지(LED), 컴퓨터와 Pi 가 같은 Wi-Fi 인지. 공유기에서 Pi IP 를 찾아 IP 로 접속 |
| 설치 중 "TeslaUSB 가 설치된 Pi 가 아닙니다" | TeslaUSB 이미지가 아닌 일반 Raspberry Pi OS 에서 실행한 경우. ① 단계부터 진행 |
| 설치 중 "AP_SSID 가 설정되어 있습니다" | 설정 파일은 설치 후 Pi 안으로 옮겨집니다. `sudo /root/bin/remountfs_rw` 후 `sudo nano /root/teslausb_setup_variables.conf` 에서 `AP_SSID`·`AP_PASS` 줄 앞에 `#` 을 붙이고 저장한 뒤 설치를 다시 실행 |
| 간편 설치 후 30~40분이 지나도 `ggomtplayer` 핫스팟이 안 보임 | 전원을 뽑고 SD 카드를 컴퓨터에 꽂아 `bootfs` 의 `ggomtplayer-install.log` 확인. 이 파일이 없으면 TeslaUSB 설치가 아직 안 끝났거나(`teslausb-headless-setup.log` 확인), `run_once` 가 실행되지 않은 것입니다(`bootfs` 에 `ran_once` 가 있는지, 메모장으로 저장하지 않았는지). 그래도 안 되면 ⑤·⑥ 일반 설치로 진행 |
| TeslaUSB 설치가 끝나지 않음 (LED 가 빠르게 번쩍임) | SD 카드를 컴퓨터에 꽂아 `bootfs` 의 `teslausb-headless-setup.log` 확인. Wi-Fi 이름(2.4GHz)·비밀번호, SD 카드 용량(64GB 이상) 확인 |
| 핫스팟이 안 보임 | 재부팅했는지. `ip -br addr` 에 `ap0` 가 있는지 |
| 핫스팟에 붙는데 IP 를 못 받음 | `ls -ld /var/lib/NetworkManager` 가 `/mutable/...` 링크인지. 아니면 설치를 다시 실행 |
| 핫스팟에 붙는데 페이지가 안 열림 | 주소 앞에 `http://` 를 붙였는지. 휴대폰이 "인터넷 없음" 으로 연결을 끊지 않았는지 |
| 주차 중에는 되는데 D·R 로 바꾸면 음악이 멈춤 | 테슬라 Wi-Fi 설정에서 `ggomtplayer` 를 선택하고 **주행 중 연결 상태 유지** (*Remain connected in Drive*) 를 켰는지 |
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
