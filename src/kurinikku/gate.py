"""판정 (decision.md D23). ML 판정(verdict)이 있으면 그대로 따르고, 없으면(SQLite 폴백) 1위 확률로 정한다."""

from collections.abc import Collection

from kurinikku._ml_contract import MatchCandidate, MatchResult
from kurinikku.contracts import ClinicStatus

MAX_BRANCHES = 12  # 브랜드 확인의 지점 버튼. LINE Quick Reply 한도 13개 중 하나는 메인 몫으로 남긴다


def gate(match: MatchResult, rejected: Collection[str] = ()) -> tuple[ClinicStatus, list[MatchCandidate]]:
    """사용자가 '아니요'라고 한 곳(rejected)을 빼고 판정한다.

    - 확인: 1위 카드를 바로 보여 준다(1위만). 거절이 한 번이라도 있었으면 확인으로 보지 않는다.
    - 후보: 1위가 맞는지 묻는다(VERIFY). 남은 후보 전체를 순서대로 돌려주고, 묻는 것은 맨 앞 한 곳이다.
    - 브랜드 확인: 지점을 고르게 한다(지점 최대 12개).
    - 되묻기 또는 남은 후보 없음: 없음.
    """
    if match.verdict is None:
        ranked = sorted(match.candidates, key=lambda c: c.p, reverse=True)
        ranked = [c for c in ranked if c.id not in rejected]
        found = bool(ranked) and ranked[0].p >= match.thresholds.candidate  # 폴백은 남은 1위도 후보 기준을 넘어야 묻는다
        confirm = found and ranked[0].p >= match.thresholds.confirm
    else:
        ranked = [c for c in match.candidates if c.id not in rejected]  # 모델 순서 유지
        found = bool(ranked) and match.verdict != "ask"  # 보정된 확률은 1위뿐이라 남은 후보는 모델 판정을 따른다
        confirm = found and match.verdict == "confirm"
    if not found:
        return ClinicStatus.NOT_FOUND, []
    if match.verdict == "brand_confirm":
        return ClinicStatus.CANDIDATES, ranked[:MAX_BRANCHES]
    if confirm and not rejected:
        return ClinicStatus.CONFIRMED, ranked[:1]
    return ClinicStatus.VERIFY, ranked
