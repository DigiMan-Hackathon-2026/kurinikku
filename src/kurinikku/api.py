"""Node.js LINE 클라이언트용 HTTP 어댑터 (docs/integration_plan.md 7장). ClinicService 메서드를 1:1로 노출한다.

    uv run --env-file .env uvicorn kurinikku.api:app --host 0.0.0.0 --port 8000

도메인 결과는 항상 200 + ClinicResult. HTTP 오류는 인증(401)·이미지 크기(413)·형식(415)·요청 형식(422)뿐이다.
"""

import hmac
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kurinikku.contracts import AdReading, ClinicResult, Lang
from kurinikku.service import ClinicService

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # LINE 이미지 메시지 상한
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_BODY_BYTES = MAX_IMAGE_BYTES + 64 * 1024  # multipart 경계·헤더 여유
PUBLIC_PATHS = {"/healthz"}  # 인증 없이 여는 경로. 나머지는 전부 토큰 필요 (fail closed)


class Guard:
    """PUBLIC_PATHS 밖의 모든 요청을 본문을 읽기 전에 인증하고, 본문은 받는 중에 크기를 센다.

    FastAPI는 의존성·핸들러보다 먼저 multipart 본문 전체를 임시 파일로 받아 두므로, 핸들러 안의 검사만으로는
    인증 없이 큰 본문을 디스크에 쌓을 수 있다. 그래서 ASGI 단계에서 막는다.
    """

    def __init__(self, app, expected: bytes | None):
        self.app, self.expected = app, expected

    async def __call__(self, scope, receive, send):
        # 라우터와 같은 기준(root_path를 뗀 경로)으로 비교한다. 프록시 뒤 --root-path에서도 우회되지 않게.
        path, root = scope.get("path", ""), scope.get("root_path", "")
        if root and path.startswith(root):
            path = path[len(root) :]
        if scope["type"] != "http" or path in PUBLIC_PATHS:
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        if self.expected and not hmac.compare_digest(headers.get(b"authorization", b""), self.expected):
            return await JSONResponse({"detail": "invalid token"}, 401)(scope, receive, send)
        if int(headers.get(b"content-length", b"0") or 0) > MAX_BODY_BYTES:
            return await JSONResponse({"detail": "body larger than 10MB"}, 413)(scope, receive, send)

        seen = 0

        async def limited():  # Content-Length 없이 chunked로 오는 본문도 센다
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > MAX_BODY_BYTES:
                raise HTTPException(413, "body larger than 10MB")  # FastAPI가 본문 파싱 중 HTTPException은 그대로 올린다
            return message

        await self.app(scope, limited, send)


class SelectRequest(BaseModel):
    candidate_id: str
    reading: AdReading | None = None  # 직전 응답의 reading을 메인이 그대로 돌려준다(카드를 ML 응답으로 만들 때 필요)


class RejectRequest(BaseModel):
    reading: AdReading  # 직전 응답의 reading
    rejected_ids: list[str] = Field(min_length=1, max_length=20)  # 지금까지 'いいえ'라고 한 후보 id 전부


def create_app(service: ClinicService | None = None, token: str | None = None) -> FastAPI:
    """service가 없으면 시작할 때 ClinicService.from_env()로 만든다. token이 None이면 CLINIC_API_TOKEN, 빈 값이면 인증 끔."""
    token = os.environ.get("CLINIC_API_TOKEN", "") if token is None else token

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service or ClinicService.from_env()
        if not token:
            log.warning("CLINIC_API_TOKEN 없음: 인증 없이 동작 (로컬 개발용)")
        yield

    def svc(request: Request) -> ClinicService:
        return request.app.state.service

    Svc = Annotated[ClinicService, Depends(svc)]
    v1 = APIRouter(prefix="/v1/clinic")  # 인증·본문 크기는 Guard가 본문을 읽기 전에 처리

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
        """'はい' 또는 지점 버튼 → 번역된 확인 카드."""
        return await service.select(body.candidate_id, body.reading, lang)

    @v1.post("/reject")
    async def reject(service: Svc, body: RejectRequest, lang: Lang = "ja") -> ClinicResult:
        """'いいえ' → 거절한 곳을 빼고 다시 판정(다음 한 곳을 묻거나, 지점 고르기, 또는 확인하지 못함)."""
        return await service.reject(body.reading, body.rejected_ids, lang)

    app = FastAPI(title="DigiMan clinic", version="1.0.0", lifespan=lifespan)
    app.include_router(v1)
    app.add_middleware(Guard, expected=f"Bearer {token}".encode() if token else None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
