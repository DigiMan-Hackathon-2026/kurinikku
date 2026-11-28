"""3분기 판정 (TRD 4장 확률 3분기 기준). 기준값은 ml이 MatchResult에 담아 준다."""

from kurinikku._ml_contract import MatchCandidate, MatchResult
from kurinikku.contracts import ClinicStatus

MAX_CANDIDATES = 3
MAX_BRANCHES = 12  # 브랜드 확인의 지점 버튼. LINE Quick Reply 한도 13개 중 하나는 메인 몫으로 남긴다


def gate(match: MatchResult, order: list[str] | None = None) -> tuple[ClinicStatus, list[MatchCandidate]]:
    """판정. 모델 판정(verdict)이 있으면 그대로 따르고, 없으면 1위 확률로 정한다.

    확인이면 1위만, 후보면 상위 3개, 브랜드 확인이면 지점 최대 12개를 돌려준다.
    order는 LLM 재정렬 결과(id 순서). 판정을 올리지는 못하고 두 가지만 한다:
    확인인데 LLM 1위가 1위와 다르면 후보로 낮추고, 후보 3곳과 순서를 LLM 순서로 고른다.
    """
    if match.verdict is None:
        ranked = sorted(match.candidates, key=lambda c: c.p, reverse=True)
        found = bool(ranked) and ranked[0].p >= match.thresholds.candidate
        confirm = found and ranked[0].p >= match.thresholds.confirm
    else:
        ranked = list(match.candidates)  # 모델 순서 유지
        found = bool(ranked) and match.verdict != "ask"
        confirm = found and match.verdict == "confirm"
    if not found:
        return ClinicStatus.NOT_FOUND, []
    if match.verdict == "brand_confirm":
        return ClinicStatus.CANDIDATES, ranked[:MAX_BRANCHES]
    by_id = {c.id: c for c in ranked}
    first = [by_id[i] for i in dict.fromkeys(order or []) if i in by_id]  # 입력에 없는 id는 버림
    shown = first + [c for c in ranked if c not in first]  # 빠진 id는 원래 순서로 뒤에
    if confirm and shown[0] is ranked[0]:
        return ClinicStatus.CONFIRMED, ranked[:1]
    return ClinicStatus.CANDIDATES, shown[:MAX_CANDIDATES]
