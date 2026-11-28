"""광고 글자 인식 (TRD 7장 read_clinic_ad). 엔진은 인터페이스 뒤에 두고 기본은 Gemini VLM."""

import os
from typing import Protocol

from kurinikku.contracts import AdReading


class ClinicAdReader(Protocol):
    def read(self, image: bytes, mime_type: str) -> AdReading: ...


PROMPT = """This is a screenshot of a clinic advertisement or booking page aimed at Japanese visitors to Seoul.
Extract exactly what is written; do not guess or translate (only name_ko and region_ko are Korean renderings).
- clinic_name: the clinic's name as written (Japanese, English or Korean). null if no clinic name is visible.
- name_ko: the clinic's name in Korean Hangul as it would appear on its Korean signboard (e.g. JK整形外科 -> 제이케이성형외과). null if clinic_name is null.
- region_hint: area/district written in the ad (e.g. 江南, 明洞, 강남구), else null.
- region_ko: region_hint in Korean Hangul (e.g. 江南 -> 강남), else null.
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


JSON_HINT = (
    "\nReply with one JSON object only, keys: clinic_name, name_ko, region_hint, region_ko, station_hint, treatment, ad_text"
    " (strings, or null when not visible)."
)


def _post_json(url: str, headers: dict, body: dict, timeout: float) -> dict:
    import json
    import urllib.request

    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def message_text(res: dict) -> str:
    """Chat Completions 응답의 본문. 일부 모델은 json_object여도 코드 펜스로 감싼다."""
    text = res["choices"][0]["message"]["content"].strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return text


class OpenAICompatAdReader:
    """OpenAI 호환 Chat Completions(OpenRouter 등)로 부르는 VLM 인식기. 모델 비교(TRD 열린 질문 1)용."""

    def __init__(self, api_key: str, model: str, base_url: str = "https://openrouter.ai/api/v1", timeout: float = TIMEOUT_MS / 1000, post=_post_json):
        self._api_key, self._model, self._base_url, self._timeout, self._post = api_key, model, base_url.rstrip("/"), timeout, post

    @classmethod
    def from_env(cls, timeout: float = TIMEOUT_MS / 1000) -> "OpenAICompatAdReader":
        missing = [k for k in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL") if not os.environ.get(k)]
        if missing:
            raise RuntimeError(f"환경 변수 없음: {', '.join(missing)}")
        base = os.environ.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1"
        return cls(os.environ["OPENROUTER_API_KEY"], os.environ["OPENROUTER_MODEL"], base, timeout)

    def read(self, image: bytes, mime_type: str) -> AdReading:
        import base64

        data_url = f"data:{mime_type};base64,{base64.b64encode(image).decode()}"
        body = {
            "model": self._model,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT + JSON_HINT},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]}],
        }
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        res = self._post(f"{self._base_url}/chat/completions", headers, body, self._timeout)
        reading = AdReading.model_validate_json(message_text(res))
        if reading.clinic_name is not None and not reading.clinic_name.strip():
            reading.clinic_name = None
        return reading
