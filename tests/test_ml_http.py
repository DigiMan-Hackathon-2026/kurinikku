from datetime import date

from kurinikku.ml_http import ML_REF_DATE, HttpMlClient
from fakes import match, record


class FakeIndex:
    """SqliteMl 자리. 우리 명단(2026-09)에 있는 id와 폴백 호출을 흉내 낸다."""

    def __init__(self, known=("K1",)):
        self.known, self.fallback_calls = set(known), []

    def get_clinic(self, clinic_id):
        return record(clinic_id, "우리명단의원") if clinic_id in self.known else None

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
    return HttpMlClient("http://ml:8101/", index, post=post), index, sent


def test_sends_original_text_and_area_and_follows_verdict():
    ml, _, sent = client({"card_code": "confirm", "prob": 0.97, "candidates": [row("K1"), row("M2", 0.99)]})
    m = ml.match_clinic("ホンデid医院", "弘大", None, name_ko="홍대아이디", region_ko="홍대")
    assert sent["url"] == "http://ml:8101/clinic" and sent["body"] == {"text": "ホンデid医院", "area_hint": "弘大", "top_k": 20}
    assert m.verdict == "confirm" and [c.id for c in m.candidates] == ["K1", "M2"]
    assert m.candidates[0].p == 0.97 and m.candidates[1].p == 0.97  # 원점수 0.99도 1등 확률 이하로


def test_card_records_come_from_the_model_response_only():
    ml, _, _ = client({"card_code": "candidates", "prob": 0.7, "candidates": [row("K1"), row("M2", foreign_patient_registered="확인필요")]})
    known, unknown = (c.record for c in ml.match_clinic("x", None, None).candidates)
    assert known.name == "K1의원" and known.is_registered is True  # 우리 명단에 있어도 ML 값
    assert unknown.ref_date == ML_REF_DATE and unknown.opened_on == date(2020, 1, 2)
    assert unknown.departments == ["피부과"] and unknown.is_registered is None


def test_brand_confirm_uses_branches():
    ml, _, _ = client({"card_code": "brand_confirm", "prob": 0.98, "candidates": [row("K1")], "branches": [row("B1"), row("B2")]})
    m = ml.match_clinic("Dr.Evers", None, None)
    assert m.verdict == "brand_confirm" and [c.id for c in m.candidates] == ["B1", "B2"]


def test_ask_is_passed_through_without_fallback_using_maybe_only():
    ml, index, _ = client({"card_code": "ask", "prob": 0.1, "candidates": [row("K1")]})
    m = ml.match_clinic("リベリ", "弘大", None)
    assert m.verdict == "ask" and m.candidates == [] and index.fallback_calls == []  # maybe 없음 → 후보 없음
    ml, _, _ = client({"card_code": "ask", "prob": 0.37, "candidates": [row("K1"), row("M2")], "maybe": [row("M2"), row("K1")]})
    assert [c.id for c in ml.match_clinic("dod", None, None).candidates] == ["M2", "K1"]


def test_server_errors_fall_back_to_sqlite_with_korean_names():
    for kw in ({"error": TimeoutError()}, {"response": {"card_code": "??", "prob": 1}}):
        ml, index, _ = client(**kw)
        m = ml.match_clinic("リベリ", "弘大", None, name_ko="리베리", region_ko="홍대")
        assert index.fallback_calls == [("リベリ", "리베리", "홍대")] and m.verdict is None


def test_select_reads_our_index_only():
    ml, _, _ = client()
    assert ml.get_clinic("K1").name == "우리명단의원" and ml.get_clinic("M2") is None


class FakeKoreanizer:
    def __init__(self):
        self.calls = []

    def to_korean(self, name, region):
        self.calls.append(name)
        return "리베리", "홍대"


def test_koreanize_only_when_falling_back():
    ko = FakeKoreanizer()
    ml, index, _ = client({"card_code": "ask", "prob": 0.1, "candidates": [row("K1")]})
    ml._koreanizer = ko
    ml.match_clinic("リベリ", "弘大", None)
    assert ko.calls == []  # ML이 답하면 한글화 없음
    ml, index, _ = client(error=TimeoutError())
    ml._koreanizer = ko
    ml.match_clinic("リベリ", "弘大", None)
    assert ko.calls == ["リベリ"] and index.fallback_calls == [("リベリ", "리베리", "홍대")]


def test_a_malformed_row_is_dropped_and_the_verdict_kept():
    bad = {"name": "ykiho 없음"}
    ml, index, _ = client({"card_code": "candidates", "prob": 0.7, "candidates": [row("K1"), bad, row("M3", opened="2020/01/01")]})
    m = ml.match_clinic("x", None, None)
    assert m.verdict == "candidates" and [c.id for c in m.candidates] == ["K1", "M3"] and index.fallback_calls == []
    assert m.candidates[1].record.opened_on is None  # 다른 날짜 형식은 '정보 없음'


def test_confirm_whose_top_row_is_malformed_is_not_promoted():
    ml, index, _ = client({"card_code": "confirm", "prob": 0.97, "candidates": [{"ykiho": "K1", "name": ""}, row("M2")]})
    m = ml.match_clinic("x", None, None)
    assert m.verdict == "candidates" and [c.id for c in m.candidates] == ["M2"] and index.fallback_calls == []


def test_fallback_with_an_llm_made_korean_name_never_confirms():
    ml, index, _ = client(error=TimeoutError())
    ml._koreanizer = FakeKoreanizer()
    assert all(c.p <= 0.89 for c in ml.match_clinic("リベリ", None, None).candidates)  # FakeIndex는 0.97
    ml, index, _ = client(error=TimeoutError())
    assert ml.match_clinic("リベリ", None, None, name_ko="리베리").candidates[0].p == 0.97  # 읽은 한글명은 그대로
