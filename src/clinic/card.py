"""ClinicResult 조립용 카드 내용 (PRD 6장 클리닉 카드). 전문의 수는 보강(enrich) 활성화 전까지 넣지 않는다."""

from clinic import templates_ja as ja
from clinic._ml_contract import ClinicRecord, MatchCandidate
from clinic.contracts import Candidate, ClinicCard, Fact


def confirmed_card(r: ClinicRecord) -> ClinicCard:
    opened = "・".join([r.name, r.district, r.kind, *r.departments])
    if r.opened_on:
        opened += f"（{ja.OPENED_ON} {r.opened_on:%Y-%m-%d}）"
    registered = ja.REGISTERED_YES if r.is_registered else ja.REGISTERED_UNKNOWN
    return ClinicCard(
        title=r.name,
        facts=[
            Fact(label=ja.FACT_OPENED, value=opened, source=ja.SOURCE_OPENED),
            Fact(label=ja.FACT_REGISTERED, value=registered, source=ja.SOURCE_REGISTERED),
        ],
        unconfirmed=ja.UNCONFIRMED,
        next_hint=ja.NEXT_HINT,
        footer=ja.FOOTER,
        ref_date=r.ref_date,
    )


def not_found_card() -> ClinicCard:
    return ClinicCard(
        title=ja.TITLE_NOT_FOUND,
        facts=[],
        unconfirmed=ja.UNCONFIRMED,
        next_hint=ja.NEXT_HINT,
        footer=ja.FOOTER,
        ref_date=None,
    )


def candidate_buttons(picked: list[MatchCandidate]) -> list[Candidate]:
    return [Candidate(id=c.id, label=f"{c.record.name}・{c.record.district}") for c in picked]
