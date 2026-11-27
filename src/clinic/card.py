"""ClinicResult 조립용 카드 내용 (PRD 6장 클리닉 카드). 전문의 수는 record에 있을 때만 넣는다."""

from clinic import templates_ja as ja
from clinic._ml_contract import ClinicRecord, MatchCandidate
from clinic.contracts import Candidate, ClinicCard, Fact


def confirmed_card(r: ClinicRecord) -> ClinicCard:
    opened = "・".join([r.name, r.district, r.kind, *r.departments])
    if r.opened_on:
        opened += f"（{ja.OPENED_ON} {r.opened_on:%Y-%m-%d}）"
    registered = ja.REGISTERED_YES if r.is_registered else ja.REGISTERED_UNKNOWN
    facts = [Fact(label=ja.FACT_OPENED, value=opened, source=ja.SOURCE_OPENED)]
    specialists = {dept: n for dept, n in r.specialists.items() if n > 0}
    if specialists:
        value = "、".join(f"{dept} {n}{ja.PERSON_UNIT}" for dept, n in specialists.items())
        facts.append(Fact(label=ja.FACT_SPECIALISTS, value=value, source=ja.SOURCE_SPECIALISTS))
    facts.append(Fact(label=ja.FACT_REGISTERED, value=registered, source=ja.SOURCE_REGISTERED))
    return ClinicCard(
        title=r.name,
        facts=facts,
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
    return [Candidate(id=c.id, label=f"{c.record.name}・{c.record.district}", address=c.record.address) for c in picked]
