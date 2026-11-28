from types import SimpleNamespace

import pytest

from kurinikku.reader import GeminiAdReader


class StubModels:
    def __init__(self, text):
        self.text, self.kwargs = text, None

    def generate_content(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(text=self.text)


def reader(text):
    models = StubModels(text)
    return GeminiAdReader(SimpleNamespace(models=models), "test-model"), models


def test_parses_structured_output_and_passes_model():
    r, models = reader('{"clinic_name": "デイビュークリニック", "region_hint": "江南", "ad_text": "..."}')
    reading = r.read(b"img", "image/png")
    assert reading.clinic_name == "デイビュークリニック" and reading.region_hint == "江南"
    assert models.kwargs["model"] == "test-model"


def test_blank_name_becomes_none():
    r, _ = reader('{"clinic_name": "  ", "ad_text": ""}')
    assert r.read(b"img", "image/png").clinic_name is None


def test_from_env_requires_key_and_model(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_MODEL", "m")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        GeminiAdReader.from_env()


def test_gemini_reader_sets_an_18_second_timeout(monkeypatch):
    from google import genai

    received = {}

    def client(**kwargs):
        received.update(kwargs)
        return object()

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    monkeypatch.setattr(genai, "Client", client)

    GeminiAdReader.from_env()

    assert received["http_options"].timeout == 18_000


def test_openai_compat_reader_sends_image_and_parses_fenced_json():
    from kurinikku.reader import OpenAICompatAdReader

    sent = {}

    def post(url, headers, body, timeout):
        sent.update(url=url, auth=headers["Authorization"], body=body)
        return {"choices": [{"message": {"content": '```json\n{"clinic_name": "PLAN;S CLINIC", "region_hint": "明洞"}\n```'}}]}

    r = OpenAICompatAdReader("k", "vendor/model", post=post).read(b"img", "image/png")
    assert r.clinic_name == "PLAN;S CLINIC" and r.region_hint == "明洞"
    assert sent["url"].endswith("/chat/completions") and sent["auth"] == "Bearer k"
    assert sent["body"]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_openai_compat_from_env_requires_key_and_model(monkeypatch):
    from kurinikku.reader import OpenAICompatAdReader

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_MODEL", "m")
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        OpenAICompatAdReader.from_env()


def test_message_text_strips_one_line_and_multi_line_fences():
    from kurinikku._http import message_text

    res = lambda t: {"choices": [{"message": {"content": t}}]}
    assert message_text(res('```json{"a": 1}```')) == '{"a": 1}'
    assert message_text(res('```json\n{"a": 1}\n```')) == '{"a": 1}'
    assert message_text(res('{"a": 1}')) == '{"a": 1}'


def test_long_vlm_fields_are_clipped_not_rejected():
    from kurinikku.reader import parse_reading

    r = parse_reading('{"clinic_name": "デイビュー", "treatment": "' + "あ" * 390 + '", "ad_text": null}')
    assert r.clinic_name == "デイビュー" and len(r.treatment) == 200 and r.ad_text is None
