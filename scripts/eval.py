"""실물 광고 eval. 사용법:

    uv run --env-file .env python scripts/eval.py MANIFEST.csv [--ml-factory pkg.module:make_client] [--out eval/result.json]

설정은 ClinicService.from_env와 같다. --ml-factory를 빼면 SQLite 폴백(CLINIC_DB, 기본 data/clinics.db)을 쓴다.
"""

import argparse
import json
import os
from pathlib import Path

from kurinikku.evaluation import as_json, evaluate, load_manifest
from kurinikku.service import ClinicService


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--ml-factory", help="module:function, MlClient를 돌려줌. 없으면 SQLite 폴백")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    if args.ml_factory:
        os.environ["CLINIC_ML_FACTORY"] = args.ml_factory
    summary, outcomes = evaluate(ClinicService.from_env(), load_manifest(args.manifest))
    report = json.dumps(as_json(summary, outcomes), ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
