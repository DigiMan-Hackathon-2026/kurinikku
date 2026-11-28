"""ml 폴백용 SQLite 인덱스를 만든다. 사용법:

    uv run python scripts/build_index.py [--data data] [--out data/clinics.db]
"""

import argparse
import time
from pathlib import Path

from kurinikku.fallback import build


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("data/clinics.db"))
    args = ap.parse_args()
    start = time.perf_counter()
    n = build(args.data, args.out)
    print(f"{args.out}: 서울 {n}곳, {time.perf_counter() - start:.1f}s")


if __name__ == "__main__":
    main()
