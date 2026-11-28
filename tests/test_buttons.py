from kurinikku._ml_contract import MatchCandidate
from kurinikku.card import LABEL_MAX, candidate_buttons, road
from fakes import record


def cand(id, name, dong, address):
    r = record(id, name)
    r.dong, r.address = dong, address
    return MatchCandidate(id=id, p=0.7, record=r)


def test_branches_are_told_apart_by_dong():
    labels = [b.label for b in candidate_buttons([cand("A", "바로그의원", "신사동", "서울특별시 강남구 도산대로 1"), cand("B", "바로그의원", "역삼동", "서울특별시 강남구 테헤란로 2")])]
    assert labels == ["바로그의원・신사동", "바로그의원・역삼동"]


def test_same_dong_falls_back_to_road_address():
    labels = [b.label for b in candidate_buttons([cand("A", "바로그의원", "신사동", "서울특별시 강남구 도산대로 1, 3층"), cand("B", "바로그의원", "신사동", "서울특별시 강남구 압구정로 2")])]
    assert labels == ["바로그의원・도산대로 1", "바로그의원・압구정로 2"]


def test_labels_fit_line_limit_and_keep_location():
    label = candidate_buttons([cand("A", "아주아주긴이름의피부과성형외과의원강남본점", "신사동", "서울특별시 강남구 도산대로 1")])[0].label
    assert len(label) <= LABEL_MAX and label.endswith("・신사동")


def test_road_extracts_street_after_gu():
    assert road("서울특별시 강남구 도산대로 118 (논현동, 신사빌딩 2층)") == "도산대로 118"
