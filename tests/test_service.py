from clinic import ClinicService, ClinicStatus
from clinic.reader import AdReading
from fakes import FakeMl, match, record


class FakeReader:
    def __init__(self, reading=None, error=None):
        self.reading, self.error = reading, error

    def read(self, image, mime_type):
        if self.error:
            raise self.error
        return self.reading


def service(reading=AdReading(clinic_name="デイビュークリニック", region_hint="江南"), ml=None, error=None):
    ml = ml or FakeMl(match(0.97))
    return ClinicService(FakeReader(reading, error), ml), ml


def test_confirmed_flow_passes_hints_to_ml():
    svc, ml = service()
    r = svc.handle_clinic_photo(b"img")
    assert r.status is ClinicStatus.CONFIRMED and r.card and r.clinic.id == "C1"
    assert ml.calls == [("match_clinic", "デイビュークリニック", "江南", None)]


def test_candidates_flow_has_question_and_buttons_without_card():
    svc, _ = service(ml=FakeMl(match(0.8, 0.4)))
    r = svc.handle_clinic_photo(b"img")
    assert r.status is ClinicStatus.CANDIDATES and r.question and len(r.candidates) == 2 and r.card is None


def test_not_found_flow_has_card():
    svc, _ = service(ml=FakeMl(match(0.2)))
    r = svc.handle_clinic_photo(b"img")
    assert r.status is ClinicStatus.NOT_FOUND and r.card.facts == []


def test_unreadable_name_is_read_failed_and_skips_ml():
    svc, ml = service(reading=AdReading(clinic_name=None))
    assert svc.handle_clinic_photo(b"img").status is ClinicStatus.READ_FAILED
    assert ml.calls == []


def test_engine_error_is_error_not_read_failed():
    svc, _ = service(error=TimeoutError())
    assert svc.handle_clinic_photo(b"img").status is ClinicStatus.ERROR


def test_select_clinic_confirms_chosen_record_with_passed_ad_name():
    svc, _ = service(ml=FakeMl(records={"C9": record("C9")}))
    r = svc.select_clinic("C9", ad_name="デイビュー")
    assert r.status is ClinicStatus.CONFIRMED and r.clinic.id == "C9" and "デイビュー" in r.card.facts[0].value


def test_photo_result_carries_ad_name():
    reading = AdReading(clinic_name="デイビュークリニック", treatment="ボトックス")
    svc, _ = service(reading=reading, ml=FakeMl(match(0.97)))
    r = svc.handle_clinic_photo(b"img")
    assert r.ad_name == "デイビュークリニック"
    assert "デイビュークリニック" in r.card.facts[0].value


def test_select_unknown_id_is_not_found():
    svc, _ = service()
    assert svc.select_clinic("nope").status is ClinicStatus.NOT_FOUND
