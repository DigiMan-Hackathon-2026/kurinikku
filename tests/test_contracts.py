import pytest
from pydantic import ValidationError

from kurinikku._ml_contract import MatchCandidate, MlClient
from kurinikku.contracts import ClinicResult, ClinicStatus
from fakes import FakeMl, match, record


def test_probability_must_be_in_unit_range():
    with pytest.raises(ValidationError):
        MatchCandidate(id="C1", p=1.2, record=record())


def test_result_round_trips_as_json():
    r = ClinicResult(status=ClinicStatus.CONFIRMED, clinic=record())
    assert ClinicResult.model_validate_json(r.model_dump_json()) == r


def test_fake_ml_satisfies_client_shape():
    ml: MlClient = FakeMl(match(0.95))
    assert ml.match_clinic("x", None, None).candidates[0].p == 0.95
