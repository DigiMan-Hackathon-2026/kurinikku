from datetime import date

import pytest

from clinic import templates_ja as ja
from clinic.ad_field import DERMATOLOGY, PLASTIC_SURGERY
from clinic.card import candidate_buttons, confirmed_card, not_found_card, opening_period, specialists_value
from fakes import match, record

TODAY = date(2026, 11, 27)
# PRD 8장 '쓰지 않는 말'의 일본어 표현
BANNED = ["安全なクリニック", "信頼できる", "外国人診療可能", "日本語対応可", "日本語OK", "違法", "誇大広告", "おすすめ", "推薦", "この薬を飲んで", "代わりに使えます", "同じ薬です", "不一致", "未登録", "注意"]


def all_text(card) -> str:
    return " ".join([card.title, card.next_hint, card.footer, *card.unconfirmed, *(f.label + f.value + (f.source or "") for f in card.facts)])


def labels(card):
    return [f.label for f in card.facts]


@pytest.mark.parametrize(
    "card",
    [
        confirmed_card(record(), "デイビュークリニック", PLASTIC_SURGERY, TODAY),
        confirmed_card(record(is_registered=None, specialists={"피부과": 0}), None, DERMATOLOGY, TODAY),
        not_found_card(),
    ],
)
def test_no_banned_or_signal_words_and_no_blank_fields(card):
    assert not [w for w in BANNED if w in all_text(card)]
    assert all([card.title, card.next_hint, card.footer, card.unconfirmed])
    assert all(f.value for f in card.facts)


def test_ad_name_sits_next_to_official_name_and_address():
    value = confirmed_card(record(), "デイビュークリニック", today=TODAY).facts[0].value
    assert "デイビュークリニック" in value and "데이뷰의원" in value and "도산대로 118" in value


def test_without_ad_name_still_shows_official_name_and_address():
    assert confirmed_card(record(), today=TODAY).facts[0].value.startswith(ja.OFFICIAL_LABEL)


@pytest.mark.parametrize(
    ("opened", "text"),
    [(date(2019, 3, 2), "開院8年目"), (date(2026, 5, 1), "開院6か月"), (date(2026, 11, 20), "開院1か月未満"), (date(2025, 11, 27), "開院2年目")],
)
def test_opening_period(opened, text):
    assert opening_period(opened, TODAY) == text


def test_field_specialists_first_and_zero_is_shown():
    value = specialists_value({"내과": 1, "피부과": 0}, DERMATOLOGY)
    assert value == "皮膚科専門医 0名、内科 1名"


def test_without_field_only_departments_with_specialists():
    assert specialists_value({"내과": 1, "피부과": 0}, None) == "内科 1名"
    assert specialists_value({"피부과": 0}, None) is None
    assert specialists_value({}, DERMATOLOGY) is None


def test_surgery_facility_only_for_plastic_surgery_ads():
    r = record()
    r.surgery_rooms, r.inpatient_beds = 1, 0
    assert ja.FACT_SURGERY in labels(confirmed_card(r, field=PLASTIC_SURGERY, today=TODAY))
    assert ja.FACT_SURGERY not in labels(confirmed_card(r, field=DERMATOLOGY, today=TODAY))
    r.surgery_rooms = None
    assert ja.FACT_SURGERY not in labels(confirmed_card(r, field=PLASTIC_SURGERY, today=TODAY))


@pytest.mark.parametrize("flag", [None, False])
def test_unjoined_or_unlisted_registration_is_not_claimed(flag):
    card = confirmed_card(record(is_registered=flag), today=TODAY)
    assert next(f for f in card.facts if f.label == ja.FACT_REGISTERED).value == ja.REGISTERED_UNKNOWN


def test_japanese_support_is_always_unconfirmed():
    assert "日本語通訳の有無" in confirmed_card(record(), today=TODAY).unconfirmed


def test_candidate_buttons_carry_address():
    assert candidate_buttons(match(0.7).candidates)[0].address
