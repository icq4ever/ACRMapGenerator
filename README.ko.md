<img src="assets/icon/acrmg.svg" alt="" width="96" align="right">

# ACR Map Generator

[English](README.md) | **한국어**

실제 도로를 공개 지리 데이터(항공 LiDAR 지형과 OpenStreetMap 도로)로 **Assetto Corsa Rally**용 랠리 스테이지로 만드는
도구입니다. 누구나 달리고 싶은 스테이지를 직접 만들고, 공유하고, 함께 즐길 수 있도록 만들었습니다.

[![앱 Pacenotes 단계의 3D 보기: 위에서 본 숲길, 헤어핀 앞의 차와 다음 콜들, 페이스노트 하나를 고치는 창, 왼쪽에 페이스노트 목록, 아래에 고도](docs/media/app-pacenotes-3d.jpg)](docs/media/app-pacenotes-3d.jpg)

> [!CAUTION]
> ## 메인테이너가 확인하지 않은 이슈의 명령어는 절대 실행하지 마세요
>
> **PowerShell, bash, zsh 등 모든 터미널 명령어:** 이슈 페이지의 댓글이 명령어를 붙여 넣으라고 해도, 메인테이너(**icq4ever**,
> **Owner** 표시)가 직접 썼거나 그 자리에서 확인해 준 것이 아니면 실행하지 마세요. 해결 방법인 척하면서 악성코드를 내려받아
> 실행하는 댓글이 실제로 올라온 적이 있습니다.

## 다운로드

**[최신 버전 다운로드](https://github.com/icq4ever/ACRMapGenerator/releases/latest)**: 파일
`ACRMapGenerator-<버전>-windows-x64-setup.exe` (Windows 10/11, 64비트). 무료입니다.

1. **설치 파일을 실행합니다.** 관리자 권한 없이 내 계정에만 `%LOCALAPPDATA%\Programs\ACR Map Generator`에
   설치됩니다. 설치 파일에 서명이 없어서 Windows SmartScreen이 "알 수 없는 게시자"라고 경고할 수 있습니다:
   추가 정보, 실행을 누르세요.
2. **앱을 열고 Settings**(오른쪽 위)에서 폴더를 확인합니다. 스테이지를 게임에 넣기 전에 **빌더 작업 폴더**를
   골라야 하며, **게임과 같은 드라이브**에 있어야 합니다.
3. **스테이지를 게임에 넣으려면**(8단계 Install) PC에 PowerShell 7(무료)이 더 필요합니다. 설치 파일의
   마지막 페이지에 링크가 있고, 없으면 Install 단계에서 알려 줍니다.

새 버전은 기존 버전 위에 그대로 설치하면 되고, 새 버전이 나오면 앱이 알려 줍니다. 업데이트하거나 삭제해도 프로젝트와
설정은 그대로 남습니다. 더 자세한 안내: 위키의 [Getting started](https://github.com/icq4ever/ACRMapGenerator/wiki/App#getting-started-windows)(영어).

> **한눈에 보기**
>
> - **무료.** 앱은 [사용 조건](TERMS.md)(영어)을 지키는 조건으로 무료로 쓸 수 있습니다.
> - **표기는 그대로.** 공유하는 스테이지와 그 영상, 스트림, 사진에는 ACR Map Generator와 공개 데이터를 표기합니다. 
>   스테이지마다 CREDITS.md에 둘 다 들어 있습니다.
> - **게임 파일(pak)은 공유 금지.** 게임의 애셋이 들어 있고 다른 모드와 충돌합니다. 대신 스테이지 설계를 공유해
>   주세요.
> - **판매는 먼저 허락을.** 이슈로 문의해 주세요. ACRMG Hub의 후원 옵션은 판매가 아니며 허락이 필요
>   없습니다.
> - **비공식 팬 도구.** 게임 제작사와 관계가 없고 승인받지 않았습니다. 스테이지는 오프라인 싱글 플레이용입니다.
>
> 전체 내용: 아래 [표기와 라이선스](#표기와-라이선스)와 [주의사항](#주의사항), [사용 조건](TERMS.md),
> [docs/licensing.md](docs/licensing.md)(영어)를 읽어주세요.

## 어떻게 동작하나

프로젝트 하나는 게임 메뉴의 location 이고, 그 아래 스테이지들은 지도 위의 Route가 됩니다. 앱은 여덟 단계를 거쳐 게임에 설치하도록 설계되어 있습니다:

| 단계 | 하는 일 |
|---|---|
| **1. Route** | 지도에서 도로를 따라 스테이지를 그리거나, KML, GPX 불러와 시작할 수 있습니다. 출발, 구간, 도착, 정지 지점을 놓은 뒤, **Fetch**로 주변 데이터를 받아 선을 다듬습니다 |
| **2. Terrain** | 노면 종류와 모양, 지면, 도로 옆 배수로·벽·암벽, 나무와 건물 |
| **3. Props** | 가드레일과 펜스, 그리고 랠리 대회에 관련한 아이템들 : 표지판, 테이프, 바리케이드, 마샬과 관중을 안전 규칙에 따라 배치할 수 있습니다 |
| **4. Pacenotes** | 도로에서 계산한 페이스노트 제안 : 직접 수정하고, 2D나 3D로 직접 달려보면서 확인합니다. |
| **5. Cameras** | 리플레이 카메라를 도로 옆, 차가 보이는 곳에 놓습니다: 하나를 옮기거나, 반대편이나 더 높이 두거나, 끄고, 그 카메라로 스테이지를 봅니다 |
| **6. Build** | 스테이지별 **Stage IR**(데이터로 된 스테이지)을 만듭니다 |
| **7. Menu** | 장소 로고, 타일과 스테이지 그림, 차량의 랠리 번호판, 그리고 게임 메뉴에 나올 내용: 스테이지마다 길이, 출발 위치, 구간, 노면 |
| **8. Install** | 직접 설치된 Assetto Corsa Rally를 이용해 Stage IR에서 스테이지 모드를 빌드해, 다른 스테이지 모드 옆에 설치합니다. **테스트 플레이**는 설치된 스테이지의 서비스 파크에서 게임을 바로 엽니다 |

앱이 만드는 산출물에 관한 문서는 [What ACRMG makes](docs/glossary.ko.md#acrmg가-만드는-것)를 살펴보세요. <br/>
각 단계별 자세한 설명은 [위키의 앱 설명](https://github.com/icq4ever/ACRMapGenerator/wiki/App)(영어)를 살펴보세요.<br/>
예제를 보려면 앱의 `examples` 폴더에 있는 `la_fauge.zip`(프랑스의 스테이지 네 개)을 프로젝트 폴더에 풀고, 그 안의
`la_fauge.acrmg`를 여세요.

## 지원 국가

![앱이 자세한 자료를 쓰는 곳의 지도. LiDAR 지형, 나무, 건물: 프랑스, 카탈루냐, 에스토니아, 폴란드, 스위스. 그 나라의 지형: 웨일스, 일본, 스페인의 나머지 지역(직접 받은 파일로, 나무와 건물까지). 그 나라의 항공사진: 체코, 오스트리아, 미국, 퀘벡. 그 밖의 모든 곳도 전 세계 자료로 됨](docs/media/coverage.svg)

지형은 **프랑스**(코르시카와 라레위니옹 포함), **웨일스**, **에스토니아**, **스위스**, **카탈루냐**에서는 그 나라의 공개 LiDAR를, **일본**에서는 대부분 1 m, 나머지는 5 m나 10 m 지형을, **스페인**의 나머지 지역은 직접 받은 파일의 50 cm 지형을 쓰고, 그 밖에서는
30 m 해상도의 전 세계 모델을 써서 더 거칩니다. 지도와 지면 색은 프랑스, 스위스, 오스트리아, 스페인, 체코, 에스토니아,
미국, 일본, 퀘벡에서는 그 나라의 항공사진을, 그 밖에서는 위성사진을 사용합니다. 전체 목록:
[docs/data-sources.md](docs/data-sources.md#what-the-tool-uses)(영어).

## 진행 상황

아직 개발 단계지만, 지도 위의 Route를 그리는 것부터 게임에서 달리는 스테이지까지 테스트되었고, 게임 메뉴에 장소의 로고,
타일, 스테이지 그림과 랠리 번호판도 직접 넣을 수 있습니다. 스테이지의 모습은 버전마다 나아지고 있습니다. <br/>
변경내역은 [CHANGELOG](CHANGELOG.md)를, 다음 계획은 [roadmap](docs/roadmap.md)을 참고해주세요.

## 표기와 라이선스

- **앱은 [사용 조건](TERMS.md)(영어) 아래 무료입니다.** 설치할 때 이 조건에 동의합니다.
- **스테이지마다 CREDITS.md**에 필요한 표기가 모두 들어 있습니다: 제작자, 도구("Made with ACR Map Generator"와
  이 저장소 링크, 게임의 로케이션 정보창에도 표시), 설계의 라이선스, 공개 데이터 출처(예: **© IGN – LiDAR HD
  (Etalab 2.0)**, **© OpenStreetMap contributors (ODbL)**). Build와 Install 단계에서 스테이지 파일 옆에 만들어
  둡니다.
- **스테이지를 공유할 때는** CREDITS.md를 함께 넣고, 배포하는 곳(다운로드 페이지, 릴리스 노트, 설명)에 ACR Map
  Generator와 이 저장소 링크, 공개 데이터를 표기합니다. 데이터 출처 표기는 각 라이선스가 요구하는 의무이며, 선택이
  아닙니다. 도구 표기를 지우면 사용 조건 위반이며, 공식 배포판을 쓸 권리가 끝납니다. 무료 배포는 이것만 지키면
  됩니다. 판매는 먼저 이슈로 문의해 허락을 받아야 합니다. ACRMG Hub의 후원 옵션은 판매가 아니며 허락이
  필요 없습니다.
- **스테이지로 만든 게임 파일**(`.pak`, `.ucas`, `.utoc`)**은 공유하지 마세요.** Assetto Corsa Rally의 애셋이 들어
  있고 다른 모드와 충돌합니다. 설계나 Stage IR을 공유하면 각자의 PC에서 자기 게임으로 스테이지를 만듭니다.
- **스테이지의 영상, 스트림, 사진에는** 설명란에 같은 표기를 적습니다.
- **스테이지 설계를 공유하면**(장소 이름, 내보내기, 프로젝트를 zip으로) 다른 사람이 그것으로 빌드할 수 있습니다. 원래 만든
  사람의 정보와 설계의 라이선스는 그대로 유지됩니다.
- 코드와 설계의 라이선스: 아래 [라이선스](#라이선스). 전체 내용: [docs/licensing.md](docs/licensing.md)(영어).

## 공개 데이터에 대한 감사의 말씀

이 도구는 공공기관과 커뮤니티가 데이터를 모두에게 공개해 준 덕분에 존재합니다. Copernicus를 운영하는 유럽연합과
ESA, LiDAR와 항공사진을 공개하는 각국과 지역의 측량 기관(프랑스 IGN, 웨일스 정부, 에스토니아 Maa- ja Ruumiamet,
카탈루냐 ICGC, 스위스 swisstopo, 오스트리아 basemap.at, 스페인 IGN / CNIG와 FEGA, 체코 ČÚZK, 미국 USGS, 일본 국토지리원,
퀘벡 주정부), 그리고 OpenStreetMap 기여자들께 감사드립니다. 그 노력을 존중해 주세요. 각 출처는 라이선스가 요구하는
대로 표기하고, 무료 서비스에 부담을 주지 않도록 해 주세요([주의사항](#주의사항) 참고).

## 주의사항

- **비공식 도구입니다.** 팬이 만든 도구이며, Kunos Simulazioni, Supernova Games, 505 Games, FIA/WRC,
  어떤 랠리 주최 측과도 관계가 없고 승인받지 않았습니다. Assetto Corsa Rally와 대회 이름은 각 소유자의 상표입니다.
- **실제 도로에서 쓰지 마세요.** 스테이지는 공개 데이터를 바탕으로 실제 도로를 재현한 것이라, 실제와 다를 수 있습니다.
  길 안내용으로 쓰지 마세요. 이 도로들은 대회 기간이 아니면 일반 차량이 다니는 공공 도로이니 현지 법규를 지켜 주세요.
- **게임 모드는 본인 책임입니다.** 스테이지를 빌드하고 설치할 때는 본인이 가진 게임을 사용합니다. 게임 업데이트 후
  모드가 동작하지 않을 수 있고, 모드를 공유해도 되는지는 게임 약관을 따릅니다. 설치 전에 백업하세요.
- **오프라인·싱글플레이 전용입니다.** 모드 스테이지를 설치한 상태에서는 온라인, 순위표, 경쟁 모드에 들어가지 마세요.
- **데이터 서비스를 배려해 주세요.** 앱이 쓰는 지도와 데이터는 모두 공공기관과 커뮤니티가 무료로 제공하는
  서비스입니다([전체 목록](docs/data-sources.md#what-the-tool-uses)). 앱은 받은 데이터를 저장해 두고 필요한 곳만 다시
  받으며, 각 서비스가 정한 요청 간격을 지키고, 서버가 바쁘면 기다렸다가 다시 요청합니다. 그래도 강제로 다시 받거나
  대량으로 일괄 실행하는 일은 피해 주세요.
- **보증하지 않습니다.** 이 소프트웨어는 "있는 그대로" 제공됩니다(라이선스 참고).

## 후원

이 도구는 오픈소스이고 무료이지만, 개발자의 시간과 열정, 노력이 들어간 결과물입니다. 후원은 개발 시간, 게임에서의
테스트, 필요한 도구를 유지하는 데 쓰입니다.

- [GitHub Sponsors](https://github.com/sponsors/icq4ever)
- [Ko-fi](https://ko-fi.com/studio42)
- 카카오페이: <br/>
<img src="assets/kakaoDonation.jpg" alt="카카오페이" width="160">

후원 말고도 이렇게 도울 수 있습니다.

- 저장소에 별(Star)을 눌러 주시고, 만든 스테이지를 크레딧과 함께 공유해 주세요.
- 스테이지를 만드신다면 [ACRMG Hub](https://hub.acrmg.com)에 후원자용으로 공유해 주셔도 도움이 됩니다. Ko-fi로 ACRMG를
  후원한 사람만 설치할 수 있습니다. 기본은 무료이고, 선택은 제작자의 몫입니다. 처음에는 후원자용으로 열었다가
  나중에 모두에게 무료로 바꿔도 됩니다. 후원금은 스테이지 제작자가 아니라 ACRMG의 개발과 서버에 쓰입니다([이용약관](TERMS.md#stages-for-supporters-on-acrmg-hub)).
- 문제가 생기면 로그와 함께 [이슈](https://github.com/icq4ever/ACRMapGenerator/issues)로 알려 주세요.
- 우리나라나 다른 나라의 공개 LiDAR·항공사진을 알고 있다면 [#38](https://github.com/icq4ever/ACRMapGenerator/issues/38)에 알려 주세요.

---

## 개발자용

```
공개 데이터 (LiDAR, OSM) ──► 생성기 ──► Stage IR ──► 빌더 ──► ACR 스테이지 모드 ──► 다른 스테이지 모드와 함께 설치
                             (src/)                  (builder/)
```

이 저장소 하나로 실제 도로로 게임에서 달릴 수 있는 스테이지를 만들 수 있습니다. **생성기**(`src/`, Python)는 공개 데이터로 도로의 형상,
차가 달리는 물리 지면, 게이트, 계측 지점(split), 원경 지형을 만들어 **Stage IR**로 내보냅니다. **빌더**(`builder/`)는 이 Stage IR을
메뉴 항목이 있는 ACR 스테이지 모드로 빌드하고, 다른 스테이지 모드와 함께 설치합니다. 생성기는 공개 데이터만으로
스테이지를 만들고, 게임 파일은 사용하지 않습니다. 빌더는 본인 PC에서 본인이 가진 게임으로 실행됩니다. 이 저장소에는
게임 파일이 들어 있지 않습니다.

이 프로젝트는 **AI 코딩 도구를 활용해 개발**하며, 모든 변경은 관리자가 직접 검토합니다.

### 소스에서 실행하기

[uv](https://docs.astral.sh/uv/)가 필요합니다(처음 실행할 때 Python 3.12와 필요한 패키지를 설치합니다). 앱은 Windows와
Linux에서 돌아갑니다. Linux에서는 `--extra gui`가 Qt WebEngine과, Drive의 코드라이버 음성용 Piper를 설치합니다.

```
uv run --extra gui acr-map-generator-gui [프로젝트]       # 앱
uv run acr-map-generator import-route --all rally.kml   # 또는 명령줄: KML/KMZ/GPX/GeoJSON 경로로 스테이지 파일 만들기
uv run acr-map-generator new rally --name Rally --country FR   # 또는 새 프로젝트를 만들고
uv run acr-map-generator import-route rally_ss1 road.gpx       # 그 안에 경로 파일로 스테이지 만들기
uv run acr-map-generator list                            # 전체 스테이지, id는 <프로젝트>_<스테이지> (예: rally_ss1)
uv run acr-map-generator validate rally_ss1              # 스테이지 파일 검사 (docs/stage-format.md)
uv run acr-map-generator build rally_ss1                 # 데이터를 받고 모든 단계 실행
uv run acr-map-generator status rally_ss1                # 무엇이 만들어졌고 무엇이 오래됐는지
uv run acr-map-generator install rally_ss1               # 스테이지 하나를 게임에 설치
uv run acr-map-generator install --all rally             # rally 프로젝트의 빌드된 스테이지 모두 설치
uv run acr-map-generator uninstall rally_ss1             # 스테이지 하나를 게임에서 제거
uv run acr-map-generator uninstall --all rally           # rally 프로젝트의 스테이지 모두 제거
```

`install`은 8 · Install과 같은 일을 합니다. 앱의 Settings에서 고른 폴더를 쓰고, 그 단계에 나오는 준비물이 필요합니다. 게임이
다른 PC에 있으면 `install`과 `uninstall`은 그 PC에서 실행됩니다([docs/remote-mode.md](docs/remote-mode.md)). `list`, `status`,
`install`, `uninstall`에 `--json`을 붙이면 스크립트에서 쓰기 좋습니다. Windows 설치판에도 앱 폴더의 `acr-map-generator.exe`로 같은
명령이 들어 있습니다.

`build`는 바뀐 부분만 다시 실행합니다. Route를 수정하면 중심선부터 그 뒤 단계가 다시 만들어지고, 데이터를 받은 자리에서
10 m 안이면 다시 받지 않습니다. 프로젝트는 프로젝트 폴더(기본: 내 사용자 폴더의 `ACR Map Generator\Projects`)에
있습니다. 프로젝트 폴더에 무엇이 있는지: [docs/projects.md](docs/projects.md).

Drive의 코드라이버는 Windows 음성(Linux에서는 [Piper](https://github.com/OHF-Voice/piper1-gpl) 목소리)이나, 설치된
게임에서 뽑아낸 게임 코드라이버의 음성으로 페이스노트를 읽습니다(소스에서 실행할 때는 .NET SDK 필요, 추출된 파일은 본인 PC에만
남습니다).

```
uv run acr-map-generator codriver-voice            # 영어 코드라이버; --list로 뱅크의 모든 목소리 보기
uv run --extra gui acr-map-generator tts-voice     # Linux: 영국 영어 Piper 목소리; --list로 영어 목소리 보기
```

메시를 자세히 살펴볼 수 있도록 스테이지 패키지를 만들 수도 있습니다. 스테이지 파일에 `[export.package]`와 `id`를
넣으면 빌드할 때 만들어집니다. 이 패키지는 [Blender](https://www.blender.org/)에서 열 수 있고, 차 시점으로 스테이지를
따라가는 카메라가 들어 있습니다(Space로 재생).

```
blender --python scripts/blender_view_package.py -- <project>/<stage>/build/package/<package id>
```

### ACR로 빌드하기

`builder/`는 본인 PC에서 본인이 가진 게임을 사용해 Stage IR을 ACR 스테이지 모드로 빌드합니다. cherrymcgerry의
[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages)(MIT OR Apache-2.0) 저장소를 포크한
[icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages)에서 가져온 것입니다. 원본 저장소와 달리 DR2
데이터 없이 Stage IR에서 빌드하기, IR로 메뉴 등록하기, 페이스노트 넣기, 다른 스테이지 모드와 함께 설치하기 기능이
더해져 있습니다.
원 저장소의 라이선스 파일과 고지문은 `builder/` 안에 있습니다.


앱의 8단계가 아래 명령을 대신 실행합니다. 직접 하려면 Windows, 게임, [.NET 10 SDK](https://dotnet.microsoft.com/),
[PowerShell 7](https://github.com/PowerShell/PowerShell), [Rust](https://rustup.rs/)(retoc과 매핑 도구용), git이
필요합니다. 빌더는 게임 파일을 하드 링크로 재사용하므로 작업 폴더(`ACRXS_WORK`)가 **게임과 같은 드라이브**에 있어야
합니다. (처음 한 번 준비할 것: [builder/docs/ir-stages.md](builder/docs/ir-stages.md#one-time-setup).)

```powershell
$env:ACR_GAME_DIR = '<ACR 폴더>'
$env:ACRXS_WORK   = '<게임 드라이브의 폴더>'
$env:ACR_USMAP    = "$env:ACRXS_WORK\mappings\<build>.usmap"
cd builder
pwsh -File scripts\gen-ir-spec.ps1 -Ir <project>\<stage>\stage_ir\<id> -Id <AcrId> -ContentRoot AcrMg   # IR에서 spec 만들기
pwsh -File mods\additive\build.ps1 -Stages $env:ACRXS_WORK\acr\specs-ir -Prefix zz_acrmg -Verify      # 빌드
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg                                             # 설치 (게임 종료 상태)
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg -Check                                      # 설치가 최신인지 확인
```

이 도구로 만든 스테이지는 `/Game/AcrMg` 아래 `zz_acrmg_*` 파일로 만들어집니다. 메뉴의 스테이지 이름, 지역, 국기, 노면,
길이, 로고, 경로·고도 그림은 IR의 `stage.json`에서 가져옵니다. 설치할 때는 이미 설치된 다른 스테이지 모드(Sando,
Thiérache 등)의 메뉴 표 위에 ACRMG의 표를 쌓습니다. 다른 스테이지 모드를 설치, 업데이트, 삭제했거나 게임이 업데이트되면
설치를 다시 실행하세요. 대회나 연맹 마크가 들어간 로고는 git에 올라가지 않는 `local/` 폴더에 두고, 저장소에는 넣지
않습니다([docs/menu-images.md](docs/menu-images.md)).

#### 더 보기
- [builder/docs/ir-stages.md](builder/docs/ir-stages.md) (준비, spec 옵션, 빌드, 설치)
- [builder/docs/other-mods.md](builder/docs/other-mods.md) (다른 스테이지 모드와 함께 쓰기)
- [builder/docs/stage-ir.md](builder/docs/stage-ir.md#irs-from-other-producers-no-dr2-data) (IR 규약, "IRs from other producers")
- [docs/stage-ir.md](docs/stage-ir.md#building-with-acr-extrastages)

### 문서

기술 문서는 영어로 작성되어 있습니다.

- [docs/glossary.md](docs/glossary.md) ([한국어](docs/glossary.ko.md)): ACRMG가 만드는 것, 지도와 데이터 용어
- [docs/architecture.md](docs/architecture.md): 코드 구조, 파이프라인, 데이터 출처 추가 방법, 스테이지 파일, 개발 규칙
- [docs/projects.md](docs/projects.md): 프로젝트, 프로젝트 폴더와 그 안의 파일, 다른 PC로 옮기기
- [docs/stage-format.md](docs/stage-format.md): 스테이지 파일(`acrmg/stage`), ACR 테이블 구조를 따름
- [docs/route-import.md](docs/route-import.md): GPX / KML / KMZ / GeoJSON 파일로 경로, 타이밍, 노면 가져오기
- [docs/how-it-works.md](docs/how-it-works.md): 중심선, 도로 폭과 단면, 다리, 지형 메시, 원경
- [docs/stage-ir.md](docs/stage-ir.md): Stage IR 내보내기와 acr-extrastages로 빌드하는 방법
- [docs/stage_package.md](docs/stage_package.md): 스테이지 패키지 형식
- [docs/data-sources.md](docs/data-sources.md): 쓰는 공개 데이터, 공개 LiDAR 조사와 데이터 관련 결정
- [docs/roadmap.md](docs/roadmap.md): 진행 상황과 다음 계획
- [docs/menu-images.md](docs/menu-images.md): 메뉴 로고, 타일, 스테이지 그림 (규격, 위치, 권리)
- [docs/licensing.md](docs/licensing.md): 이 저장소, 원본 데이터, 만들어진 스테이지의 라이선스
- [builder/docs/ir-stages.md](builder/docs/ir-stages.md), [builder/docs/other-mods.md](builder/docs/other-mods.md):
  빌더로 IR 스테이지 빌드하고 설치하기
- [CONTRIBUTING.md](CONTRIBUTING.md): 스테이지, 데이터 출처, 코드 기여 방법
- [CHANGELOG.md](CHANGELOG.md), [SECURITY.md](SECURITY.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## 라이선스

- 코드와 문서: MIT 또는 Apache-2.0 중 선택 ([LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE))
- `builder/`: ACR Extra Stages (cherrymcgerry), MIT 또는 Apache-2.0, `builder/` 안의 자체 라이선스 파일을 따름
- 스테이지 정의(프로젝트 파일, 스테이지 파일과 경로, `examples/`): [CC BY-SA 4.0](locations/LICENSE)
- "ACR Map Generator"라는 이름과 로고: 코드 라이선스에 포함되지 않습니다. 수정한 버전을 배포할 때는 다른 이름을 써야 하며, ACR Map Generator를 바탕으로 했다고 밝히는 것은 괜찮습니다.
- 공식 배포판(설치 파일): 무료로 자유롭게 사용, [사용 조건](TERMS.md) 적용. 무엇을 언제 표기하는지는 위의 [표기와 라이선스](#표기와-라이선스).
- 이 도구로 만든 스테이지에는 원본 데이터의 라이선스도 함께 적용됩니다. [docs/licensing.md](docs/licensing.md)를 참고하세요. 이 라이선스와 게임 약관을 지키는 것은 스테이지를 배포하는 사람의 책임입니다 ([사용 조건](TERMS.md#your-responsibility)).