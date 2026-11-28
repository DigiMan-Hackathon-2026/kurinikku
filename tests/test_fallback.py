from datetime import date

import pytest

import kurinikku.fallback as fb

HOSP = "암호화요양기호,요양기관명,종별코드명,시도코드명,시군구코드명,읍면동,주소,개설일자\n"
FAC = "암호화요양기호,수술실병상수,일반입원실상급병상수,일반입원실일반병상수\n"
DEPT = "암호화요양기호,진료과목코드명,과목별 전문의수\n"
REG = "상태,상호명,지역\n"


@pytest.fixture
def ml(tmp_path):
    """CSV 몇 줄로 실제 build → SqliteMl."""
    files = {
        "1.병원정보서비스(2026.9.).csv": HOSP
        + "A,제이케이성형외과의원,의원,서울,강남구,신사동,서울특별시 강남구 도산대로 1,2019-03-02\n"
        + "B,연세의원,의원,서울,강남구,역삼동,서울특별시 강남구 테헤란로 2,\n"
        + "C,연세의원,의원,서울,마포구,서교동,서울특별시 마포구 양화로 3,2001-01-01\n"
        + "D,부산성형외과의원,의원,부산,해운대구,우동,부산광역시 해운대구 4,2010-01-01\n",
        "3.의료기관별상세정보서비스_01_시설정보(2026.9.).csv": FAC + "A,2,1,3\n",
        "5.의료기관별상세정보서비스_03_진료과목정보(2026.9.).csv": DEPT + "A,성형외과,2\nA,피부과,0\nD,성형외과,1\n",
        "한국보건산업진흥원_외국인환자 유치기관 현황_20260721.csv": REG + "유지,제이케이성형외과의원,서울\n유지,연세의원,서울\n",
    }
    for name, text in files.items():
        (tmp_path / name).write_bytes(text.encode("cp949"))
    assert fb.build(tmp_path, tmp_path / "c.db") == 3  # 부산 제외
    return fb.SqliteMl(tmp_path / "c.db")


def test_normalize_strips_spacing_symbols_and_suffix_but_keeps_bracket_text():
    assert fb.normalize("(VOM) 봄안과 의원") == "vom봄안과"
    assert fb.normalize("JK Clinic") == "jk"
    assert fb.normalize("의원") == "의원"  # 접미사만 남으면 그대로


def test_match_finds_exact_name_first_with_joined_record(ml):
    m = ml.match_clinic("제이케이 성형외과", None, None)
    top = m.candidates[0]
    assert top.p == 1.0 and top.record.name == "제이케이성형외과의원"
    r = top.record
    assert r.departments == ["성형외과"]  # 주 진료과목 하나만
    assert (r.surgery_rooms, r.inpatient_beds, r.opened_on, r.ref_date) == (2, 4, date(2019, 3, 2), date(2026, 9, 1))
    assert r.is_registered is True and m.match_source == "code"


def test_same_name_branches_have_unknown_registration(ml):
    m = ml.match_clinic("연세의원", None, None)
    assert {c.id for c in m.candidates} == {"B", "C"}
    assert all(c.record.is_registered is None for c in m.candidates)


def test_short_query_uses_like_and_unknown_id_is_none(ml):
    assert [c.id for c in ml.match_clinic("연세", None, None).candidates] != []
    assert ml.match_clinic("%%", None, None).candidates == []
    assert ml.get_clinic("nope") is None


def test_missing_db_explains_how_to_build(tmp_path):
    with pytest.raises(FileNotFoundError, match="build_index"):
        fb.SqliteMl(tmp_path / "none.db")


CONFIRM = fb.THRESHOLDS.confirm


def test_score_confirms_only_exact_name_in_matching_region():
    assert fb.score("드림성형외과", "드림성형외과", None, "강남구", "신사동") == 1.0
    assert fb.score("드림성형외과", "드림성형외과", "서울 강남역", "강남구", "신사동") == 1.0  # 서울·역은 비교에서 뺌
    assert fb.score("드림성형외과", "드림성형외과", "마포", "강남구", "신사동") < CONFIRM  # 지역이 다르면 후보로
    assert 0.5 <= fb.score("드림성형외과", "두드림성형외과", None, "강남구", "신사동") < CONFIRM  # 비슷하기만 하면 후보로
    assert fb.score("드림성형외과", "연세내과", None, "강남구", "신사동") < 0.5


def test_same_name_branches_are_candidates_until_region_picks_one(ml):
    assert all(c.p < CONFIRM for c in ml.match_clinic("연세의원", None, None).candidates)
    top = ml.match_clinic("연세의원", "마포", None).candidates[0]
    assert top.id == "C" and top.p >= CONFIRM


@pytest.mark.parametrize(
    ("name", "kind", "specialists", "dept"),
    [
        ("제이케이성형외과의원", "의원", {}, "성형외과"),  # 이름에 '성형'
        ("데이뷰의원", "의원", {"성형외과": 1}, "성형외과"),  # 성형외과만 전문의
        ("데이뷰의원", "의원", {"성형외과": 1, "피부과": 1}, "피부과"),  # 둘 다면 피부과 (ML 규칙)
        ("루미인피부과의원", "의원", {}, "피부과"),
        ("연세의원", "의원", {"가정의학과": 1, "피부과": 0}, "일반의"),  # 의원은 두 과가 아니면 일반의
        ("서울병원", "병원", {"내과": 3, "외과": 1}, "내과"),  # ML 명단 밖: 전문의가 가장 많은 과
    ],
)
def test_main_department_follows_the_model_rule(name, kind, specialists, dept):
    assert fb.main_dept(name, kind, specialists) == dept


def test_hospital_and_clinic_with_the_same_name_are_not_confirmed(ml):
    assert ml.match_clinic("제이케이성형외과병원", None, None).candidates[0].p <= fb.BELOW_CONFIRM
    assert ml.match_clinic("제이케이성형외과 클리닉", None, None).candidates[0].p == 1.0  # 클리닉은 종류를 말하지 않음


def test_unmatched_registration_is_unknown_not_unregistered(tmp_path):
    files = {
        "1.병원정보서비스(2026.9.).csv": HOSP + "A,바른의원,의원,서울,강남구,역삼동,서울특별시 강남구 1,\n",
        "3.의료기관별상세정보서비스_01_시설정보(2026.9.).csv": FAC,
        "5.의료기관별상세정보서비스_03_진료과목정보(2026.9.).csv": DEPT,
        "한국보건산업진흥원_외국인환자 유치기관 현황_20260721.csv": REG,
    }
    for name, text in files.items():
        (tmp_path / name).write_bytes(text.encode("cp949"))
    fb.build(tmp_path, tmp_path / "c.db")
    assert fb.SqliteMl(tmp_path / "c.db").get_clinic("A").is_registered is None


def test_short_name_keeps_the_exact_match_among_many(tmp_path):
    others = "".join(f"X{i},더바른{i}의원,의원,서울,강남구,역삼동,서울특별시 강남구 {i},\n" for i in range(80))
    files = {
        "1.병원정보서비스(2026.9.).csv": HOSP + others + "A,바른의원,의원,서울,마포구,서교동,서울특별시 마포구 1,\n",
        "3.의료기관별상세정보서비스_01_시설정보(2026.9.).csv": FAC,
        "5.의료기관별상세정보서비스_03_진료과목정보(2026.9.).csv": DEPT,
        "한국보건산업진흥원_외국인환자 유치기관 현황_20260721.csv": REG,
    }
    for name, text in files.items():
        (tmp_path / name).write_bytes(text.encode("cp949"))
    fb.build(tmp_path, tmp_path / "c.db")
    assert fb.SqliteMl(tmp_path / "c.db").match_clinic("바른의원", None, None).candidates[0].id == "A"
