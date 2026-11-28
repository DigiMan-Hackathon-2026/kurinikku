"""3분기 판정 (TRD 4장 확률 3분기 기준). 기준값은 ml이 MatchResult에 담아 준다."""

from kurinikku._ml_contract import MatchCandidate, MatchResult
from kurinikku.contracts import ClinicStatus

MAX_CANDIDATES = 3


def gate(match: MatchResult, order: list[str] | None = None) -> tuple[ClinicStatus, list[MatchCandidate]]:
    """1위 확률로 상태를 정한다. 확인이면 1위만, 후보면 p와 무관하게 상위 3개를 돌려준다.

    order는 LLM 재정렬 결과(id 순서). 판정은 바꾸지 못하고 두 가지만 한다:
    확인인데 LLM 1위가 점수 1위와 다르면 후보로 낮추고, 후보 3곳과 순서를 LLM 순서로 고른다.
    """
    ranked = sorted(match.candidates, key=lambda c: c.p, reverse=True)
    if not ranked or ranked[0].p < match.thresholds.candidate:
        return ClinicStatus.NOT_FOUND, []
    by_id = {c.id: c for c in ranked}
    first = [by_id[i] for i in dict.fromkeys(order or []) if i in by_id]  # 입력에 없는 id는 버림
    shown = first + [c for c in ranked if c not in first]  # 빠진 id는 점수 순서로 뒤에
    if ranked[0].p >= match.thresholds.confirm and shown[0] is ranked[0]:
        return ClinicStatus.CONFIRMED, ranked[:1]
    return ClinicStatus.CANDIDATES, shown[:MAX_CANDIDATES]
