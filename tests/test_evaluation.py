from kurinikku import ClinicService
from kurinikku.evaluation import evaluate, load_manifest
from kurinikku.contracts import AdReading
from fakes import FakeMl, match
from test_service import FakeReader


def manifest(tmp_path, rows):
    for name, _ in rows:
        (tmp_path / name).write_bytes(b"img")
    path = tmp_path / "m.csv"
    path.write_text("image_path,expected_clinic_id\n" + "".join(f"{n},{e}\n" for n, e in rows), encoding="utf-8")
    return path


def svc(*ps):
    return ClinicService(FakeReader(AdReading(clinic_name="x")), FakeMl(match(*ps)))


def test_correct_confirmation_counts_as_top1(tmp_path):
    summary, _ = evaluate(svc(0.97), load_manifest(manifest(tmp_path, [("a.png", "C1")])))
    assert summary["top1_correct"] == 1 and summary["wrong_confirmed"] == 0


def test_wrong_confirmation_is_flagged(tmp_path):
    summary, _ = evaluate(svc(0.97), load_manifest(manifest(tmp_path, [("a.png", "C2")])))
    assert summary["wrong_confirmed"] == 1


def test_unlisted_clinic_confirmed_is_wrong_and_not_in_top1_total(tmp_path):
    summary, outcomes = evaluate(svc(0.97), load_manifest(manifest(tmp_path, [("a.png", "")])))
    assert outcomes[0].expected is None
    assert summary["wrong_confirmed"] == 1 and summary["top1_total"] == 0


def test_candidates_use_first_button_as_top1(tmp_path):
    summary, _ = evaluate(svc(0.8, 0.6), load_manifest(manifest(tmp_path, [("a.png", "C1")])))
    assert summary["top1_correct"] == 1 and summary["status"] == {"candidates": 1}
