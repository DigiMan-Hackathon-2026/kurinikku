import time

from clinic import ClinicService
from clinic import enrich as enrich_mod
from clinic.card import confirmed_card
from clinic.enrich import HiraEnricher
from clinic.reader import AdReading
from fakes import FakeMl, match, record
from test_service import FakeReader


def test_no_key_means_no_enricher(monkeypatch):
    monkeypatch.delenv("HIRA_API_KEY", raising=False)
    assert HiraEnricher.from_env() is None


def test_unimplemented_fetch_hides_item():
    assert HiraEnricher("k").specialists(record()) is None


def test_timeout_hides_item(monkeypatch):
    monkeypatch.setattr(enrich_mod, "TIMEOUT_S", 0.01)
    e = HiraEnricher("k")
    e._fetch = lambda r: time.sleep(0.2) or {"皮膚科": 1}
    assert e.specialists(record()) is None


def test_card_shows_specialists_only_when_present():
    assert len(confirmed_card(record()).facts) == 2
    card = confirmed_card(record(), {"피부과": 2})
    assert card.facts[1].value == "피부과 2名" and card.facts[1].source


def test_service_enriches_confirmed_result():
    class Stub:
        def specialists(self, r):
            return {"피부과": 3}

    svc = ClinicService(FakeReader(AdReading(clinic_name="x")), FakeMl(match(0.99)), Stub())
    assert "3名" in svc.handle_clinic_photo(b"img").card.facts[1].value
