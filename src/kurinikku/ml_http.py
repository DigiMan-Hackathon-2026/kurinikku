"""chikumyeon-matching ML 서버를 부르는 MlClient (docs/integration_plan.md 9장, decision.md D21).

ML 판정이 1차이고, 서버가 실패하거나 '되묻기'(명단에서 못 찾음)를 내면 SQLite 폴백으로 다시 찾는다.
카드 자료(전문의 수, 동 등)는 ML 응답에 없으므로 ykiho(=암호화요양기호)로 우리 명단(2026-09)에서 채운다.
ML 서버 API: POST {url}/clinic {"text", "area_hint", "top_k"} (chikumyeon-matching examples/server.py).
"""

import logging
from datetime import date

from kurinikku._ml_contract import ClinicRecord, MatchCandidate, MatchResult, Thresholds
from kurinikku.fallback import SqliteMl
from kurinikku.reader import _post_json

log = logging.getLogger(__name__)

TIMEOUT_S = 3.0  # CLINIC_ML_TIMEOUT. 모델은 한 건 약 0.1초
TOP_K = 20
VERDICTS = {"confirm", "brand_confirm", "candidates", "ask"}
THRESHOLDS = Thresholds(confirm=0.955)  # 모델 card.json. 판정은 verdict가 하므로 기록용
MODEL_VERSION = "chikumyeon-matching"
ML_REF_DATE = date(2025, 12, 31)  # ML 명단 기준일. 우리 명단에 없는 곳은 이 날짜로 표시
REGISTERED = {"등록": True, "미등록": False}  # '확인필요' 등은 None (카드는 '확인하지 못함')


class HttpMlClient:
    def __init__(self, url: str, index: SqliteMl, timeout: float = TIMEOUT_S, post=_post_json):
        self._url, self._index, self._timeout, self._post = url.rstrip("/"), index, timeout, post

    def match_clinic(
        self, name: str, region: str | None, station: str | None, name_ko: str | None = None, region_ko: str | None = None
    ) -> MatchResult:
        try:
            body = {"text": name, "area_hint": region or "", "top_k": TOP_K}  # 모델은 원문(일본어 그대로)을 받는다
            result = self._to_match(self._post(f"{self._url}/clinic", {"Content-Type": "application/json"}, body, self._timeout))
        except Exception:
            # ML README 권고: 받은 글자는 로그에 남기지 않는다. 예외 종류만 남긴다.
            log.warning("ML 서버 실패, SQLite 폴백으로 판정", exc_info=True)
            return self._index.match_clinic(name, region, station, name_ko, region_ko)
        if result.verdict == "ask":  # ML 명단(2025-12, 2,640곳)에 없는 곳은 더 큰 명단(2026-09)에서 한 번 더
            return self._index.match_clinic(name, region, station, name_ko, region_ko)
        return result

    def get_clinic(self, clinic_id: str) -> ClinicRecord | None:
        # ponytail: ML 서버에는 id 조회가 없어 우리 명단만 본다. 우리 명단에 없는 ML 후보(약 3%)를 고르면 not_found가 된다.
        return self._index.get_clinic(clinic_id)

    def _to_match(self, res: dict) -> MatchResult:
        verdict = res["card_code"]
        if verdict not in VERDICTS:
            raise ValueError(f"모르는 판정: {verdict}")
        rows = res.get("branches") if verdict == "brand_confirm" else res.get("candidates")
        prob = min(max(float(res["prob"]), 0.0), 1.0)
        candidates = [
            # 보정된 확률은 1등뿐. 나머지는 원점수를 1등 확률 이하로 묶어 넣는다(순서는 모델 순서를 그대로 쓴다)
            MatchCandidate(id=row["ykiho"], p=prob if i == 0 else min(prob, max(float(row.get("score") or 0), 0.0)), record=self._record(row))
            for i, row in enumerate(rows or [])
        ]
        return MatchResult(candidates=candidates, match_source="model", thresholds=THRESHOLDS, model_version=MODEL_VERSION, verdict=verdict)

    def _record(self, row: dict) -> ClinicRecord:
        if record := self._index.get_clinic(row["ykiho"]):
            return record  # 최신 명단(2026-09)의 사실로 카드를 만든다
        opened = row.get("opened") or ""
        return ClinicRecord(
            id=row["ykiho"],
            name=row["name"],
            district=row.get("sigungu") or "",
            dong="",
            address=row.get("address") or "",
            kind="의원",  # ML 명단은 의원만 담는다
            departments=[d for d in [row.get("departments")] if d],
            opened_on=date.fromisoformat(opened) if len(opened) == 10 else None,
            is_registered=REGISTERED.get(row.get("foreign_patient_registered") or ""),
            ref_date=ML_REF_DATE,
        )
