"""chikumyeon-matching ML 서버를 부르는 MlClient (docs/integration_plan.md 9장, decision.md D21).

ML card 값을 그대로 넘긴다(D25). '되묻기'는 maybe(확률 0.3 이상, 후보 3개)만 후보로 넘긴다(D29). SQLite 폴백은 ML 서버가 실패할 때만 쓴다.
ML은 원문을 받으므로 한글화(LLM)는 폴백으로 갈 때만 한다(D28).
카드는 ML 응답만으로 만든다(D23·D24). 진료과목은 ML의 주 과목 하나만 쓴다.
SQLite 명단(2026-09)은 폴백과 id 조회(get_clinic)에만 쓴다.
ML 서버 API: POST {url}/clinic {"text", "area_hint", "top_k"} (chikumyeon-matching examples/server.py).
"""

import logging
import re
from datetime import date

from kurinikku._ml_contract import ClinicRecord, MatchCandidate, MatchResult, Thresholds
from kurinikku.fallback import BELOW_CONFIRM, SqliteMl
from kurinikku._http import post_json

log = logging.getLogger(__name__)

TIMEOUT_S = 3.0  # CLINIC_ML_TIMEOUT. 모델은 한 건 약 0.1초
TOP_K = 20
VERDICTS = {"confirm", "brand_confirm", "candidates", "ask"}
THRESHOLDS = Thresholds(confirm=0.93)  # 모델 card.json. 판정은 verdict가 하므로 기록용
MODEL_VERSION = "chikumyeon-matching@v1.2.1"
ML_REF_DATE = date(2025, 12, 31)  # ML 명단 기준일. 카드에 이 날짜로 표시
REGISTERED = {"등록": True, "미등록": False}  # '확인필요' 등은 None (카드는 '확인하지 못함')


class HttpMlClient:
    def __init__(self, url: str, index: SqliteMl, timeout: float = TIMEOUT_S, post=post_json, koreanizer=None):
        self._url, self._index, self._timeout, self._post = url.rstrip("/"), index, timeout, post
        self._koreanizer = koreanizer  # service.NameKoreanizer. 없으면 폴백도 원문으로만 찾는다

    def match_clinic(
        self, name: str, region: str | None, station: str | None, name_ko: str | None = None, region_ko: str | None = None
    ) -> MatchResult:
        try:
            body = {"text": name, "area_hint": region or "", "top_k": TOP_K}  # 모델은 원문(일본어 그대로)을 받는다
            result = self._to_match(self._post(f"{self._url}/clinic", {"Content-Type": "application/json"}, body, self._timeout))
        except Exception:
            # ML README 권고: 받은 글자는 로그에 남기지 않는다. 예외 종류만 남긴다.
            log.warning("ML 서버 실패, SQLite 폴백으로 판정", exc_info=True)
            return self._fallback(name, region, station, name_ko, region_ko)
        return result

    def _fallback(self, name, region, station, name_ko, region_ko) -> MatchResult:
        guessed = False
        if name_ko is None and self._koreanizer is not None:
            try:
                name_ko, ko_region = self._koreanizer.to_korean(name, region)
                region_ko, guessed = region_ko or ko_region, bool(name_ko)
            except Exception:
                log.warning("폴백 한글화 실패, 원문으로 검색", exc_info=True)
        result = self._index.match_clinic(name, region, station, name_ko, region_ko)
        if guessed:  # LLM이 지어낸 한글 이름이 우연히 다른 기관 이름과 같을 수 있다. 확인하지 않고 후보로 묻는다
            capped = [c.model_copy(update={"p": min(c.p, BELOW_CONFIRM)}) for c in result.candidates]
            result = result.model_copy(update={"candidates": capped})
        return result

    def get_clinic(self, clinic_id: str) -> ClinicRecord | None:
        # ML 서버에는 id 조회가 없다. service.select는 reading으로 다시 찾아 ML 행을 쓰고, 그게 안 될 때만 여기(우리 명단)로 온다.
        return self._index.get_clinic(clinic_id)

    def _to_match(self, res: dict) -> MatchResult:
        verdict = res["card_code"]
        if verdict not in VERDICTS:
            raise ValueError(f"모르는 판정: {verdict}")
        # 되묻기의 candidates는 확률이 낮은 검색 결과라 쓰지 않는다. ML이 고른 maybe만(없으면 빈 목록 → not_found)
        rows = {"brand_confirm": res.get("branches"), "ask": res.get("maybe")}.get(verdict, res.get("candidates"))
        prob = min(max(float(res["prob"]), 0.0), 1.0)
        candidates = []
        for i, row in enumerate(rows or []):
            try:
                # 보정된 확률은 1등뿐. 나머지는 원점수를 1등 확률 이하로 묶어 넣는다(순서는 모델 순서를 그대로 쓴다)
                p = prob if i == 0 else min(prob, max(float(row.get("score") or 0), 0.0))
                candidates.append(MatchCandidate(id=row["ykiho"], p=p, record=self._record(row)))
            except Exception:
                # 행 하나 때문에 판정 전체를 버리고 폴백(확인할 수 있음)으로 가지 않는다. 그 행만 버린다
                log.warning("ML 응답의 %d번째 행이 형식에 맞지 않아 버림", i, exc_info=True)
                if i == 0 and verdict == "confirm":
                    verdict = "candidates"  # 확인된 1등이 빠졌다. 2등을 확인으로 올리지 않는다
        return MatchResult(candidates=candidates, match_source="model", thresholds=THRESHOLDS, model_version=MODEL_VERSION, verdict=verdict)

    @staticmethod
    def _record(row: dict) -> ClinicRecord:
        if not (isinstance(row.get("ykiho"), str) and row["ykiho"] and isinstance(row.get("name"), str) and row["name"].strip()):
            raise ValueError("ykiho·name 없음")
        return ClinicRecord(
            id=row["ykiho"],
            name=row["name"],
            district=row.get("sigungu") or "",
            dong="",
            address=row.get("address") or "",
            kind="의원",  # ML 명단은 의원만 담는다
            departments=[d for d in [row.get("departments")] if d],  # ML의 주 과목 하나
            opened_on=_date(row.get("opened")),
            is_registered=REGISTERED.get(row.get("foreign_patient_registered") or ""),
            ref_date=ML_REF_DATE,
        )


def _date(value) -> date | None:
    """'YYYY-MM-DD'만 날짜로 받는다. 다른 형식·없는 날짜는 None(카드는 '정보 없음')."""
    if not (isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
