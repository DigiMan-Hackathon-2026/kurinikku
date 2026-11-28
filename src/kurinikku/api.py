"""Node.js LINE 클라이언트용 HTTP 어댑터 (docs/integration_plan.md 7장). ClinicService 메서드를 1:1로 노출한다.

    uv run --env-file .env uvicorn kurinikku.api:app --host 0.0.0.0 --port 8000

도메인 결과는 항상 200 + ClinicResult(예상 못 한 예외도 status=error). HTTP 오류는 헤더(400)·인증(401)·크기(413)·형식(415)·요청 형식(422)뿐이다.
"""

import hmac
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kurinikku.contracts import AdReading, ClinicResult, ClinicStatus, Lang
from kurinikku.service import ClinicService

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # LINE 이미지 메시지 상한
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_BODY_BYTES = MAX_IMAGE_BYTES + 64 * 1024  # multipart 경계·헤더 여유
MAX_JSON_BYTES = 64 * 1024  # 사진이 아닌 요청(identify-reading, select)은 몇 KB면 충분하다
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
        try:
            length = int(headers.get(b"content-length", b"0") or 0)
        except ValueError:
            return await JSONResponse({"detail": "invalid content-length"}, 400)(scope, receive, send)
        limit = MAX_BODY_BYTES if headers.get(b"content-type", b"").startswith(b"multipart/") else MAX_JSON_BYTES
        if length > limit:
            return await JSONResponse({"detail": f"body larger than {limit} bytes"}, 413)(scope, receive, send)

        seen = 0

        async def limited():  # Content-Length 없이 chunked로 오는 본문도 센다
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise HTTPException(413, f"body larger than {limit} bytes")  # FastAPI가 본문 파싱 중 HTTPException은 그대로 올린다
            return message

        await self.app(scope, limited, send)


class SelectRequest(BaseModel):
    candidate_id: str = Field(max_length=256)  # 암호화요양기호(약 80자)
    reading: AdReading | None = None  # 직전 응답의 reading을 메인이 그대로 돌려준다(카드를 ML 응답으로 만들 때 필요)


def create_app(service: ClinicService | None = None, token: str | None = None) -> FastAPI:
    """service가 없으면 시작할 때 ClinicService.from_env()로 만든다. token이 None이면 CLINIC_API_TOKEN, 빈 값이면 인증 끔."""
    token = os.environ.get("CLINIC_API_TOKEN", "") if token is None else token

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")  # 판정 로그(INFO). 이미 설정돼 있으면 그대로
        app.state.service = service or ClinicService.from_env()
        if not token:
            log.warning("CLINIC_API_TOKEN 없음: 인증 없이 동작 (로컬 개발용)")
        yield

    def svc(request: Request) -> ClinicService:
        return request.app.state.service

    Svc = Annotated[ClinicService, Depends(svc)]
    # 인증·본문 크기는 Guard가 본문을 읽기 전에 처리한다. 그 응답들을 스키마에도 적는다(메인의 타입 생성용)
    errors = {400: {"description": "잘못된 Content-Length"}, 401: {"description": "토큰 없음·불일치 (CLINIC_API_TOKEN 설정 시)"},
              413: {"description": "본문이 너무 큼 (사진 10MB, JSON 64KB)"}}
    v1 = APIRouter(prefix="/v1/clinic", responses=errors)

    @v1.post("/identify-image", responses={415: {"description": "jpeg·png·webp가 아님"}})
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
        """후보·지점 버튼 → 번역된 확인 카드."""
        return await service.select(body.candidate_id, body.reading, lang)

    security = [{"bearer": []}]
    app = FastAPI(title="DigiMan clinic", version="1.0.0", lifespan=lifespan)

    def openapi():  # Guard가 인증하므로 라우트에 Depends가 없다. 스키마에만 Bearer를 적는다
        if not app.openapi_schema:
            from fastapi.openapi.utils import get_openapi

            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            schema.setdefault("components", {})["securitySchemes"] = {"bearer": {"type": "http", "scheme": "bearer"}}
            for path, ops in schema["paths"].items():
                if path not in PUBLIC_PATHS:
                    for op in ops.values():
                        op["security"] = security
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi
    app.include_router(v1)
    app.add_middleware(Guard, expected=f"Bearer {token}".encode() if token else None)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        # 메인은 200 + status만 보고 분기한다(README). 예상 못 한 예외도 그 약속 안에서 돌려준다. 광고 글자가 섞일 수 있어 종류만 남긴다
        log.error("clinic 처리 중 예상 못 한 예외: %s", type(exc).__name__)
        return JSONResponse(ClinicResult(status=ClinicStatus.ERROR).model_dump(mode="json"), 200)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
