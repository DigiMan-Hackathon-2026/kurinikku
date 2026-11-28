"""Node.js LINE 클라이언트용 HTTP 어댑터 (docs/integration_plan.md 7장). ClinicService 메서드를 1:1로 노출한다.

    uv run --env-file .env uvicorn kurinikku.api:app --host 0.0.0.0 --port 8000

도메인 결과는 항상 200 + ClinicResult. HTTP 오류는 인증(401)·이미지 크기(413)·형식(415)·요청 형식(422)뿐이다.
"""

import hmac
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel

from kurinikku.contracts import AdReading, ClinicResult, Lang
from kurinikku.service import ClinicService

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # LINE 이미지 메시지 상한
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


class SelectRequest(BaseModel):
    candidate_id: str
    ad_name: str | None = None  # 후보 버튼 postback에 실어 온 광고 이름


def create_app(service: ClinicService | None = None, token: str | None = None) -> FastAPI:
    """service가 없으면 시작할 때 ClinicService.from_env()로 만든다. token이 None이면 CLINIC_API_TOKEN, 빈 값이면 인증 끔."""
    token = os.environ.get("CLINIC_API_TOKEN", "") if token is None else token
    expected = f"Bearer {token}".encode()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service or ClinicService.from_env()
        if not token:
            log.warning("CLINIC_API_TOKEN 없음: 인증 없이 동작 (로컬 개발용)")
        yield

    def authorize(authorization: Annotated[str | None, Header()] = None) -> None:
        if token and not hmac.compare_digest((authorization or "").encode(), expected):
            raise HTTPException(401, "invalid token")

    def svc(request: Request) -> ClinicService:
        return request.app.state.service

    Svc = Annotated[ClinicService, Depends(svc)]
    v1 = APIRouter(prefix="/v1/clinic", dependencies=[Depends(authorize)])

    @v1.post("/identify-image")
    async def identify_image(service: Svc, image: Annotated[UploadFile, File()], lang: Lang = "ja") -> ClinicResult:
        """[A] 광고 사진 → VLM 읽기 → 매칭 → 판정. 권장 경로."""
        if image.content_type not in IMAGE_TYPES:
            raise HTTPException(415, f"image must be one of {sorted(IMAGE_TYPES)}")
        data = await image.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "image larger than 10MB")
        return await service.identify_from_image(data, image.content_type, lang)

    @v1.post("/identify-reading")
    async def identify_reading(service: Svc, reading: AdReading, lang: Lang = "ja") -> ClinicResult:
        """[B] 메인이 VLM으로 읽은 피처 → 매칭 → 판정."""
        return await service.identify_from_reading(reading, lang)

    @v1.post("/select")
    async def select(service: Svc, body: SelectRequest, lang: Lang = "ja") -> ClinicResult:
        """후보 버튼에서 고른 곳 → 번역된 확인 카드."""
        return await service.select(body.candidate_id, body.ad_name, lang)

    app = FastAPI(title="DigiMan clinic", version="1.0.0", lifespan=lifespan)
    app.include_router(v1)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
