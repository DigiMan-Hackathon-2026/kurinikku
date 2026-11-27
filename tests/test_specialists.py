from clinic.card import confirmed_card
from fakes import record


def test_specialists_hidden_when_absent():
    assert len(confirmed_card(record()).facts) == 2


def test_only_departments_with_specialists_are_shown():
    card = confirmed_card(record(specialists={"피부과": 2, "내과": 0}))
    assert card.facts[1].value == "피부과 2名" and card.facts[1].source


def test_all_zero_specialists_hides_item():
    assert len(confirmed_card(record(specialists={"내과": 0})).facts) == 2
