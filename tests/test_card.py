import pytest

from clinic import templates_ja as ja
from clinic.card import candidate_buttons, confirmed_card, not_found_card
from fakes import match, record

# PRD 8장 '쓰지 않는 말'의 일본어 표현
BANNED = ["安全なクリニック", "信頼できる", "外国人診療可能", "日本語対応可", "日本語OK", "違法", "誇大広告", "おすすめ", "推薦", "この薬を飲んで", "代わりに使えます", "同じ薬です"]


def all_text(card) -> str:
    return " ".join([card.title, card.next_hint, card.footer, *card.unconfirmed, *(f.label + f.value + (f.source or "") for f in card.facts)])


@pytest.mark.parametrize("card", [confirmed_card(record()), confirmed_card(record(is_registered=None)), not_found_card()])
def test_no_banned_words_and_no_blank_fields(card):
    text = all_text(card)
    assert not [w for w in BANNED if w in text]
    assert all([card.title, card.next_hint, card.footer, card.unconfirmed])
    assert all(f.value for f in card.facts)


def test_confirmed_card_has_sources_and_ref_date():
    card = confirmed_card(record())
    assert card.ref_date and all(f.source for f in card.facts)
    assert "2019-03-02" in card.facts[0].value


@pytest.mark.parametrize("flag", [None, False])
def test_unjoined_or_unlisted_registration_is_not_claimed(flag):
    assert confirmed_card(record(is_registered=flag)).facts[1].value == ja.REGISTERED_UNKNOWN


def test_japanese_support_is_always_unconfirmed():
    assert "日本語通訳の有無" in confirmed_card(record()).unconfirmed


def test_candidate_buttons_label_name_and_district():
    assert candidate_buttons(match(0.7).candidates)[0].label == "의원1・강남구"
