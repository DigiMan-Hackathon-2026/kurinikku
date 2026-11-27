from types import SimpleNamespace

import pytest

from clinic.reader import GeminiAdReader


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
