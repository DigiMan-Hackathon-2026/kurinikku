"""광고 글자 인식 (TRD 7장 read_clinic_ad). 엔진은 인터페이스 뒤에 두고 기본은 Gemini VLM."""

import os
from typing import Protocol

from pydantic import BaseModel


class AdReading(BaseModel):
    clinic_name: str | None  # 광고에 적힌 그대로. 못 읽으면 None → READ_FAILED
    region_hint: str | None = None  # 동네·구 (예: 江南)
    station_hint: str | None = None  # 역 이름
    treatment: str | None = None
    ad_text: str = ""


class ClinicAdReader(Protocol):
    def read(self, image: bytes, mime_type: str) -> AdReading: ...


PROMPT = """This is a screenshot of a clinic advertisement or booking page aimed at Japanese visitors to Seoul.
Extract exactly what is written; do not guess or translate.
- clinic_name: the clinic's name as written (Japanese, English or Korean). null if no clinic name is visible.
- region_hint: area/district written in the ad (e.g. 江南, 明洞, 강남구), else null.
- station_hint: nearest station written in the ad, else null.
- treatment: advertised treatment, else null.
- ad_text: all visible text."""

TIMEOUT_MS = 3000  # TRD 9장: 글자 인식 예산 3초


class GeminiAdReader:
    def __init__(self, client, model: str):
        self._client = client
        self._model = model

    @classmethod
    def from_env(cls) -> "GeminiAdReader":
        from google import genai
        from google.genai import types

        missing = [k for k in ("GEMINI_API_KEY", "GEMINI_MODEL") if not os.environ.get(k)]
        if missing:
            raise RuntimeError(f"환경 변수 없음: {', '.join(missing)}")
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=TIMEOUT_MS))
        return cls(client, os.environ["GEMINI_MODEL"])

    def read(self, image: bytes, mime_type: str) -> AdReading:
        from google.genai import types

        response = self._client.models.generate_content(
            model=self._model,
            contents=[types.Part.from_bytes(data=image, mime_type=mime_type), PROMPT],
            config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=AdReading),
        )
        reading = AdReading.model_validate_json(response.text)
        if reading.clinic_name is not None and not reading.clinic_name.strip():
            reading.clinic_name = None
        return reading
