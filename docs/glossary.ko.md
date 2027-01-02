# 용어집

이 저장소에서 쓰는 지도·데이터 용어와, 각 용어가 ACRMG의 어디에 쓰이는지 정리했습니다.
([English](glossary.md))

## ACRMG가 만드는 것

설계하는 스테이지에서 달리는 스테이지까지, 네 가지가 만들어집니다. 앱의 각 단계는 앞 단계가 만든 것을 씁니다.

| | 무엇인가 | 만드는 곳 | 있는 곳 | 크기 |
|---|---|---|---|---|
| **1. 스테이지 설계** (프로젝트) | 직접 만드는 것: 경로, 타이밍, 노면, 갈림길, 길가의 모습, 소품, pacenote, 메뉴 이미지. 프로젝트 파일(`.acrmg`), 스테이지마다 경로 파일(`.route.geojson`)과 스테이지 파일(`.toml`), 손으로 고친 pacenote | 직접, 1~5단계와 7단계에서 (Save로 저장) | 프로젝트 폴더 | 작음 |
| **2. 다운로드 데이터** (캐시) | 경로 주변에서 받은 공개 데이터(LiDAR 지형과 포인트 클라우드, 수목 높이, 항공사진, OSM 도로)와 그것으로 계산한 것 | Fetch(1단계)와 Build | 프로젝트의 `_cache/`, 스테이지마다 `build/` | 스테이지당 수백 MB |
| **3. Stage IR** (빌드 결과) | 데이터로 된 스테이지: 지면, 도로, 풍경, 타이밍 게이트, 콜, 메뉴. 데이터 출처 표기와 도구 크레딧이 들어 있고, 게임 파일은 들어 있지 않음 | Build(6단계) | 스테이지마다 `stage_ir/` | 스테이지당 약 100~300 MB |
| **4. 스테이지 모드** (설치 파일) | 게임이 읽는 파일(`zz_acrmg_*`). 빌더가 Stage IR과 내 게임 파일로 만들므로 게임 에셋도 들어 있음 | Install(8단계) | 빌더 작업 폴더, 게임의 `Paks\~mods`에 설치 | |

- **다른 사람이 고치거나 빌드할 수 있게 공유하려면** 스테이지 설계(1)를 공유합니다. 장소 이름을 누르면 나오는 내보내기의 '프로젝트를 zip으로'가 다운로드
  데이터와 빌드 결과를 뺀 zip 하나로 만들어 주고, 받은 사람은 다시 Fetch와 Build를 합니다.
- **다운로드 데이터**(2)는 공유하지 않습니다. 누구나 다시 받을 수 있고, 지워도 다시 받으면 됩니다(스페인은
  직접 다시 받아야 합니다).
- **Stage IR**(3)은 빌드가 끝난 스테이지로, 빌더에 바로 넣을 수 있습니다. 게임이 있는 어느 PC에서든 같은 스테이지가
  만들어집니다.
- **스테이지 모드**(4)는 플레이어가 실제로 달리는 것입니다. 게임 에셋이 들어 있고 다른 모드와 충돌하므로 공유하지
  않습니다([사용 조건](../TERMS.md)(영어)). 1이나 3을 공유하면 각자의 PC에서 만듭니다.

공유할 때 각각에 무엇이 적용되는지: [licensing.md](licensing.md). 폴더 자세히: [projects.md](projects.md#layout).

## 지도데이터의 변환

```
 GPS 좌표로 들어오는 것                  스테이지 작업 CRS (미터)                    나가는 것
 경로 파일 (KML, KMZ, GPX) ─ 변환 ─┐
 OSM 도로                  ─ 변환 ─┤
                                   ├─► 한 CRS에서: 중앙선, 도로 폭,   ─► Stage IR: 원점 기준
 국가 데이터: DTM, 포인트   ─ 그대로 ┘    노면, 숲, 지형 메시                로컬 미터 (ACR)
 클라우드, 수목고, 항공사진                                              ─► 앱 지도: 다시
 (그 나라 CRS, 미터)                                                         GPS 좌표로
```

- 경로 파일과 OSM은 GPS 좌표(도 단위)로 들어옵니다. 점 하나하나를 작업 CRS로 변환합니다.
- 국가 데이터는 그 나라의 공식 CRS로, 이미 미터 단위로 들어옵니다. 작업 CRS가 바로 그 CRS라서 그대로 씁니다.
- Stage IR은 원점 기준 로컬 미터라서, 어느 나라에서 만든 스테이지든 ACR에는 똑같습니다.

## 좌표

같은 지점도 어떤 좌표계로 적느냐에 따라 숫자가 다릅니다. ACRMG에서 만나는 좌표는 두 가지입니다.

| 좌표 | 단위 | 타입 | ACRMG에서 쓰는 곳 |
|---|---|---|---|
| 경위도 | 도(°) | WGS84 (`EPSG:4326`) | 경로 파일(스테이지의 선), OSM 도로, 앱 지도 |
| 투영 좌표 | 미터 | 나라별 CRS, UTM | 국가 데이터, 스테이지 빌드의 모든 계산 |

### 기본 용어

**CRS (coordinate reference system, 좌표계)**
: 숫자 (x, y)가 지구의 어느 지점인지 정하는 약속. 숫자는 CRS와 함께 있어야 의미가 있어서, ACRMG는 레이어마다 CRS를 기록한다(`manifest.json`, GeoTIFF 헤더).

**EPSG 코드**
: CRS의 등록 번호. 스테이지 파일은 `[terrain] crs = "EPSG:2154"`처럼 적는다.

**WGS84**
: GPS가 쓰는 전 세계 경위도 CRS(`EPSG:4326`). 경도 1°의 길이가 위도마다 다르므로(적도 111 km, 핀란드 중부 52 km) 거리 계산에는 쓸 수 없다.

**투영 CRS (projected CRS)**
: 한 지역을 평면에 펼쳐 x, y를 미터로 적는 CRS. 그 지역 안에서만 왜곡이 작아서 나라마다, 띠마다 별도로 존재한다.

**UTM (Universal Transverse Mercator)**
: 지구를 경도 6°씩 60개 띠로 나누고 띠마다 투영 CRS를 둔 전 세계 체계(북반구 `EPSG:326xx`, 남반구 `327xx`).

**측지 기준 (datum), ETRS89**
: CRS가 기대는 지구 모델. WGS84는 전 세계 기준이고, ETRS89는 1989년의 유라시아판에 고정된 유럽 기준이라 판이 움직여도(연 약 2.5 cm) 유럽 안의 좌표가 바뀌지 않는다. 둘의 차이는 현재기준 1 m 미만이다. 유럽 나라별 CRS는 대부분 ETRS89를 기본으로 한다(예: Lambert-93 = ETRS89 + Lambert 투영).

**재투영 (reprojection)**
: 격자(래스터)를 다른 CRS로 옮기는 일. 새 격자에 값을 보간하므로 세부가 조금 손실된다(점 변환은 정확하다). ACRMG는 국가 데이터를 그 나라 CRS 그대로 쓰므로 재투영하지 않는다.

### 작업 CRS

스테이지 하나는 투영 CRS 하나 안에서 빌드한다(`[terrain] crs`). 스테이지 파일에 명시되지 않으면 아래의 순서로 정한다.

1. location 나라(`[location] country`)의 공식 CRS. 단, 스테이지 시작점이 그 CRS의 사용 범위 안에 있을 때만 (해외 영토 등은 제외).
2. 지형 provider의 CRS.
3. 시작점의 UTM 띠.

국가 데이터는 그 나라 공식 CRS로 오기 때문에, 1번이면 변환 없이 그대로 읽는다.

### 나라별 공식 CRS

원본은 [`core/crs.py`](../src/acr_map_generator/core/crs.py)의 `NATIONAL_CRS`이고, 이 표는 그것을 따른다.
EPSG가 여러 개인 나라는 ETRS89 / UTM을 공식으로 쓰는 나라로, 시작점이 속한 띠를 따른다.

| 나라 | CRS | EPSG | 기관 |
|---|---|---|---|
| 오스트리아 (AT) | MGI / Austria Lambert | 31287 | BEV |
| 벨기에 (BE) | ETRS89 / Belgian Lambert 2008 | 3812 | NGI |
| 크로아티아 (HR) | HTRS96 / Croatia TM | 3765 | DGU |
| 체코 (CZ) | S-JTSK / Krovak East North | 5514 | ČÚZK |
| 에스토니아 (EE) | Estonian Coordinate System of 1997 | 3301 | Maa- ja Ruumiamet |
| 핀란드 (FI) | EUREF-FIN / TM35FIN | 3067 | NLS |
| 프랑스 (FR) | RGF93 / Lambert-93 (본토, 코르시카) | 2154 | IGN |
| 독일 (DE) | ETRS89 / UTM 32N, 33N | 25832, 25833 | AdV, 주 측량청 |
| 그리스 (GR) | GGRS87 / Greek Grid | 2100 | Ktimatologio |
| 아일랜드 (IE) | IRENET95 / Irish Transverse Mercator | 2157 | Tailte Éireann |
| 이탈리아 (IT) | ETRS89 / UTM 32N, 33N | 25832, 25833 | IGM |
| 라레위니옹 (RE) | RGR92 / UTM 40S | 2975 | IGN |
| 라트비아 (LV) | LKS-92 / Latvia TM | 3059 | LĢIA |
| 리투아니아 (LT) | LKS94 / Lithuania TM | 3346 | NŽT |
| 뉴질랜드 (NZ) | NZGD2000 / NZTM2000 | 2193 | LINZ |
| 노르웨이 (NO) | EUREF89 / UTM 32N, 33N, 35N | 25832, 25833, 25835 | Kartverket |
| 폴란드 (PL) | ETRF2000-PL / CS92 | 2180 | GUGiK |
| 포르투갈 (PT) | ETRS89 / Portugal TM06 (본토) | 3763 | DGT |
| 슬로베니아 (SI) | Slovenia 1996 / Slovene National Grid | 3794 | GURS |
| 스페인 (ES) | ETRS89 / UTM 29N, 30N, 31N (본토) | 25829, 25830, 25831 | IGN-CNIG |
| 스웨덴 (SE) | SWEREF99 TM | 3006 | Lantmäteriet |
| 스위스 (CH) | CH1903+ / LV95 | 2056 | swisstopo |
| 영국 (GB) | OSGB36 / British National Grid | 27700 | Ordnance Survey |

## 지형과 LiDAR

**LiDAR**
: 주로 비행기에서 하는 레이저 스캔. 수백만 개의 레이저 펄스가 부딪힌 대상(땅, 나무, 지붕)의 3차원 위치를 준다. 요즘 국가 고도 데이터는 대부분 이것으로 만든다.

**포인트 클라우드 (point cloud)**
: LiDAR의 원본 결과. 3차원 점들의 모음이고, 보통 분류(땅, 식생, 건물)와 반사 세기(intensity)가 함께 들어있다. ACRMG는 도로를 따라 땅 점의 반사 세기를 읽어 포장 노면을 찾는다(`pointcloud` 레이어, IGN은 COPC 파일로 제공).

**DTM (digital terrain model, 수치 지형 모델)**
: 나무와 건물을 걷어낸 맨땅의 높이를 담은 격자. 스테이지의 기본이 된다: 지형 메시, 도로 중앙선, 폭, 기울기.
  ACRMG 레이어: `terrain`(1 m, 스테이지 전체), `terrain_fine`(0.5 m, 도로 주변), `terrain_vista`(25 m, 약
  5 km 원경). IGN은 MNT라고 부른다.

**DSM (digital surface model, 수치 표면 모델)**
: 나무 꼭대기와 지붕까지 포함한 겉면의 높이. 직접 사용하지는 않는다.

**DEM (digital elevation model, 수치 고도 모델)**
: 높이 격자를 통칭하는 말. 보통 DTM과 같은 뜻으로 쓰인다.

**수목고 (canopy height)**
: DSM에서 DTM을 뺀 값, 즉 식생이 땅에서 얼마나 높이 서 있는지를 말한다. ACRMG는 이것으로 숲속 도로와 트인 도로를 구분한다. 숲속에서는 DTM의 신뢰성이 낮기 때문이다(`canopy` 레이어, IGN은 MNH라고 부름).

**래스터, GeoTIFF**
: 래스터는 값(높이, 색)의 격자이다. GeoTIFF는 헤더에 CRS와 위치를 적어 둔 이미지 파일로, 높이는 숫자 타입으로 픽셀에 담긴다. ACRMG는 DTM, 수목고, 반사 세기 타일을 GeoTIFF로 캐시한다.

**항공사진 (정사영상, orthophoto)**
: 지도와 정확히 겹치도록 보정한 항공사진. ACRMG는 지면 색으로 구워 넣는다(`imagery` 레이어, 프랑스는 IGN BD ORTHO).

**해상도 (resolution)**
: 격자 한 칸의 크기. 예: 0.5 m. 도로를 만들려면 1 m 이하가 필요하고, 30 m짜리 전 세계 데이터는 원경에만 쓸만하다.

## ACRMG 용어

**데이터 종류 (data kind)**
: 데이터의 한 종류: terrain, roads, imagery, canopy, pointcloud, landcover, landuse, groundcover(`registry.KINDS`).

**Provider**
: 한 데이터 종류의 출처 하나. 보통 한 나라의 공공 데이터 서비스이다. 예: `ign_lidarhd`(지형, 프랑스),
  `overpass`(도로, 전 세계). 자기 나라, 범위, CRS, 라이선스를 선언하고(`SourceInfo`), 스테이지 빌드는 그 스테이지를 지원하는 첫 provider를 사용한다. [architecture.md](architecture.md#data-kinds-and-providers) 참고.

**Fallback**
: 그 나라에 어떤 데이터 종류의 provider가 없을 때 대신 쓰는 전 세계 데이터(계획, #38). 받을 때 스테이지의 작업 CRS로 변환한다.

**레이어 (layer)**
: `data/<stage>/` 안에 있는, 스테이지의 데이터 하나(받은 것이든 계산한 것이든). `manifest.json`에 provider, 라이선스, CRS와 함께 기록된다.

**Stage IR**
: ACRMG가 ACR 빌더에 넘기는 중간 표현(`out/<location>/stage_ir/<id>/`). 메시, 중앙선, 타이밍, pacenote가 원점 기준 로컬 미터로 담겨있다. [stage-ir.md](stage-ir.md) 참고.
