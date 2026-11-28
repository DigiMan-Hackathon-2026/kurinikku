# kurinikku

DigiMan「찍으면 안심」의 클리닉 모듈입니다. 패키지 이름은 저장소와 같은 `kurinikku`(クリニック)입니다. 클리닉 광고 사진을 받아 글자를 인식하고, 공식 명단과 매칭한 뒤 3분기 판정을 거쳐 클리닉 카드(`ClinicResult`)를 돌려줍니다. Node.js LINE 클라이언트는 HTTP(FastAPI)로 호출합니다.

- 결정 기록(최신순): [decision.md](decision.md)
- 설계와 인터페이스: [docs/integration_plan.md](docs/integration_plan.md) (HTTP는 7장), 스키마: [docs/openapi.json](docs/openapi.json)
- ml 모듈이 배포되기 전에는 공공데이터로 만든 SQLite 폴백(`kurinikku.fallback`)으로 매칭합니다.

```bash
uv sync
cp .env.example .env                       # 키 채우기
uv run python scripts/build_index.py       # data/ CSV → data/clinics.db (약 2초)
uv run --env-file .env uvicorn kurinikku.api:app --host 0.0.0.0 --port 8000
uv run pytest
```

| 엔드포인트 | 용도 |
|---|---|
| `POST /v1/clinic/identify-image` | 광고 사진(multipart `image`) → 판정 (권장) |
| `POST /v1/clinic/identify-reading` | 이미 읽은 피처(`AdReading` JSON) → 판정 |
| `POST /v1/clinic/select` | 'はい' 또는 지점 버튼 → 카드 (`candidate_id`, `reading`) |
| `POST /v1/clinic/reject` | 'いいえ' → 거절한 곳을 빼고 다시 판정 (`reading`, `rejected_ids`) |
| `GET /healthz` | 헬스체크 |

응답 `status`: `confirmed`(카드), `verify`(1위 한 곳이 맞는지 はい/いいえ), `candidates`(지점 고르기), `not_found`, `read_failed`, `error`. 흐름은 [docs/integration_plan.md 10장](docs/integration_plan.md)을 보세요.

Node 타입 생성: `uv run python scripts/export_openapi.py` 후 `npx openapi-typescript docs/openapi.json -o clinic.d.ts`.

## Docker

ML 서버(chikumyeon-matching)까지 함께 띄우려면 `hf auth login` 후 `docker compose up --build`를 실행합니다(clinic은 `127.0.0.1:8000`, ML은 compose 내부망). ML 이미지는 비공개 HF 저장소를 받으므로 읽기 권한이 있는 계정이 필요하고, 모델 테스트가 통과해야 만들어집니다.

clinic만 띄우는 경우:

배포 형태는 미정이고, 컨테이너 하나로 돌릴 수 있게만 준비했습니다. `data/`에 공공데이터 CSV가 있어야 하고, 빌드할 때 이미지 안에서 `clinics.db`를 만듭니다(최종 이미지 약 236MB, 비루트 사용자, `/healthz` 헬스체크).

```bash
docker build -t kurinikku .
docker run --env-file .env -e CLINIC_API_TOKEN=<토큰> -e CLINIC_VLM_TIMEOUT=30 -p 8000:8000 kurinikku
```

`.env`는 이미지에 들어가지 않습니다(`.dockerignore`). 현재 VLM은 3초 안에 응답하지 못하므로 `CLINIC_VLM_TIMEOUT`을 꼭 지정하세요.
