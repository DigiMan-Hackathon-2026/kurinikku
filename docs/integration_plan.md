# clinic 모듈 메인 연동 인터페이스와 구현 계획

작성일 2026-11-28. 결정된 사항은 다음과 같습니다.

| 항목 | 결정 |
|---|---|
| 연결 방식 | ~~라이브러리 import~~ → **HTTP 서비스(FastAPI)**. 메인이 Node.js로 확인됨(2026-11-28). 7장 참고 |
| 호출 방식 | 공개 메서드는 모두 `async` |
| ML 폴백 | 공공데이터 CSV를 SQLite(FTS5 trigram)로 미리 빌드해 `MlClient`를 구현 |
| LLM 후보 생성 | LLM은 재정렬만 맡고, 확인/후보/없음 판정은 지금처럼 점수 기반 `gate` |
| 번역 | 고정 문구는 `templates_ja` 유지, 기관명·주소 같은 가변값만 LLM으로 번역. 실패하면 원문 표시 |
| VLM 호출 위치 | 미정이어서 진입점을 두 개(이미지 / 피처) 둠 |

## 1. 전체 흐름과 책임 경계

```
LINE 클라이언트(메인)                       clinic                                 데이터
───────────────────                       ──────                                 ──────
사진 업로드
 └ 분류(클리닉/약품)  ← 메인 소관, clinic은 모름
     │
     ├─[A] identify_from_image(img) ──▶ VLM 읽기 ─┐
     │                                            ├─▶ 이름 한국어화 ─▶ MlClient.match_clinic ─▶ ML 또는 SQLite 폴백
     └─[B] identify_from_reading(r) ─────────────┘        (name_ko 없을 때만)        │
                                                                          LLM 재정렬(CandidateRanker)
                                                                                     │
                                                                               gate(점수 3분기)
     ◀──────────── ClinicResult(CANDIDATES: 버튼 / CONFIRMED: 카드 / NOT_FOUND / READ_FAILED / ERROR)
후보 버튼 표시 → 사용자 선택(postback)
     └ select(candidate_id, ad_name) ─▶ MlClient.get_clinic ─▶ Translator(가변값) ─▶ 카드 조립
     ◀──────────── ClinicResult(CONFIRMED, card)
안심 정보 카드(Flex) 렌더링 ← 메인 소관
```

clinic은 상태를 저장하지 않습니다. 후보를 고른 뒤 필요한 `ad_name`은 메인이 postback 데이터에 실어 다시 넘깁니다. LINE postback 데이터 한도는 300자이고, `candidate_id`(암호화요양기호, 약 80자)와 `ad_name`을 합쳐도 충분합니다.

## 2. 공개 인터페이스 (메인이 쓰는 것)

`kurinikku/__init__.py`가 내보내는 것은 이것뿐입니다.

```python
# kurinikku/contracts.py
Lang = Literal["ja"]  # 다국어는 templates_<lang>.py 추가로 확장. 지금은 ja만

class AdReading(BaseModel):          # reader.py에서 contracts.py로 옮겨 공개 계약이 됨
    clinic_name: str | None          # 광고에 적힌 그대로. None → READ_FAILED
    name_ko: str | None = None       # 한글 표기 추정(예: JK整形外科 → 제이케이성형외과). 없으면 clinic이 LLM으로 채움
    region_hint: str | None = None
    region_ko: str | None = None     # 지역의 한글 표기(江南 → 강남). 폴백 점수의 지역 비교에 씀
    station_hint: str | None = None
    treatment: str | None = None
    ad_text: str = ""

# ClinicStatus, Candidate, Fact, ClinicCard, ClinicResult: 지금 그대로 유지
```

```python
# kurinikku/service.py
class ClinicService:
    @classmethod
    def from_env(cls) -> "ClinicService": ...
    # VLM: CLINIC_VLM=gemini|openrouter, LLM: CLINIC_LLM_*, ML: CLINIC_ML_FACTORY="pkg.mod:make"
    # 없으면 SQLite 폴백(CLINIC_DB=data/clinics.db)

    # [A] 메인이 이미지를 넘김 → clinic이 VLM 호출
    async def identify_from_image(self, image: bytes, mime_type: str = "image/jpeg", lang: Lang = "ja") -> ClinicResult: ...

    # [B] 메인이 VLM을 직접 호출해 피처를 넘김
    async def identify_from_reading(self, reading: AdReading, lang: Lang = "ja") -> ClinicResult: ...

    # 후보 버튼(postback)에서 고른 곳 → 번역된 확인 카드
    async def select(self, candidate_id: str, ad_name: str | None = None, lang: Lang = "ja") -> ClinicResult: ...
```

두 진입점의 차이는 처음 `AdReading`을 누가 만드느냐뿐이고, 내부에서는 `identify_from_image`가 VLM을 호출한 뒤 `identify_from_reading`을 부릅니다. B안을 고르면 메인은 `kurinikku.reader.PROMPT`와 `AdReading` 스키마를 그대로 가져다 쓰면 됩니다. 프롬프트를 clinic이 소유하므로 A와 B의 읽기 품질이 같습니다.

### 메인 측 사용 예

```python
svc = ClinicService.from_env()          # 앱 시작 시 한 번

res = await svc.identify_from_image(img, "image/jpeg")
match res.status:
    case "confirmed":  reply_flex(res.card, ad_name=res.ad_name)
    case "candidates": reply_quick_reply(res.question, res.candidates, postback=lambda c: f"clinic:{c.id}|{res.ad_name}")
    case "not_found":  reply_flex(res.card)
    case "read_failed": reply_text("병원 이름이 보이도록 다시 찍어 주세요")  # 되묻기
    case "error":      reply_text("잠시 후 다시 시도해 주세요")

# postback
res = await svc.select(candidate_id, ad_name)
```

### 오류 계약

공개 메서드는 예외를 던지지 않습니다. 실패는 모두 `ClinicResult.status`로 돌려줍니다.

| 실패 지점 | 결과 |
|---|---|
| VLM 오류나 타임아웃 | `ERROR` |
| 이름을 못 읽음 | `READ_FAILED` |
| ML(폴백) 오류 | `ERROR` |
| LLM 재정렬 실패 | 무시하고 점수 순서 그대로 진행 |
| LLM 번역 실패 | 무시하고 한국어 원문으로 카드 생성 |
| `select`에서 ID 없음 | `NOT_FOUND` |

## 3. 내부 포트 (교체 가능한 부품)

```python
class ClinicAdReader(Protocol):       # 있음. Gemini / OpenAICompat
    def read(self, image: bytes, mime_type: str) -> AdReading: ...

class MlClient(Protocol):             # 있음(_ml_contract.py). ML 배포 시 이 구현만 교체
    def match_clinic(self, name: str, region: str | None, station: str | None) -> MatchResult: ...
    def get_clinic(self, clinic_id: str) -> ClinicRecord | None: ...

class CandidateRanker(Protocol):      # 새로 추가
    def rerank(self, reading: AdReading, candidates: list[MatchCandidate]) -> list[str]: ...  # id 순서

class Translator(Protocol):           # 새로 추가
    def translate(self, texts: dict[str, str], lang: Lang) -> dict[str, str]: ...  # 키별 일괄 번역

class NameKoreanizer(Protocol):       # 새로 추가. name_ko가 없을 때만 호출
    def to_korean(self, name: str, region: str | None) -> tuple[str | None, str | None]: ...  # (name_ko, region_ko)
```

포트는 동기로 두고, 서비스에서 `asyncio.to_thread`로 감쌉니다. 이미 있는 리더 두 개를 고치지 않아도 되고, 테스트용 fake도 단순해집니다. 비동기 클라이언트(`genai.Client.aio` 등)는 성능이 부족할 때 도입합니다.

LLM 세 포트(재정렬·번역·한글화)는 OpenAI 호환 Chat Completions 구현체 하나(`kurinikku/llm.py`)가 모두 구현합니다. `reader._post_json`을 재사용하므로 새 의존성은 없습니다.

### LLM 재정렬과 gate의 결합 규칙

LLM 재정렬은 판정을 바꾸지 못하고, 확인을 후보로 낮추는 것만 할 수 있습니다.

1. 검색 top-k(기본 5)를 LLM에 주고 id 순서만 받습니다. 입력에 없는 id는 버리고, 빠진 id는 점수 순서대로 뒤에 붙입니다.
2. `gate`는 지금처럼 최고 p로 상태를 정합니다.
3. `CONFIRMED`인데 LLM의 1위가 점수 1위와 다르면 `CANDIDATES`로 낮춥니다. 엉뚱한 곳을 '확인'으로 표시하는 일을 막기 위해서입니다.
4. `CANDIDATES`일 때 보여 줄 3곳과 그 순서는 LLM 순서를 따릅니다.

## 4. ML 폴백: SQLite

### 빌드 (`scripts/build_index.py`, 한 번 실행해 `data/clinics.db` 생성)

원본 CSV는 CP949 인코딩입니다. 빌드할 때 `encoding="cp949"`로 읽습니다.

| 테이블 | 원천 | 키·조인 |
|---|---|---|
| `clinics` | 1.병원정보서비스 (서울만) | `id`=암호화요양기호, `name`, `name_norm`, 시군구, 읍면동, 주소, 종별, 개설일자 |
| `departments` | 5.진료과목정보 | `id` → 과목, 전문의 수 |
| `clinics.surgery_rooms`, `inpatient_beds` | 3.시설정보 | `id` 조인 |
| `clinics.is_registered` | 외국인환자 유치기관 현황 | 기관 ID가 없어 `name_norm` + 지역 '서울'로 조인. 상태 '유지'만 True, 조인 실패면 NULL |
| `clinics_fts` | FTS5 `tokenize='trigram'` on `name_norm` | |

`name_norm`은 공백, 괄호 내용, 접미사(의원, 병원, 클리닉)를 제거하고 소문자로 바꾼 값입니다. 메타 테이블에 `ref_date=2026-09-01`을 기록합니다.

### 질의 (`kurinikku/fallback.py: SqliteMl(MlClient)`)

1. 검색어는 `name_ko`(없으면 `clinic_name`)를 정규화한 값입니다.
2. FTS5 `MATCH`로 후보 최대 20곳을 가져옵니다. trigram은 3자 미만 검색어를 지원하지 않으므로, 그때는 `LIKE '%q%'`로 대신합니다.
3. 후보마다 점수 p를 계산합니다(`score()`, 아래 5절).
4. `MatchResult(match_source="code", model_version="sqlite-fallback-2026.9", thresholds=Thresholds(confirm=0.9))`를 돌려줍니다. 폴백의 p는 보정되지 않은 값이므로, 기준값은 `scripts/eval.py` 결과를 보고 다시 정합니다.

`get_clinic(id)`는 `clinics`와 `departments`를 조인해 `ClinicRecord`를 만듭니다.

## 5. 구현 순서

각 단계는 테스트가 통과하는 상태로 끝냅니다. 2026-11-28 기준 4번 `score()`만 남았습니다. 나머지는 구현했고 68개 테스트가 통과합니다.

인덱스 만들기: `uv run python scripts/build_index.py` (약 2초, 서울 19,932곳, 32MB). macOS는 한글 파일 이름을 NFD로 저장하므로 CSV를 찾을 때 이름을 NFC로 바꿔 비교합니다.

1. **계약 정리**: `AdReading`을 `contracts.py`로 옮기고 `name_ko`를 추가합니다. `PROMPT`에서 `name_ko`도 추출하도록 하고, `Lang`을 정의합니다.
2. **서비스 async화와 진입점 분리**: `identify_from_image`, `identify_from_reading`, `select`를 만듭니다. 기존 `handle_clinic_photo`와 `select_clinic`은 삭제합니다(아직 호출하는 곳이 없음). `tests/test_service.py`를 `pytest`의 `asyncio.run` 래핑으로 바꿉니다(pytest-asyncio 추가 없이).
3. **SQLite 폴백**: `build_index.py`와 `fallback.py`를 만듭니다. 테스트는 CSV 3줄짜리 fixture로 메모리 DB를 빌드하고 `match_clinic`과 `get_clinic`을 확인합니다.
4. **점수 함수 `score()`**: 아래 '직접 작성 부분'을 참고하세요.
5. **LLM 포트**: `kurinikku/llm.py`에 재정렬·번역·한글화를 만들고, 3절의 결합 규칙을 `service`에 넣습니다. 테스트는 fake LLM으로 '확인을 후보로 낮춤'과 '실패하면 무시'를 확인합니다.
6. **카드 번역**: `card.confirmed_card`가 번역된 값 dict를 받도록 합니다. `Fact.value` 중 기관명 독음과 주소만 번역 대상입니다.
7. **`from_env` 팩토리**와 `scripts/eval.py`의 `--ml-factory`를 선택 사항으로 바꿔, 없으면 SQLite를 씁니다. 실제 샘플 16장으로 eval을 돌려 폴백 기준값을 정합니다.
8. *(필요할 때)* `kurinikku/api.py` FastAPI 어댑터를 `optional-dependencies`로 추가합니다. 메인이 Python이 아니거나 배포를 분리해야 할 때 만듭니다.

### 직접 작성 부분: 폴백 점수 `score()`

```python
# kurinikku/fallback.py
def score(query_norm: str, cand_norm: str, region_hint: str | None, cand_district: str, cand_dong: str) -> float:
    """0~1. gate가 이 값으로 확인/후보/없음을 가른다."""
    # TODO: 이름 유사도(difflib.SequenceMatcher)와 지역 일치를 어떻게 섞을지
```

이 함수는 사실상 '언제 확인으로 표시하는가'를 정하는 판정 정책이라 직접 정하시는 게 좋습니다. 고려할 점은 다음과 같습니다.

- 이름만 쓰면 '강남 ○○성형외과'와 '명동 ○○성형외과' 같은 지점을 구분하지 못합니다.
- 지역을 가산점으로 넣으면 광고에 지역이 없을 때 점수가 깎여 확인으로 가기 어려워집니다.
- 지역이 다르면 상한을 두는 방식(예: 확인 기준 미만으로 캡)이 가산점 방식보다 오판에 안전합니다.

## 6. 열린 질문

1. 후보 버튼 라벨(공식 한국어명·동)도 번역할지. 일본인 사용자가 한글 라벨로 고를 수 있는지가 관건입니다. 번역하면 확인 전에 LLM 호출이 한 번 늘어납니다.
2. 응답 시간 예산. VLM 3초에 재정렬과 번역 LLM이 각각 1~2초씩 더해집니다. 웹훅에서 LINE 로딩 애니메이션을 쓸지는 메인이 정합니다.
3. `ml` 저장소가 계약을 배포하면 `_ml_contract.py`를 지우고 import 경로만 바꿉니다. `SqliteMl`은 오프라인 개발과 eval용으로 남겨 둡니다.

## 7. FastAPI 전환 (2026-11-28)

메인(LINE 클라이언트)이 Node.js로 확인되어 import할 수 없습니다. 그래서 2장의 `ClinicService`를 그대로 두고, `kurinikku/api.py`가 같은 메서드를 1:1로 HTTP에 노출합니다. 도메인 로직은 바뀌지 않습니다.

### 엔드포인트

| 메서드·경로 | 요청 | 응답 | 대응 메서드 |
|---|---|---|---|
| `POST /v1/clinic/identify-image?lang=ja` | multipart, 필드 `image`(jpeg·png·webp, 10MB 이하) | `ClinicResult` | `identify_from_image` |
| `POST /v1/clinic/identify-reading?lang=ja` | JSON `AdReading` | `ClinicResult` | `identify_from_reading` |
| `POST /v1/clinic/select?lang=ja` | JSON `{candidate_id, ad_name}` | `ClinicResult` | `select` |
| `GET /healthz` | | `{"status": "ok"}` | |

### HTTP 오류 계약

| 상황 | 응답 |
|---|---|
| 도메인 결과 | 항상 **200** + `ClinicResult`. 확인·후보·없음·되묻기·엔진 오류 모두 `status`로 구분(2장 오류 계약 그대로) |
| 토큰 불일치 | 401 |
| 이미지 10MB 초과 | 413 |
| 이미지 형식 아님 | 415 |
| 요청 형식 오류 | 422 (FastAPI 기본) |

Node는 HTTP 상태가 200이 아니면 '잠시 후 다시' 안내로 처리하면 됩니다. 도메인 분기는 `status`만 보면 됩니다.

### 결정 사항

- **인증**: 서버 간 호출이므로 공유 토큰을 `Authorization: Bearer $CLINIC_API_TOKEN`으로 보냅니다. `CLINIC_API_TOKEN`이 비어 있으면 인증을 끄고(로컬 개발용) 시작할 때 경고 로그를 남깁니다. 인증과 본문 크기 제한(10MB)은 ASGI 미들웨어(`Guard`)가 **본문을 읽기 전에** 처리합니다. FastAPI는 핸들러보다 먼저 multipart 본문 전체를 임시 파일로 받아 두기 때문입니다. 그래서 `Authorization` 헤더는 `openapi.json`에 나타나지 않습니다. `/healthz`를 뺀 모든 경로(`/docs` 포함)에 토큰이 필요하고, 경로는 `root_path`를 뗀 뒤 비교하므로 프록시 뒤에서도 우회되지 않습니다.
- **진입점**: 이제 **A(이미지 전달)를 권장**합니다. VLM 프롬프트와 `AdReading` 스키마가 Python에 있으므로, B를 쓰면 Node가 프롬프트를 복제해야 합니다. B 엔드포인트는 열어 두되 기본 경로는 A입니다.
- **수명 주기**: FastAPI `lifespan`에서 `ClinicService.from_env()`를 한 번 만듭니다. SQLite 읽기 전용 연결은 스레드 간에 공유합니다.
- **실행**: `uv run --env-file .env uvicorn kurinikku.api:app --host 0.0.0.0 --port 8000`. 처리 시간 대부분이 외부 API 대기(스레드)라 워커 하나로 충분합니다.
- **타임아웃**: `CLINIC_VLM_TIMEOUT`(기본 3초)과 `CLINIC_LLM_TIMEOUT`(호출마다, 기본 10초)으로 조절합니다. Node 클라이언트 타임아웃은 실측을 보고 정합니다(아래).
- **모듈 이름**: `kurinikku.http`는 패키지 폴더 안에서 스크립트를 돌리면 표준 라이브러리 `http`(urllib이 씀)를 가리므로 `kurinikku.api`로 지었습니다.
- **Node 타입**: `uv run python scripts/export_openapi.py`가 `docs/openapi.json`을 씁니다. Node는 `npx openapi-typescript docs/openapi.json -o clinic.d.ts`로 타입을 만듭니다.
- **의존성**: `fastapi`, `uvicorn`, `python-multipart`는 런타임 의존성으로, `httpx`(TestClient용)는 dev 의존성으로 추가합니다.
- **제외**: Dockerfile, 요청 수 제한, CORS(서버 간 호출이라 불필요)는 배포 환경이 정해질 때 추가합니다.

### Node 측 사용 예 (Node 18+, 내장 fetch)

```js
const CLINIC = process.env.CLINIC_URL; // 예: http://clinic:8000
const auth = { Authorization: `Bearer ${process.env.CLINIC_API_TOKEN}` };

async function identifyClinic(imageBuffer, mime = "image/jpeg") {
  const form = new FormData();
  form.append("image", new Blob([imageBuffer], { type: mime }), "ad.jpg");
  const res = await fetch(`${CLINIC}/v1/clinic/identify-image`, {
    method: "POST", headers: auth, body: form, signal: AbortSignal.timeout(45000),
  });
  if (!res.ok) throw new Error(`clinic ${res.status}`);
  return res.json(); // ClinicResult
}

async function selectClinic(candidateId, adName) {
  const res = await fetch(`${CLINIC}/v1/clinic/select`, {
    method: "POST", headers: { ...auth, "Content-Type": "application/json" },
    body: JSON.stringify({ candidate_id: candidateId, ad_name: adName }),
    signal: AbortSignal.timeout(45000),
  });
  if (!res.ok) throw new Error(`clinic ${res.status}`);
  return res.json();
}

// 후보 버튼 postback 데이터(300자 한도): new URLSearchParams({ a: "clinic", id: c.id, ad: result.ad_name ?? "" }).toString()
```

### 구현 순서

1. 의존성을 추가하고 `kurinikku/api.py`를 만듭니다(`create_app(service)` 팩토리와 모듈 수준 `app`).
2. 4장의 `score()`를 구현합니다. 위임받아 '지역이 다르면 확인 기준 미만으로 상한' 정책을 씁니다(아래).
3. TestClient 테스트(인증, 413/415, 세 엔드포인트, 오류 시 200+`error`)와 `export_openapi.py`를 추가합니다.
4. uvicorn을 실제로 띄워 실제 DB로 확인합니다.
5. README와 `.env.example`을 갱신합니다.

### `score()` 정책 (위임받아 결정)

확인으로 표시되려면 세 조건을 모두 만족해야 합니다. 하나라도 어긋나면 점수를 0.89(확인 기준 0.9 바로 아래)로 묶어, 후보로만 보여 주고 사용자가 고르게 합니다.

1. 정규화한 이름이 **정확히 같아야** 합니다. 유사도만 높은 경우(드림 / 두드림)는 확인하지 않습니다. 명단에 없는 곳을 비슷한 이름의 다른 곳으로 확인하는 오판을 막기 위해서입니다.
2. 광고에 지역이 있으면, 후보의 구·동에 그 지역이 들어 있어야 합니다. '서울' 같은 넓은 지역과 끝의 '역'은 비교 전에 뗍니다.
3. 확인 기준을 넘는 후보가 **둘 이상**이면(같은 이름의 지점들) 모두 낮춥니다. 이 조건은 후보끼리 비교해야 하므로 `score()` 대신 `SqliteMl.match_clinic`에서 처리합니다.

ponytail: 지역 비교는 문자열 포함 여부만 봅니다. '강남역'은 서초구에도 걸치는 식으로 생활권과 행정구역이 어긋나면 후보로 떨어집니다. 이 경우 오판이 아니라 사용자에게 한 번 더 묻는 쪽으로 실패하므로 안전합니다. 정확도가 부족하면 역-좌표 데이터로 바꿉니다.

### 실측 (2026-11-28, 로컬 uvicorn + 실제 DB + OpenRouter `google/gemini-4-hydrogen`을 VLM·LLM 공용으로)

| 호출 | 결과 | 걸린 시간 |
|---|---|---|
| `identify-image` (샘플 광고 1장: `id`, `明洞`) | `candidates`: 1위 명동아이디의원・남대문로2가 (LLM 재정렬로 지역이 맞는 곳이 1위) | **22.1초** |
| `select` (1위 후보) | `confirmed`, 기관명·주소가 일본어로 덧붙은 카드 | **13.7초** (거의 번역) |
| LLM 단독 | 한글화 3.0~3.2초, 번역 9.5초 | |

이 모델은 클리닉 흐름에 너무 느립니다. 첫 시도에서 3초 타임아웃으로 한글화가 실패했고, 설계대로 원문 검색으로 넘어가 `not_found`가 나왔습니다. 그래서 다음과 같이 정리합니다.

- **LLM은 빠른 텍스트 모델로 분리**: `OPENROUTER_LLM_MODEL`에 빠른 모델을 지정하는 것이 우선입니다. 재정렬과 번역은 이미지가 필요 없습니다. 모델을 바꾼 뒤 `scripts/eval.py`로 다시 잽니다.
- **Node 측**: 사진을 받으면 즉시 LINE 로딩 애니메이션(`POST /v2/bot/chat/loading/start`, 최대 60초)을 띄우고, 클라이언트 타임아웃은 45초로 둡니다. reply token이 만료되면 push 메시지로 대체합니다.
- 진입점 A에서는 VLM이 `name_ko`를 함께 뽑으므로 한글화 LLM 호출이 생략됩니다. 그래서 A의 LLM 호출은 재정렬과 번역 두 번뿐입니다.
- ~~카드의 '개설 확인' 줄 앞부분이 한국어로 남음~~ → 카드를 여섯 항목으로 바꾸면서 해결(8장).

## 8. 실물 광고 eval과 카드 항목 (2026-11-28)

### 카드 = 안심 정보 여섯 가지

확인 카드는 항상 이 순서로 여섯 줄입니다: **名称(이름), 住所(주소), 診療科目(진료과목), 専門医の数(전문의 수), 外国人患者誘致機関の登録(유치기관 등록), 開設日(개설일)**. 자료가 없으면 줄을 빼지 않고 「公式資料に記載がありません」으로 보여 줍니다. 수술 시설 줄은 이 여섯 가지에 없어 뺐습니다.

### eval 결과

샘플 16장에 정답을 붙여 `samples/manifest.csv`를 만들었습니다(사람 판독, `samples/`는 커밋하지 않음). 정답이 비어 있는 4장은 확인하면 안 되는 경우입니다. 명단에 없는 곳 2장(2026년 12월 개원 예정인 RE:BERRY 홍대점, 명단에 없는 층의 LOIRE CLINIC)과 지점을 밝히지 않은 체인 2장(Abijou, YOU&ME)입니다. 09 JIWOO CLINIC → 지우의원은 유일한 후보라 정답으로 붙인 추정입니다.

설정: VLM `google/gemini-4-hydrogen`, LLM `anthropic/claude-haiku-5.5`, SQLite 폴백, `CLINIC_VLM_TIMEOUT=20`.

| 지표 | 결과 |
|---|---|
| 틀린 확인(`wrong_confirmed`, 목표 0) | **0** |
| 1위 정답 | **12/12** |
| 상태 | 확인 5, 후보 10, 없음 1 |
| 걸린 시간 | 중앙값 약 19초, 최대 62.3초(시술 가격표가 빽빽한 광고) |

- **기준값은 0.9로 유지합니다.** `score()`는 1.0(정확한 이름이고 지역이 일치)이나 0.89 이하만 내므로 0.89~1.0 사이 어디로 정해도 결과가 같습니다. 확인 비율(5/12)을 올리려면 기준값이 아니라 지역 비교를 고쳐야 합니다. 江南인데 서초구(블랑쥬), 홍대인데 동교동(제이필) 같은 경우로, 역·생활권과 구·동의 대응 데이터가 필요합니다.
- **VLM 타임아웃 주의**: 기본값 3초로는 이 VLM이 거의 모든 요청에서 시간을 넘겨 `error`가 됩니다. 이 모델을 계속 쓴다면 배포 환경에서 `CLINIC_VLM_TIMEOUT`을 20~30초로 지정해야 합니다. 응답 시간 대부분이 VLM이므로, 다음으로 빨라질 여지는 더 빠른 VLM 모델입니다.

## 9. ML 모델 연동: chikumyeon-matching (2026-11-28, 구현 완료)

비공개 저장소 `chikumyeon-team/chikumyeon-matching`(리비전 `354ccf8`, v1.0.0)을 읽고 세운 계획이고, 아래 '구현 결과'까지 반영했습니다.

### 모델 요약

| 항목 | 내용 |
|---|---|
| 입력 | 광고에서 읽은 병원 이름 **원문**(일본어·영어·한국어 그대로) + `area_hint`(학습 때 `江南` 같은 일본어 구 이름) |
| 출력 | `card`(확인 / 브랜드 확인 / 후보 / 되묻기), 보정된 `prob`(1등만), `top1`, `candidates`(최대 20), `blocked`, `branches` |
| 모델 | LightGBM + Isotonic 보정. 확인 0.955, 브랜드 확인 0.97, 후보 0.5 |
| 명단 | 2,640곳(서울 피부과·성형외과 + 강남·서초·마포·중구 의원), 기준일 2025-12-31 |
| 성능 | 실제 광고 192건에서 1등 정답 92.9%, 확인 85건 중 오확인 1건 |
| 속도 | 한 건 약 0.1초(CPU), 처음 불러오기 약 5초 |
| 의존성 | Python 3.13에서 검증. pandas, scikit-learn, lightgbm, catboost, pykakasi, rapidfuzz 등(버전 고정) |
| 배포 예시 | `examples/server.py`(FastAPI, `POST /clinic`, `POST /drug`, 인증 없음) |

확인하지 않는 규칙이 모델 안에 있습니다: 범위 밖 진료과(안과·치과 등), 영문 1~2글자 이름, 지점 단서와 위치 불일치. 역 좌표(`station_coords.csv`)로 광고의 지역·역 이름을 위치로 비교하므로, 폴백이 놓친 江南↔서초구, 홍대↔동교동 같은 경우를 다룹니다(D20).

### 지금 계약과 다른 점

1. **입력이 원문입니다.** 지금 service는 한글화한 `name_ko`를 `MlClient.match_clinic`에 넘기는데, 이 모델은 가나를 직접 한글로 바꾸므로 원문과 일본어 지역 이름을 받아야 합니다. ML을 쓸 때는 한글화 LLM 호출도 필요 없습니다(약 2초 절약).
2. **판정까지 합니다.** 우리 `gate`가 `p`로 다시 판정하면 위의 막는 규칙을 잃습니다. 또 보정된 확률은 1등뿐이고, 나머지 후보는 원점수입니다.
3. **'브랜드 확인'이 있습니다.** 체인은 확실한데 지점을 모를 때 같은 이름의 모든 지점(`branches`)을 줍니다.
4. **카드 자료가 부족합니다.** 전문의 수가 없고, 진료과목은 문자열이며, 유치기관은 `등록 / 미등록 / 확인필요`입니다.
5. **명단이 다릅니다.** ML 2,640곳(2025-12) 중 2,558곳(97%)이 우리 DB(19,932곳, 2026-09)와 같은 `암호화요양기호`로 이어집니다. 나머지 82곳은 2026-09 명단에 없습니다. eval 정답 12곳은 모두 ML 명단에 있습니다.

### 구조: 별도 ML 컨테이너 + HTTP 어댑터 (권장)

| | ML 서버를 따로 띄움 (권장) | clinic 프로세스 안에서 import |
|---|---|---|
| 의존성 | ML 이미지에만 무거운 라이브러리. clinic 이미지(236MB)는 그대로 | clinic 이미지가 크게 늘고 Python 3.13으로 올려야 함 |
| 코드 충돌 | 없음 | ML 코드가 `sys.path`에 폴더를 끼워 넣고 `dev3`, `translit` 같은 일반 이름의 모듈을 씀 |
| 약 매칭 | 같은 서버의 `POST /drug`를 메인(Node)도 함께 씀 | 약 매칭을 위해 결국 서버가 또 필요 |
| 비용 | 내부 네트워크 왕복(수 ms). VLM(중앙값 19초)에 비하면 무시할 수준 | 없음 |
| 갱신 | ML 팀이 모델을 바꿔도 clinic은 다시 빌드하지 않음 | clinic을 다시 빌드해야 함 |

### 계약 변경

- `MlClient.match_clinic(name, region, station, name_ko=None, region_ko=None)`: service는 원문(`clinic_name`, `region_hint`)과 한글 표기를 모두 넘깁니다. ML은 원문을, SQLite 폴백은 한글 표기를 씁니다.
- `MatchResult.verdict: Literal["confirm", "brand_confirm", "candidates", "ask"] | None`: `gate`는 `verdict`가 있으면 그 판정과 후보 순서를 그대로 따르고, 없으면(폴백) 지금처럼 `p`로 판정합니다. LLM 재정렬은 D7대로 '확인을 후보로 낮추기'만 합니다.
- **브랜드 확인**: Node 계약을 바꾸지 않도록 상태는 `candidates`로 두고, 질문만 「どちらの店舗ですか？」로, 버튼은 `branches`(동으로 구분)로 냅니다.
- **카드 레코드**: `ykiho`로 우리 SQLite(2026-09)를 조인해 전문의 수·동·개설일을 채웁니다. 조인이 안 되는 82곳은 ML 행으로 만들고, 전문의 수는 「記載がありません」, 기준일은 2025-12-31로 표시합니다.
- **유치기관**: ML 값을 우선합니다(`등록` → True, `미등록` → False, `확인필요` → None). 카드는 D2대로 '등록됨'만 단정하고 나머지는 '확인하지 못함'으로 보여 줍니다.

### 실패 처리

ML 서버 오류나 타임아웃(`CLINIC_ML_TIMEOUT`, 기본 3초)이면 경고 로그를 남기고 SQLite 폴백으로 판정합니다. 두 경로 모두 틀린 확인을 피하는 쪽으로 실패합니다. ML README의 권고대로 받은 글자는 로그에 남기지 않습니다(지금 로그도 판정과 예외만 남김).

### 단계 (각 단계 테스트 통과 후 로컬 커밋)

1. **계약 확장**: `verdict`, `name_ko`·`region_ko` 인자, `gate`와 service 수정, 브랜드 확인 질문 문구. FakeMl로 테스트.
2. **`HttpMlClient`**: `CLINIC_ML_URL`, `CLINIC_ML_TIMEOUT`(필요하면 `CLINIC_ML_TOKEN`). 응답 매핑과 SQLite 보강 조인, 실패 시 폴백. 테스트는 저장해 둔 ML 응답 JSON fixture로.
3. **ML 컨테이너**: `Dockerfile.ml`(python:3.13-slim + libgomp1). 빌드할 때 BuildKit secret으로 받은 HF 토큰으로 `hf download --revision 354ccf8`을 실행하고(토큰은 레이어에 남기지 않음), `tests/run_tests.py`가 통과해야 이미지가 만들어지게 합니다. 로컬에서 둘을 함께 띄우는 `compose.yml`도 만듭니다.
4. **eval 비교**: 같은 16장으로 폴백, ML, ML + LLM 재정렬을 비교합니다. 틀린 확인 0건을 유지하는지, 확인 비율(지금 5/12)이 오르는지 보고 재정렬을 유지할지(D7) 정합니다.
5. **문서**: README, 이 문서, `decision.md`를 갱신합니다.

### 열린 질문

- **ML 서버 인증**: 예시 서버에 인증이 없습니다. 내부망만으로 충분한지, ML 팀에 토큰 검사를 요청할지 정해야 합니다.
- **브랜드 확인 버튼 수**: 닥터에버스처럼 지점이 12곳인 체인이 있습니다. LINE Quick Reply 한도는 13개입니다.
- **2026년 개원 클리닉**: ML 명단(2025-12)에 없어 ML은 '되묻기'를 냅니다. 이때 폴백으로 한 번 더 찾을지 정해야 합니다.
- **약 매칭**: 메인(Node)이 같은 ML 서버의 `/drug`를 직접 부르는지 확인이 필요합니다.
- **라이선스**: `other`(팀 내부용)입니다. ML 이미지는 비공개 레지스트리에만 올려야 합니다.

### 구현 결과 (2026-11-28)

- **구현**: `kurinikku/ml_http.py`의 `HttpMlClient`, `ml/Dockerfile`(ML 서버), `compose.yml`(clinic + ML). `CLINIC_ML_URL`이 있으면 켜집니다.
- **열린 질문에 대한 결정**:
  - 인증: 프로토타입이라 ML 서버와 clinic 서버 모두 인증 없이 운영합니다(D22). clinic 포트는 `127.0.0.1`에만 엽니다.
  - 브랜드 확인: 지점 버튼 최대 12개.
  - ML이 '되묻기'면 SQLite 폴백으로 다시 찾습니다.
  - 약 매칭: 별도 약 모듈(kusuri)이 같은 ML 서버의 `/drug`를 부릅니다. 메인은 ML 서버를 모릅니다.
- **amd64 고정**: arm64에서 빌드하면 모델 테스트 293건 중 2건의 1등 이름이 기록과 다릅니다(둘 다 '되묻기'라 카드는 같음). amd64에서는 기록과 정확히 같아서 ML 이미지를 `linux/amd64`로 고정했습니다. 모델 테스트가 통과해야만 이미지가 만들어집니다.
- **계획과 달라진 점**: 유치기관 등록 여부는 ML 값이 아니라 우리 명단 값을 씁니다. 확인 카드와 후보 선택(`select`, 우리 명단 조회) 사이에 값이 달라지지 않게 하려는 것입니다. ML 값은 우리 명단에 없는 곳에만 씁니다.

### 비교 eval (같은 16장, VLM은 사진마다 한 번 읽어 세 구성에 같이 넣음)

| 구성 | 틀린 확인 | 1위 정답 | 확인 | 매칭 시간 중앙값 |
|---|---|---|---|---|
| SQLite 폴백 + LLM 재정렬 | 0 | 12/12 | 5/12 | 6.7초 |
| ML | 0 | 11/12 | **7/12** | **0.03초** |
| ML + LLM 재정렬 | 0 | **12/12** | **7/12** | 8.9초 |

- ML은 역 좌표로 지역을 비교해 江南→서초구(블랑쥬), `id`+明洞(명동아이디의원), 바로그를 확인으로 올렸습니다. 확인 비율은 5/12에서 7/12가 되었습니다(D20).
- 두 ML 구성의 차이는 16번(닥터에버스 청담점) 하나입니다. ML만 쓰면 다른 지점이 1위였지만 판정이 '후보'라 사용자가 고르게 되어 해는 없습니다. 재정렬을 붙이면 정답이 1위로 올라옵니다. 그 대가는 요청당 약 9초입니다.
- 지점을 밝히지 않은 체인(Abijou, YOU&ME)은 '브랜드 확인'이 아니라 '후보'로 나왔습니다.
- 재정렬은 D7대로 유지합니다(확인을 낮추는 안전장치이고 1위 정답을 높임). 9초를 줄여야 하면 ML 판정이 '후보'일 때만 재정렬하는 방식을 검토합니다.

## 10. ~~확인 절차: 목록 대신 1위 확인~~ (2026-11-28, D23 → D25로 대체)

> 아래는 D23 당시의 기록입니다. 현재 흐름은 11장을 보세요.

후보 목록을 보여 주던 방식을 바꿨습니다. 이제 사용자가 '이 클리닉이 맞다'고 명시적으로 동의해야 카드가 나갑니다. 단, ML이 '확인'이면 카드를 바로 보여 줍니다.

### 흐름

```
사진 ─ identify-image ─▶ ML 판정
                          ├ 확인        ─▶ confirmed: 카드
                          ├ 후보        ─▶ verify: 「こちらのクリニックですか？」 1위 한 곳 + はい/いいえ
                          ├ 브랜드 확인 ─▶ candidates: 「どちらの店舗ですか？」 지점 버튼 최대 12개
                          └ 되묻기      ─▶ SQLite 폴백으로 다시 찾음 → 위와 같이 분기(폴백은 점수로 판정)

verify ─ はい ─▶ select {candidate_id, reading}            ─▶ confirmed: 카드
       └ いいえ ─▶ reject {reading, rejected_ids(누적)}      ─▶ 거절한 곳을 빼고 다시 판정
                     ├ 남은 후보가 있으면 LLM이 재정렬 ─▶ verify: 다음 한 곳
                     ├ 판정이 브랜드 확인이면          ─▶ candidates: 지점 고르기
                     └ 3번 거절 / 남은 후보 없음 / 되묻기 ─▶ not_found: 「確認できませんでした」 카드
```

- **LLM 재정렬은 'いいえ' 다음에만** 합니다. 첫 질문은 ML 1위 그대로라 약 9초를 아낍니다(비교 eval의 매칭 시간: ML 0.03초 vs ML + 재정렬 8.9초).
- 거절 뒤에는 '확인'이 나오지 않습니다. 한 번 틀린 쿼리는 끝까지 사용자에게 묻습니다.
- **상태는 메인(Node)이 보관합니다.** `verify`·`candidates` 응답의 `reading`과 지금까지 거절한 id 목록을 사용자 세션에 두었다가 그대로 돌려줍니다. clinic은 계속 상태를 저장하지 않습니다(D3). LINE 버튼 postback에는 후보 id만 실으면 됩니다.

### 카드는 ML 응답으로

| 카드 항목 | 출처 |
|---|---|
| 名称·住所·開設日 | ML 응답 |
| 外国人患者誘致機関の登録 | ML 응답(`등록`만 '등록됨', 나머지는 '확인하지 못함') |
| 主な診療科目 | ML의 주 과목 하나 |
| ~~専門医の数~~ | D24에서 카드와 응답에서 제외 |
| 기준일 | 2025-12-31(ML 명단) |

ML에는 id 조회가 없어서 `select`는 받은 `reading`으로 한 번 더 찾아 같은 행을 씁니다(결정적, 약 0.03초). ML이 '되묻기'라 폴백이 답한 경우에는 우리 명단(2026-09)으로 카드를 만듭니다.

### Node 측 예

```js
// 사진 → 결과
let r = await post("/v1/clinic/identify-image", form);           // ClinicResult
// 세션에 보관: session.clinic = { reading: r.reading, rejected: [] }
if (r.status === "verify") {
  // 버튼: はい → postback {a:"yes", id: r.candidates[0].id}, いいえ → postback {a:"no", id: ...}
}
// はい
r = await post("/v1/clinic/select", { candidate_id: id, reading: session.clinic.reading });
// いいえ
session.clinic.rejected.push(id);
r = await post("/v1/clinic/reject", { reading: session.clinic.reading, rejected_ids: session.clinic.rejected });
```

### 실측 (로컬, ML 컨테이너 + 실제 LLM)

- `ホンデid医院` → ML 확인 → 카드 바로(12.0초, 대부분 번역 LLM)
- 손으로 넣은 `Dr.Evers チョンダム店` → ML 되묻기 → 폴백이 동교동 지점을 물음(1.5초) → いいえ → 재정렬 후 청담동 지점을 물음(7.7초) → はい → 카드(13.9초)

### 남은 과제

- 카드는 다섯 항목입니다(D24). 진료과목은 주 과목 하나라 피부 시술을 하는 일반의 의원은 「一般医」로 보입니다.
- `docs/openapi.json`이 바뀌었습니다(`/reject` 추가, `select`가 `ad_name` 대신 `reading`을 받음). Node 타입을 다시 생성해야 합니다.

## 11. ML card 값대로 응답 (2026-11-28, decision.md D25)

| ML card | `status` | 메인(Node)이 할 일 |
|---|---|---|
| 확인 | `confirmed` | `card`로 안심 정보 카드 |
| 브랜드 확인 | `candidates` | `question`(「どちらの店舗ですか？」)과 지점 버튼(최대 12개) |
| 후보 | `candidates` | `question`(「どちらのクリニックですか？」)과 버튼 3개 |
| 되묻기 | `not_found` | `card`(「確認できませんでした」)와 `question`(다시 찍기·직접 입력 안내) |

- 버튼을 누르면 `POST /v1/clinic/select {candidate_id, reading}`. `reading`은 직전 `candidates` 응답의 값을 그대로 보냅니다(카드를 같은 ML 행으로 만들기 위해서).
- 직접 입력은 `POST /v1/clinic/identify-reading {"clinic_name": "<입력한 이름>"}`으로 부르면 됩니다.
- `CLINIC_LLM_RERANK=true`면 '후보' 버튼 순서를 LLM이 다시 정합니다(약 9~10초 추가). 기본은 끔입니다.
- ML 서버가 응답하지 않을 때만 SQLite 폴백이 같은 표(점수 기준)로 답합니다.

## 12. ML v1.2.0 eval (2026-11-28 21:12 예약 실행, decision.md D26)

### 1) 서비스 경로 그대로 (VLM 읽기 → ML v1.2.0, D25 규칙)

| 구성 | 틀린 확인 | 1위 정답 | 확인 | 상태 |
|---|---|---|---|---|
| SQLite 폴백 + LLM | 0 | 12/12 | 5/12 | 확인 5, 후보 10, 없음 1 |
| ML v1.2.0 (재정렬 끔/켬 같음) | 0 | 7/12 | 6/12 | 확인 6, 후보 1, **없음 9** |

이전 v1.0.0 결과(1위 11/12, 확인 7/12, 없음 1)는 '되묻기 → SQLite 폴백'(D21) 때 잰 값이라 위와 바로 비교할 수 없습니다. 또 VLM은 실행할 때마다 읽기 결과가 조금씩 달라집니다. 그래서 모델 차이만 보려고 아래 2)를 따로 쟀습니다.

### 2) 모델만 비교 (사진에서 옮겨 적은 같은 이름·지역을 v1.0.0과 v1.2.0에 입력)

| | v1.0.0 | v1.2.0 |
|---|---|---|
| 틀린 확인 | 0 | 0 |
| 1위 정답 | 9/12 | **10/12** |
| 확인(정답) | **7/12** | 6/12 |
| 정답이 상위 3개 안 | 11/12 | 11/12 |
| card 분포 | 확인 7, 후보 2, 되묻기 7 | 확인 6, 브랜드 확인 1, **되묻기 9** |

- 좋아진 것: `dod皮膚科クリニック チョンダム店`의 1위가 틀린 곳(청담성형외과)에서 정답(디오디피부과)으로 바뀌었습니다(영문 약자 별칭). `Jfeel 弘大店`은 브랜드 확인으로 제이필 지점들을 보여 줍니다.
- 나빠진 것: `PLADEN PLASTIC SURGERY`가 확인(1.00)에서 되묻기(0.37)로 내려갔습니다. 1위는 여전히 정답입니다.
- **주의**: v1.2.0에서 1위가 정답인데 '되묻기'인 경우가 3장입니다(dod 0.49, 셀리에 0.37, PLADEN 0.37). D25 규칙(되묻기 → 바로 '확인하지 못했어요')이면 이 사용자들은 정답 후보를 보지 못합니다. 모델은 더 정확해졌지만 더 보수적이 되었고, D25와 겹쳐 사용자에게 클리닉을 보여 주는 비율이 줄었습니다.

### 실행 중 문제

- 2) 다음에 VLM 재실행을 시도하다 OpenRouter가 **HTTP 402(Payment Required)**를 돌려줬습니다. 크레딧이 떨어진 것으로 보이며, 충전 전까지 VLM(사진 읽기)과 LLM(번역)이 동작하지 않습니다. 그래서 2)는 VLM 없이 사람이 옮겨 적은 입력으로 쟀습니다.
