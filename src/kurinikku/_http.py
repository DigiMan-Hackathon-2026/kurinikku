"""OpenRouter·ML 서버 호출에 같이 쓰는 표준 라이브러리 HTTP 도우미."""

import json
import re
import urllib.request


def post_json(url: str, headers: dict, body: dict, timeout: float) -> dict:
    # ponytail: timeout은 소켓 연산마다 걸린다(전체 마감 아님). 전체 마감이 필요하면 호출 쪽에서 감싼다
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def message_text(res: dict) -> str:
    """Chat Completions 응답의 본문. 일부 모델은 json_object여도 코드 펜스로 감싼다(한 줄 펜스 포함)."""
    text = res["choices"][0]["message"]["content"].strip()
    return re.sub(r"^```\w*\s*|\s*```$", "", text)
