"""판정 (decision.md D25, D29). ML 응답의 card 값대로 나누고, card가 없으면(SQLite 폴백) 1위 확률로 정한다.

| ML card     | 응답                                            |
|-------------|-------------------------------------------------|
| 확인        | confirmed: 1위로 안심 정보 카드                 |
| 브랜드 확인 | candidates: 지점 버튼(최대 12개) "어느 지점인가요?" |
| 후보        | candidates: 앞 3개 버튼                          |
| 되묻기      | maybe(확률 0.3 이상) 있으면 candidates: 「もしかして」 버튼 3개, 없으면 not_found |
"""

from kurinikku._ml_contract import MatchCandidate, MatchResult
from kurinikku.contracts import ClinicStatus

MAX_CANDIDATES = 3
MAX_BRANCHES = 12  # 브랜드 확인의 지점 버튼. LINE Quick Reply 한도 13개 중 하나는 메인 몫으로 남긴다


def gate(match: MatchResult) -> tuple[ClinicStatus, list[MatchCandidate]]:
    if match.verdict is None:
        ranked = sorted(match.candidates, key=lambda c: c.p, reverse=True)
        found = bool(ranked) and ranked[0].p >= match.thresholds.candidate
        confirm = found and ranked[0].p >= match.thresholds.confirm
    else:
        ranked = list(match.candidates)  # 모델 순서 유지
        found = bool(ranked)  # 되묻기는 ml_http가 maybe 행만 넣는다(ML v1.2.1). 비어 있으면 not_found
        confirm = found and match.verdict == "confirm"
    if not found:
        return ClinicStatus.NOT_FOUND, []
    if match.verdict == "brand_confirm":
        return ClinicStatus.CANDIDATES, ranked[:MAX_BRANCHES]
    if confirm:
        return ClinicStatus.CONFIRMED, ranked[:1]
    return ClinicStatus.CANDIDATES, ranked
