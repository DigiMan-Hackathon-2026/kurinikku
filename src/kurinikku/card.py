"""ClinicResult 조립용 카드 내용 (PRD 6장 클리닉 카드). 판정 문구 없이 공식 자료의 사실만 넣는다."""

from datetime import date

from kurinikku import templates_ja as ja
from kurinikku._ml_contract import ClinicRecord, MatchCandidate
from kurinikku.contracts import Candidate, ClinicCard, Fact

LABEL_MAX = 20  # LINE Quick Reply 라벨 길이 제한
# 클리닉 범위가 이 두 과로 정해지므로 항상 먼저, 0명도 보여 준다. 시술이 두 과에 겹쳐 광고로 한쪽을 고르지 않는다.
FOCUS = ("피부과", "성형외과")


def dept_ja(dept: str) -> str:
    return ja.DEPARTMENTS.get(dept, dept)


def opening_period(opened_on: date, today: date) -> str:
    months = (today.year - opened_on.year) * 12 + today.month - opened_on.month - (today.day < opened_on.day)
    if months < 1:
        return ja.OPENED_UNDER_MONTH
    if months < 12:
        return ja.OPENED_MONTHS.format(n=months)
    return ja.OPENED_YEARS.format(n=months // 12 + 1)


def specialists_value(specialists: dict[str, int]) -> str | None:
    """피부과·성형외과는 0명이어도 먼저, 나머지는 전문의가 있는 과목만. 과목 정보가 없으면 None."""
    if not specialists:
        return None
    parts = [ja.FIELD_SPECIALIST.format(dept=dept_ja(d), n=specialists.get(d, 0)) for d in FOCUS]
    parts += [f"{dept_ja(d)} {n}{ja.PERSON_UNIT}" for d, n in specialists.items() if n > 0 and d not in FOCUS]
    return "、".join(parts)


TRANSLATED = ("name", "address")  # LLM 번역 대상 가변값. 고정 문구는 templates_ja


def with_translation(ko: str, translated: str | None) -> str:
    """공식 한국어 원문은 간판·택시용으로 항상 남기고 번역을 덧붙인다."""
    return f"{ko}／{translated}" if translated and translated != ko else ko


def confirmed_card(r: ClinicRecord, ad_name: str | None = None, today: date | None = None, translated: dict[str, str] | None = None) -> ClinicCard:
    """안심 정보 여섯 가지를 항상 같은 순서로: 이름, 주소, 진료과목, 전문의 수, 유치기관 등록, 개설일.

    자료가 없으면 줄을 빼지 않고 '공식 자료에 없음'으로 보여 준다. 무엇을 확인하지 못했는지도 정보이기 때문.
    """
    t = translated or {}
    name = with_translation(r.name, t.get("name"))
    opened = f"{r.opened_on:%Y-%m-%d}（{opening_period(r.opened_on, today or date.today())}）" if r.opened_on else ja.NO_INFO
    facts = [
        Fact(label=ja.FACT_NAME, value=f"{ja.AD_LABEL}：{ad_name} → {ja.OFFICIAL_LABEL}：{name}" if ad_name else name, source=ja.SOURCE_NAME),
        Fact(label=ja.FACT_ADDRESS, value=with_translation(r.address, t.get("address")), source=ja.SOURCE_HOSPITAL),
        Fact(label=ja.FACT_DEPARTMENTS, value="、".join(dept_ja(d) for d in r.departments) or ja.NO_INFO, source=ja.SOURCE_DEPARTMENTS),
        Fact(label=ja.FACT_SPECIALISTS, value=specialists_value(r.specialists) or ja.NO_INFO, source=ja.SOURCE_DEPARTMENTS),
        Fact(label=ja.FACT_REGISTERED, value=ja.REGISTERED_YES if r.is_registered else ja.REGISTERED_UNKNOWN, source=ja.SOURCE_REGISTERED),
        Fact(label=ja.FACT_OPENED, value=opened, source=ja.SOURCE_HOSPITAL),
    ]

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


def road(address: str) -> str:
    """'서울특별시 강남구 도산대로 118, 3층' → '도산대로 118'. 구 다음 두 토큰."""
    tokens = address.replace(",", " ").split()
    i = next((k for k, t in enumerate(tokens) if t.endswith("구")), -1)
    return " ".join(tokens[i + 1 : i + 3]) or address


def fit(name: str, where: str) -> str:
    label = f"{name}・{where}"
    if len(label) <= LABEL_MAX:
        return label
    keep = max(LABEL_MAX - len(where) - 2, 1)
    return f"{name[:keep]}…・{where}"[:LABEL_MAX]


def candidate_buttons(picked: list[MatchCandidate]) -> list[Candidate]:
    """같은 이름 지점은 동으로 구분하고, 동까지 같으면 도로명 주소로 구분한다."""
    by_dong = [(c.record.name, c.record.dong) for c in picked]
    return [
        Candidate(
            id=c.id,
            # 동이 없거나(ML 명단에만 있는 곳) 겹치면 도로명으로 구분
            label=fit(c.record.name, c.record.dong if c.record.dong and by_dong.count(key) == 1 else road(c.record.address)),
            address=c.record.address,
        )
        for c, key in zip(picked, by_dong)
    ]
