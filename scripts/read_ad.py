"""광고 이미지에서 글자 인식만 돌려 본다. 사용법:

    uv run --env-file .env python scripts/read_ad.py IMAGE [IMAGE ...] [--timeout 10]
"""

import argparse
import time
from pathlib import Path

from kurinikku.evaluation import MIME
from kurinikku.reader import OpenAICompatAdReader


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+", type=Path)
    ap.add_argument("--timeout", type=float, default=10.0, help="초. 서비스 예산은 3초")
    args = ap.parse_args()
    reader = OpenAICompatAdReader.from_env(timeout=args.timeout)
    for path in args.images:
        start = time.perf_counter()
        try:
            reading = reader.read(path.read_bytes(), MIME.get(path.suffix.lower(), "image/jpeg"))
            result = reading.model_dump_json(exclude={"ad_text"})
        except Exception as e:  # 테스트 스크립트: 실패도 결과로 보여 준다
            result = f"ERROR {type(e).__name__}: {e}"
        print(f"{path.name}\t{int((time.perf_counter() - start) * 1000)}ms\t{result}")


if __name__ == "__main__":
    main()
