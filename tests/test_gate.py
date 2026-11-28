import pytest

from kurinikku.contracts import ClinicStatus
from kurinikku.gate import MAX_BRANCHES, gate
from fakes import match


@pytest.mark.parametrize(
    ("top", "status"),
    [
        (0.93, ClinicStatus.CONFIRMED),
        (0.9299, ClinicStatus.CANDIDATES),
        (0.5, ClinicStatus.CANDIDATES),
        (0.4999, ClinicStatus.NOT_FOUND),
    ],
)
def test_fallback_threshold_boundaries(top, status):
    assert gate(match(top))[0] is status


def test_confirmed_returns_only_top():
    status, picked = gate(match(0.97, 0.6))
    assert status is ClinicStatus.CONFIRMED and [c.p for c in picked] == [0.97]


@pytest.mark.parametrize(
    ("verdict", "status"),
    [("confirm", ClinicStatus.CONFIRMED), ("candidates", ClinicStatus.CANDIDATES), ("brand_confirm", ClinicStatus.CANDIDATES), ("ask", ClinicStatus.CANDIDATES)],  # ask의 행은 maybe
)
def test_model_card_decides_regardless_of_p(verdict, status):
    assert gate(match(0.3, 0.99, verdict=verdict))[0] is status


def test_ask_without_maybe_is_not_found():
    assert gate(match(verdict="ask")) == (ClinicStatus.NOT_FOUND, [])


def test_model_order_is_kept():
    assert [c.id for c in gate(match(0.3, 0.9, verdict="candidates"))[1]] == ["C1", "C2"]


def test_brand_confirm_offers_up_to_12_branches():
    status, picked = gate(match(*[0.9] * 14, verdict="brand_confirm"))
    assert status is ClinicStatus.CANDIDATES and len(picked) == MAX_BRANCHES


def test_no_candidates_is_not_found():
    assert gate(match()) == (ClinicStatus.NOT_FOUND, [])


def test_threshold_comes_from_ml():
    assert gate(match(0.9, confirm=0.85))[0] is ClinicStatus.CONFIRMED
