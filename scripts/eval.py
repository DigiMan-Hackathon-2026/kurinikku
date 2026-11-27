"""실물 광고 eval. 사용법:

    uv run python scripts/eval.py MANIFEST.csv --ml-factory pkg.module:make_client [--out eval/result.json]

--ml-factory는 MlClient를 돌려주는 함수 (ml 저장소 배포 전에는 없음). 인식기는 Gemini(GEMINI_MODEL·GEMINI_API_KEY).
"""

import argparse
import importlib
import json
from pathlib import Path

from clinic.evaluation import as_json, evaluate, load_manifest
from clinic.reader import GeminiAdReader
from clinic.service import ClinicService


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--ml-factory", required=True, help="module:function, MlClient를 돌려줌")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    module, func = args.ml_factory.split(":")
    ml = getattr(importlib.import_module(module), func)()
    summary, outcomes = evaluate(ClinicService(GeminiAdReader.from_env(), ml), load_manifest(args.manifest))
    report = json.dumps(as_json(summary, outcomes), ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
