"""Node.js 타입 생성용 OpenAPI 스키마를 쓴다. 사용법:

    uv run python scripts/export_openapi.py [--out docs/openapi.json]
    npx openapi-typescript docs/openapi.json -o clinic.d.ts   # Node 쪽
"""

import argparse
import json
from pathlib import Path

from kurinikku.api import create_app


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("docs/openapi.json"))
    args = ap.parse_args()
    schema = create_app(token="").openapi()  # 스키마만 뽑으므로 서비스는 만들지 않는다
    args.out.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{args.out}: {len(schema['paths'])} paths")


if __name__ == "__main__":
    main()
