"""실물 광고 eval 지표 (clinic_impl_plan 6단계). 매니페스트 CSV: image_path, expected_clinic_id (비우면 '명단에 없음')."""

import asyncio
import csv
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from kurinikku.contracts import ClinicResult, ClinicStatus
from kurinikku.service import ClinicService

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


@dataclass
class Row:
    image_path: Path
    expected: str | None


@dataclass
class Outcome:
    image: str
    expected: str | None
    status: str
    top1: str | None
    ms: int


def load_manifest(path: Path) -> list[Row]:
    with path.open(newline="", encoding="utf-8") as f:
        return [
            Row((path.parent / r["image_path"]).resolve(), r["expected_clinic_id"].strip() or None)
            for r in csv.DictReader(f)
        ]


def top1(r: ClinicResult) -> str | None:
    if r.status is ClinicStatus.CONFIRMED:
        return r.clinic.id
    if r.status in (ClinicStatus.VERIFY, ClinicStatus.CANDIDATES):
        return r.candidates[0].id
    return None


def evaluate(service: ClinicService, rows: list[Row]) -> tuple[dict, list[Outcome]]:
    outcomes = []
    for row in rows:
        start = time.perf_counter()
        result = asyncio.run(service.identify_from_image(row.image_path.read_bytes(), MIME.get(row.image_path.suffix.lower(), "image/jpeg")))
        ms = int((time.perf_counter() - start) * 1000)
        outcomes.append(Outcome(row.image_path.name, row.expected, result.status.value, top1(result), ms))

    listed = [o for o in outcomes if o.expected]
    summary = {
        "n": len(outcomes),
        "top1_correct": sum(o.top1 == o.expected for o in listed),
        "top1_total": len(listed),
        # 목표 0건: 확인으로 냈는데 정답이 아니거나, 명단에 없는 곳을 확인함
        "wrong_confirmed": sum(o.status == ClinicStatus.CONFIRMED and o.top1 != o.expected for o in outcomes),
        "status": dict(Counter(o.status for o in outcomes)),
        "max_ms": max((o.ms for o in outcomes), default=0),
    }
    return summary, outcomes


def as_json(summary: dict, outcomes: list[Outcome]) -> dict:
    return {"summary": summary, "outcomes": [asdict(o) for o in outcomes]}
