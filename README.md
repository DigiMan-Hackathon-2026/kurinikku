# kurinikku

DigiMan「찍으면 안심」의 클리닉 모듈입니다. 패키지 이름은 저장소와 같은 `kurinikku`(クリニック)입니다. 클리닉 광고 사진을 받아 글자를 인식하고, 공식 명단과 매칭한 뒤 3분기 판정을 거쳐 클리닉 카드(`ClinicResult`)를 돌려줍니다. Node.js LINE 클라이언트는 HTTP(FastAPI)로 호출합니다.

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
| `POST /v1/clinic/select` | 후보 버튼에서 고른 곳 → 카드 |
| `GET /healthz` | 헬스체크 |

Node 타입 생성: `uv run python scripts/export_openapi.py` 후 `npx openapi-typescript docs/openapi.json -o clinic.d.ts`.
