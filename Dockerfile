# kurinikku HTTP API (docs/integration_plan.md 7장)
#
#   docker build -t kurinikku .        # data/에 공공데이터 CSV가 있어야 한다. 이미지 안에서 clinics.db를 만든다
#   docker run --env-file .env -e CLINIC_API_TOKEN=... -e CLINIC_VLM_TIMEOUT=30 -p 8000:8000 kurinikku
#
# 비밀값(.env)은 이미지에 넣지 않는다(.dockerignore). 실행할 때 환경 변수로 넘긴다.

FROM python:3.12-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# 공공데이터 CSV(약 140MB) → clinics.db(약 32MB). 최종 이미지에는 DB만 들어간다.
FROM deps AS index
COPY data/*.csv ./data/
COPY scripts/build_index.py ./scripts/
RUN .venv/bin/python scripts/build_index.py --data data --out /clinics.db

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=deps /app/.venv /app/.venv
COPY --from=index /clinics.db /app/data/clinics.db
ENV PATH="/app/.venv/bin:$PATH" CLINIC_DB=/app/data/clinics.db PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["uvicorn", "kurinikku.api:app", "--host", "0.0.0.0", "--port", "8000"]
