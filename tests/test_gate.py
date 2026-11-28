import pytest

from kurinikku.contracts import ClinicStatus
from kurinikku.gate import gate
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
def test_threshold_boundaries(top, status):
    assert gate(match(top))[0] is status


def test_confirmed_returns_only_top():
    status, picked = gate(match(0.97, 0.6))
    assert status is ClinicStatus.CONFIRMED and [c.p for c in picked] == [0.97]


def test_candidates_are_top_three_regardless_of_p():
    status, picked = gate(match(0.1, 0.7, 0.3, 0.2))
    assert status is ClinicStatus.CANDIDATES
    assert [c.p for c in picked] == [0.7, 0.3, 0.2]


def test_no_candidates_is_not_found():
    assert gate(match()) == (ClinicStatus.NOT_FOUND, [])


def test_threshold_comes_from_ml():
    assert gate(match(0.9, confirm=0.85))[0] is ClinicStatus.CONFIRMED
