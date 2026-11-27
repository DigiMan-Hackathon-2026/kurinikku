"""3분기 판정 (TRD 4장 확률 3분기 기준). 기준값은 ml이 MatchResult에 담아 준다."""

from clinic._ml_contract import MatchCandidate, MatchResult
from clinic.contracts import ClinicStatus

MAX_CANDIDATES = 3


def gate(match: MatchResult) -> tuple[ClinicStatus, list[MatchCandidate]]:
    """1위 확률로 상태를 정한다. 확인이면 1위만, 후보면 p와 무관하게 상위 3개를 돌려준다."""
    ranked = sorted(match.candidates, key=lambda c: c.p, reverse=True)
    if not ranked or ranked[0].p < match.thresholds.candidate:
        return ClinicStatus.NOT_FOUND, []
    if ranked[0].p >= match.thresholds.confirm:
        return ClinicStatus.CONFIRMED, ranked[:1]
    return ClinicStatus.CANDIDATES, ranked[:MAX_CANDIDATES]
