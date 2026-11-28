import pytest

from kurinikku.contracts import ClinicStatus
from kurinikku.gate import MAX_BRANCHES, gate
from fakes import match


@pytest.mark.parametrize(
    ("top", "status"),
    [
        (0.93, ClinicStatus.CONFIRMED),
        (0.9299, ClinicStatus.VERIFY),
        (0.5, ClinicStatus.VERIFY),
        (0.4999, ClinicStatus.NOT_FOUND),
    ],
)
def test_fallback_threshold_boundaries(top, status):
    assert gate(match(top))[0] is status


def test_confirmed_returns_only_top():
    status, picked = gate(match(0.97, 0.6))
    assert status is ClinicStatus.CONFIRMED and [c.p for c in picked] == [0.97]


def test_verify_returns_remaining_candidates_in_order():
    status, picked = gate(match(0.1, 0.7, 0.3))
    assert status is ClinicStatus.VERIFY and [c.p for c in picked] == [0.7, 0.3, 0.1]


def test_rejected_ones_are_removed_and_never_confirmed():
    status, picked = gate(match(0.97, 0.6), rejected={"C1"})
    assert status is ClinicStatus.VERIFY and [c.id for c in picked] == ["C2"]
    assert gate(match(0.97, 0.4), rejected={"C1"})[0] is ClinicStatus.NOT_FOUND  # 폴백: 남은 1위가 후보 기준 미만


@pytest.mark.parametrize(
    ("verdict", "status"),
    [("confirm", ClinicStatus.CONFIRMED), ("candidates", ClinicStatus.VERIFY), ("brand_confirm", ClinicStatus.CANDIDATES), ("ask", ClinicStatus.NOT_FOUND)],
)
def test_model_verdict_decides_regardless_of_p(verdict, status):
    assert gate(match(0.3, verdict=verdict))[0] is status


def test_model_keeps_asking_after_rejection_and_keeps_its_order():
    status, picked = gate(match(0.9, 0.1, 0.8, verdict="candidates"), rejected={"C1"})
    assert status is ClinicStatus.VERIFY and [c.id for c in picked] == ["C2", "C3"]
    assert gate(match(0.9, verdict="candidates"), rejected={"C1"})[0] is ClinicStatus.NOT_FOUND


def test_brand_confirm_offers_up_to_12_branches():
    status, picked = gate(match(*[0.9] * 14, verdict="brand_confirm"))
    assert status is ClinicStatus.CANDIDATES and len(picked) == MAX_BRANCHES


def test_no_candidates_is_not_found():
    assert gate(match()) == (ClinicStatus.NOT_FOUND, [])


def test_threshold_comes_from_ml():
    assert gate(match(0.9, confirm=0.85))[0] is ClinicStatus.CONFIRMED
