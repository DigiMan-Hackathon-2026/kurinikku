from datetime import date

import pytest

from kurinikku import templates_ja as ja
from kurinikku.card import candidate_buttons, confirmed_card, not_found_card, opening_period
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
        confirmed_card(record(), "デイビュークリニック", TODAY),
        confirmed_card(record(is_registered=None), None, TODAY),
        not_found_card(),
    ],
)
def test_no_banned_or_signal_words_and_no_blank_fields(card):
    assert not [w for w in BANNED if w in all_text(card)]
    assert all([card.title, card.next_hint, card.footer, card.unconfirmed])
    assert all(f.value for f in card.facts)


FIVE = [ja.FACT_NAME, ja.FACT_ADDRESS, ja.FACT_DEPARTMENTS, ja.FACT_REGISTERED, ja.FACT_OPENED]


def test_card_always_has_the_five_facts_in_order_without_specialists():
    assert labels(confirmed_card(record(), "デイビュー", TODAY)) == FIVE
    bare = record()
    bare.departments, bare.opened_on = [], None
    card = confirmed_card(bare, None, TODAY)
    assert labels(card) == FIVE
    assert [card.facts[2].value, card.facts[4].value] == [ja.NO_INFO] * 2
    assert "専門医" not in all_text(card)


def test_values_are_name_address_departments_and_opening_date():
    f = confirmed_card(record(), "デイビュークリニック", TODAY, translated={"address": "ソウル 江南区"}).facts
    assert "デイビュークリニック" in f[0].value and "데이뷰의원" in f[0].value
    assert f[1].value == "서울특별시 강남구 도산대로 118／ソウル 江南区"
    assert f[2].value == "皮膚科"
    assert f[4].value == "2019-03-02（開院8年目）"


def test_only_the_main_department_is_shown():
    r = record()
    r.departments = ["성형외과", "피부과"]
    assert confirmed_card(r, today=TODAY).facts[2].value == "形成外科"


def test_without_ad_name_shows_only_the_official_name():
    assert confirmed_card(record(), today=TODAY).facts[0].value == "데이뷰의원"


@pytest.mark.parametrize(
    ("opened", "text"),
    [(date(2019, 3, 2), "開院8年目"), (date(2026, 5, 1), "開院6か月"), (date(2026, 11, 20), "開院1か月未満"), (date(2025, 11, 27), "開院2年目")],
)
def test_opening_period(opened, text):
    assert opening_period(opened, TODAY) == text


@pytest.mark.parametrize("flag", [None, False])
def test_unjoined_or_unlisted_registration_is_not_claimed(flag):
    card = confirmed_card(record(is_registered=flag), today=TODAY)
    assert next(f for f in card.facts if f.label == ja.FACT_REGISTERED).value == ja.REGISTERED_UNKNOWN


def test_japanese_support_is_always_unconfirmed():
    assert "日本語通訳の有無" in confirmed_card(record(), today=TODAY).unconfirmed


def test_candidate_buttons_carry_address():
    assert candidate_buttons(match(0.7).candidates)[0].address


@pytest.mark.parametrize("opened", [date(2027, 1, 1), date(1900, 1, 1)])
def test_future_or_placeholder_opening_date_is_no_info(opened):
    assert confirmed_card(record().model_copy(update={"opened_on": opened}), today=TODAY).facts[4].value == ja.NO_INFO


def test_empty_address_is_no_info():
    assert confirmed_card(record().model_copy(update={"address": " "}), today=TODAY).facts[1].value == ja.NO_INFO


def test_long_button_label_keeps_the_branch_and_fits():
    from kurinikku.card import LABEL_MAX, fit

    label = fit("아주아주아주긴이름의성형외과의원", "도산대로 118")
    assert len(label) <= LABEL_MAX and label.endswith("・도산대로 118") and "…" in label
