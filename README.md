# kurinikku（クリニック）

> DigiMan「찍으면 안심」의 클리닉 모듈입니다.
> 일본인 여행자가 보낸 **클리닉 광고 사진**을 읽고, **공식 명단**에서 그 클리닉을 찾아, 확인할 수 있는 사실만 담은 **안심 정보 카드**를 돌려줍니다.

광고 속 이름은 `JK整形外科`, `ホンデid医院`처럼 일본어·영어로 적혀 있지만, 공식 명단에는 `제이케이성형외과의원`처럼 한국어 이름만 있습니다. kurinikku는 그 사이를 이어 주고, 카드에는 판정 문구 없이 공식 자료로 확인한 사실만 담습니다.

## 어떻게 동작하나요

```mermaid
flowchart LR
    U([LINE 사용자]) -->|광고 사진| N[메인 Node.js]
    N -->|POST /v1/clinic/identify-image| K[kurinikku]
    K -->|사진| V[VLM<br/>이름·지역 읽기]
    K -->|광고 원문 + 지역| M[ML 서버<br/>chikumyeon-matching]
    M -->|card + 후보| K
    K -.->|ML 서버 장애 시| S[(SQLite 폴백<br/>심평원 2026-09)]
    K -->|이름·주소 번역| L[LLM]
    K -->|ClinicResult| N
    N -->|카드 · 버튼| U
```

ML 서버가 돌려주는 `card` 값에 따라 응답이 정해집니다.

| ML card | `status` | 사용자에게 보이는 것 |
|---|---|---|
| 확인 | `confirmed` | 안심 정보 카드 |
| 브랜드 확인 | `candidates` | 「どちらの店舗ですか？」와 지점 버튼(최대 12개) |
| 후보 | `candidates` | 「どちらのクリニックですか？」와 버튼 3개 |
| 되묻기 + `maybe` (확률 0.3 이상) | `candidates` | 「もしかして、こちらのクリニックですか？」와 버튼 3개 |
| 되묻기 (`maybe` 없음) | `not_found` | 「確認できませんでした」와 다시 찍기·직접 입력 안내 |

후보 버튼 응답에는 「この中にない」(`none_label`) 버튼과, 눌렀을 때 보여 줄 다시 찍기·직접 입력 안내(`none_reply`)가 함께 옵니다.

## 안심 정보 카드

```
デイビュークリニック → 데이뷰의원／デイビュー医院
──────────────────────────────────────────
名称             広告：デイビュークリニック → 公式名簿：데이뷰의원／デイビュー医院
住所             서울특별시 강남구 도산대로 …／ソウル特別市 江南区 …
主な診療科目       皮膚科
外国人患者誘致機関の登録  登録リストに掲載されています（日本語での対応可否とは別です）
開設日            2019-03-02（開院8年目）
──────────────────────────────────────────
確認できないこと: 施術の品質・担当医の技量・日本語通訳の有無・最終的な総額・副作用が起きた場合の責任
```

- 한국어 원문은 간판 확인과 택시 이용을 위해 항상 남기고, 번역은 그 뒤에 붙입니다.
- '안전', '미등록' 같은 판정 문구는 쓰지 않습니다. 확인하지 못한 것은 확인하지 못했다고만 씁니다.

## 빠른 시작

```bash
uv sync
cp .env.example .env                    # 키 채우기
uv run python scripts/build_index.py    # data/ CSV → data/clinics.db (약 2초, 서울 19,932곳)
uv run --env-file .env uvicorn kurinikku.api:app --port 8000
uv run pytest
```

ML 서버까지 함께 띄우려면 Docker를 씁니다. ML 이미지는 비공개 Hugging Face 저장소를 받으므로 먼저 `hf auth login`이 필요합니다.

```bash
docker compose up --build               # clinic: 127.0.0.1:8000, ML: 127.0.0.1:8101
```

## HTTP API

| 엔드포인트 | 용도 |
|---|---|
| `POST /v1/clinic/identify-image` | 광고 사진(multipart `image`) → 판정. **권장** |
| `POST /v1/clinic/identify-reading` | 이미 읽은 글자(`AdReading` JSON) → 판정. 직접 입력도 이것으로 |
| `POST /v1/clinic/select` | 후보·지점 버튼 → 카드. 직전 응답의 `reading`을 그대로 돌려줍니다 |
| `GET /healthz` | 헬스체크 |

- 판정 결과는 항상 **200** + `ClinicResult`입니다. 메인은 `status`만 보고 분기하면 됩니다.
- Node 타입: `npx openapi-typescript docs/openapi.json -o clinic.d.ts`

## LINE 클라이언트(line-agent) 연동

[line-agent](https://github.com/DigiMan-Hackathon-2026/line-agent)는 OCR 글자를 `identify-reading`으로 보내고, 같은 ML 서버(`127.0.0.1:8101`)를 폴백으로 직접 부릅니다. 확인 카드는 응답의 `card`를, 후보는 버튼과 `/v1/clinic/select`를 쓰는 것을 권장합니다.

## 설정

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | | VLM(사진 읽기) |
| `OPENROUTER_LLM_MODEL` | `OPENROUTER_MODEL` | 번역·한글화 LLM. 권장 `anthropic/claude-haiku-5.5` |
| `CLINIC_ML_URL` | | ML 서버 주소(compose는 `http://ml:8101`). 없으면 SQLite 폴백만 씁니다. 한글 이름 변환 LLM은 폴백으로 갈 때만 부릅니다 |
| `CLINIC_LLM_RERANK` | `false` | `true`면 '후보' 버튼 순서를 LLM이 다시 정합니다(Haiku 5.5 기준 약 3.5초 추가) |
| `CLINIC_LLM_TRANSLATE` | `true` | `false`면 카드의 이름·주소 번역을 끕니다(한국어 원문만, 약 4.5초 절약) |
| `CLINIC_VLM_TIMEOUT` | `3` | OpenRouter 사진 인식 제한(초). 현재 VLM은 사진 한 장에 보통 4~10초, 길면 30초 이상 걸립니다(compose는 30). Gemini 사진 인식은 18초입니다. |
| `CLINIC_LLM_TIMEOUT`, `CLINIC_ML_TIMEOUT` | `10`, `3` | 초 |
| `CLINIC_DB` | `data/clinics.db` | SQLite 명단 |
| `CLINIC_API_TOKEN` | (비움) | 공유 토큰. 비우면 인증 끔(프로토타입, D22) |

## 성능 (샘플 광고 16장, 사람이 붙인 정답)

| 구성 | 틀린 확인 | 1위 정답 | 확인 |
|---|---|---|---|
| SQLite 폴백 (2026-11-28 재측정, LLM Haiku 5.5) | 0 | 8/12 | 5/12 |
| ML v1.0.0 | 0 | 11/12 | 7/12 |
| ML v1.2.0 | 0 | 7/12 | 6/12 |
| ML v1.2.1 + `maybe` (2026-11-28) | 0 | 10/12 | 7/12 |

ML 줄은 각 버전 당시 평가입니다. v1.2.1은 PLADEN이 다시 확인(0.997)되어 확인이 7/12로 늘었습니다. '되묻기' 8장 중 5장에 `maybe`가 있어 「もしかして」 버튼으로 보여 주고(D29), 명단에 있는 3장은 모두 첫 버튼이 정답이었습니다. 명단에 없는 광고 2장에는 엉뚱한 후보 버튼이 나오지만 확인은 아니며 「この中にない」로 빠져나갈 수 있습니다. `maybe` 이전 규칙(D27)으로는 1위 정답이 7/12였습니다. 자세한 수치는 [docs/integration_plan.md 12장](docs/integration_plan.md)을 보세요.

- 같은 사진도 VLM이 매번 조금씩 다르게 읽어 1위 정답은 실행마다 흔들립니다(SQLite 폴백: 12 → 9 → 8/12). 틀린 확인 0과 확인 5/12는 매번 같았습니다.
- 처리 시간(사진 한 장, VLM + 한글화 + 번역): 중앙값 약 8초, 최소 4초, 최대 37초.
- LLM 단계별 중앙값(Haiku 5.5): 한글화 1.1초, 재정렬 3.5초, 번역 4.5초. 이전 hydrogen은 2.5·6.5·11.2초였고, 번역이 기본 타임아웃(10초)을 넘어 건너뛰어지곤 했습니다.

## 프로젝트 구조

```
src/kurinikku/
  api.py          HTTP 어댑터(FastAPI) + 본문 읽기 전 인증·크기 검사
  service.py      ClinicService: identify_from_image / identify_from_reading / select
  gate.py         ML card 값 → 응답 상태
  ml_http.py      ML 서버 클라이언트(카드 레코드, 장애 시 SQLite 폴백)
  fallback.py     공공데이터 SQLite 명단(FTS5 trigram 검색)
  reader.py       VLM으로 광고 읽기
  llm.py          번역·한글화·재정렬 LLM
  card.py         안심 정보 카드 조립
  templates_ja.py 카드 일본어 고정 문구
ml/Dockerfile     ML 서버 이미지(chikumyeon-matching v1.2.1 고정, amd64, 포트 8101)
compose.yml       clinic + ML 로컬 실행
```

## 문서

- [decision.md](decision.md): 결정 기록(최신순)
- [docs/integration_plan.md](docs/integration_plan.md): 설계, eval, 연동 계획
- [docs/openapi.json](docs/openapi.json): HTTP 스키마

## 데이터 출처

건강보험심사평가원 병원정보서비스·의료기관별상세정보서비스(2026.9.), 한국보건산업진흥원 외국인환자 유치기관 현황(2026-07-21). 원본 CSV는 저장소에 넣지 않습니다(`data/`는 `.gitignore`). 카드 문구는 일본어 원어민 검토 전 초안입니다.
