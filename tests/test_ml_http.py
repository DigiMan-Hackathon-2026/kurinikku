from datetime import date

from kurinikku.ml_http import ML_REF_DATE, HttpMlClient
from fakes import match, record


class FakeIndex:
    """SqliteMl 자리. 우리 명단(2026-09)에 있는 id와 폴백 호출을 흉내 낸다."""

    def __init__(self, known=("K1",)):
        self.known, self.fallback_calls = set(known), []

    def get_clinic(self, clinic_id):
        return record(clinic_id, "우리명단의원", specialists={"피부과": 2}) if clinic_id in self.known else None

    def match_clinic(self, name, region, station, name_ko=None, region_ko=None):
        self.fallback_calls.append((name, name_ko, region_ko))
        return match(0.97)


def row(ykiho, score=0.9, **kw):
    return {"ykiho": ykiho, "name": f"{ykiho}의원", "address": "서울특별시 강남구 도산대로 1", "sigungu": "강남구",
            "departments": "피부과", "opened": "2020-01-02", "foreign_patient_registered": "등록", "score": score} | kw


def client(response=None, error=None, index=None):
    sent = {}

    def post(url, headers, body, timeout):
        sent.update(url=url, body=body)
        if error:
            raise error
        return response

    index = index or FakeIndex()
    return HttpMlClient("http://ml:8001/", index, post=post), index, sent


def test_sends_original_text_and_area_and_follows_verdict():
    ml, _, sent = client({"card_code": "confirm", "prob": 0.97, "candidates": [row("K1"), row("M2", 0.99)]})
    m = ml.match_clinic("ホンデid医院", "弘大", None, name_ko="홍대아이디", region_ko="홍대")
    assert sent["url"] == "http://ml:8001/clinic" and sent["body"] == {"text": "ホンデid医院", "area_hint": "弘大", "top_k": 20}
    assert m.verdict == "confirm" and [c.id for c in m.candidates] == ["K1", "M2"]
    assert m.candidates[0].p == 0.97 and m.candidates[1].p == 0.97  # 원점수 0.99도 1등 확률 이하로


def test_card_facts_come_from_our_index_and_ml_only_rows_are_built_from_ml():
    ml, _, _ = client({"card_code": "candidates", "prob": 0.7, "candidates": [row("K1"), row("M2", foreign_patient_registered="확인필요")]})
    ours, ml_only = (c.record for c in ml.match_clinic("x", None, None).candidates)
    assert ours.name == "우리명단의원" and ours.specialists == {"피부과": 2}
    assert ml_only.ref_date == ML_REF_DATE and ml_only.opened_on == date(2020, 1, 2)
    assert ml_only.departments == ["피부과"] and ml_only.is_registered is None and ml_only.specialists == {}


def test_brand_confirm_uses_branches():
    ml, _, _ = client({"card_code": "brand_confirm", "prob": 0.98, "candidates": [row("K1")], "branches": [row("B1"), row("B2")]})
    m = ml.match_clinic("Dr.Evers", None, None)
    assert m.verdict == "brand_confirm" and [c.id for c in m.candidates] == ["B1", "B2"]


def test_ask_and_server_errors_fall_back_to_sqlite_with_korean_names():
    for kw in ({"response": {"card_code": "ask", "prob": 0.1, "candidates": []}}, {"error": TimeoutError()}, {"response": {"card_code": "??", "prob": 1}}):
        ml, index, _ = client(**kw)
        m = ml.match_clinic("リベリ", "弘大", None, name_ko="리베리", region_ko="홍대")
        assert index.fallback_calls == [("リベリ", "리베리", "홍대")] and m.verdict is None


def test_select_reads_our_index_only():
    ml, _, _ = client()
    assert ml.get_clinic("K1").name == "우리명단의원" and ml.get_clinic("M2") is None
