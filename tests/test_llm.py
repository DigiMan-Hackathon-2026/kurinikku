import json

import pytest

from kurinikku.contracts import AdReading
from kurinikku.llm import OpenAICompatLlm
from fakes import match


def llm(reply):
    sent = {}

    def post(url, headers, body, timeout):
        sent.update(url=url, prompt=body["messages"][0]["content"])
        return {"choices": [{"message": {"content": reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)}}]}

    return OpenAICompatLlm("k", "m", post=post), sent


def test_rerank_sends_candidates_and_returns_ids():
    client, sent = llm({"order": ["C2", "C1"]})
    assert client.rerank(AdReading(clinic_name="JK"), match(0.9, 0.8).candidates) == ["C2", "C1"]
    assert '"C2"' in sent["prompt"] and "JK" in sent["prompt"]


def test_translate_returns_object_and_to_korean_drops_blanks():
    client, _ = llm('```json\n{"name": "ジェイケイ形成外科"}\n```')
    assert client.translate({"name": "제이케이성형외과의원"}, "ja") == {"name": "ジェイケイ形成外科"}
    client, _ = llm({"name_ko": "제이케이성형외과", "region_ko": " "})
    assert client.to_korean("JK整形外科", None) == ("제이케이성형외과", None)


def test_non_object_reply_raises_so_service_skips_the_step():
    client, _ = llm("[1, 2]")
    with pytest.raises(ValueError):
        client.translate({"name": "x"}, "ja")


def test_from_env_or_none_without_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert OpenAICompatLlm.from_env_or_none() is None
