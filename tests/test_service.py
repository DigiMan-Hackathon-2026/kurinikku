import asyncio

from kurinikku import ClinicService, ClinicStatus
from kurinikku import templates_ja as ja
from kurinikku.contracts import AdReading
from fakes import FakeMl, match, record


class FakeReader:
    def __init__(self, reading=None, error=None):
        self.reading, self.error = reading, error

    def read(self, image, mime_type):
        if self.error:
            raise self.error
        return self.reading


class FakeLlm:
    """재정렬·번역·한글화 세 포트를 모두 구현. error를 주면 모든 호출이 실패한다."""

    def __init__(self, order=None, translated=None, korean=(None, None), error=None):
        self.order, self.translated, self.korean, self.error = order, translated or {}, korean, error
        self.calls = []

    def _call(self, name, value):
        self.calls.append(name)
        if self.error:
            raise self.error
        return value

    def rerank(self, reading, candidates):
        return self._call("rerank", self.order or [c.id for c in candidates])

    def translate(self, texts, lang):
        return self._call("translate", self.translated)

    def to_korean(self, name, region):
        return self._call("to_korean", self.korean)


READING = AdReading(clinic_name="デイビュークリニック", region_hint="江南")


def service(reading=READING, ml=None, error=None, llm=None):
    ml = ml or FakeMl(match(0.97))
    return ClinicService(FakeReader(reading, error), ml, ranker=llm, translator=llm, koreanizer=llm), ml


def run(coro):
    return asyncio.run(coro)


def test_confirmed_flow_passes_hints_to_ml():
    svc, ml = service()
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CONFIRMED and r.card and r.clinic.id == "C1"
    assert ml.calls == [("match_clinic", "デイビュークリニック", "江南", None)]


def test_not_found_flow_has_card():
    svc, _ = service(ml=FakeMl(match(0.2)))
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.NOT_FOUND and r.card.facts == []


def test_unreadable_name_is_read_failed_and_skips_ml():
    svc, ml = service(reading=AdReading(clinic_name=None))
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.READ_FAILED
    assert ml.calls == []


def test_engine_error_is_error_not_read_failed():
    svc, _ = service(error=TimeoutError())
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.ERROR


def test_image_entry_without_reader_is_error():
    svc = ClinicService(None, FakeMl())
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.ERROR


def test_reading_entry_skips_vlm():
    svc = ClinicService(FakeReader(error=AssertionError("VLM 호출하면 안 됨")), FakeMl(match(0.97)))
    assert run(svc.identify_from_reading(READING)).status is ClinicStatus.CONFIRMED


def test_photo_result_carries_ad_name():
    reading = AdReading(clinic_name="デイビュークリニック", treatment="ボトックス")
    svc, _ = service(reading=reading, ml=FakeMl(match(0.97)))
    r = run(svc.identify_from_image(b"img"))
    assert r.ad_name == "デイビュークリニック"
    assert "デイビュークリニック" in r.card.facts[0].value


def test_select_unknown_id_is_not_found():
    svc, _ = service()
    assert run(svc.select("nope", READING)).status is ClinicStatus.NOT_FOUND


# LLM 단계


def test_original_and_korean_names_both_reach_ml():
    llm = FakeLlm(korean=("데이뷰의원", "강남"))
    svc, ml = service(llm=llm)
    run(svc.identify_from_image(b"img"))
    assert ml.calls[0] == ("match_clinic", "デイビュークリニック", "江南", None)  # 원문은 그대로 (ML 모델용)
    assert ml.korean == ("데이뷰의원", "강남")  # 한글 표기는 따로 (SQLite 폴백용)


def test_reading_with_korean_name_skips_koreanizer():
    llm = FakeLlm()
    svc, ml = service(reading=READING.model_copy(update={"name_ko": "데이뷰"}), llm=llm)
    run(svc.identify_from_image(b"img"))
    assert "to_korean" not in llm.calls and ml.korean[0] == "데이뷰"


def test_translation_is_appended_to_official_korean():
    svc, _ = service(llm=FakeLlm(translated={"name": "デイビュー医院", "evil": "x"}))
    r = run(svc.identify_from_image(b"img"))
    assert "의원1／デイビュー医院" in r.card.facts[0].value


def test_llm_failures_never_block_the_flow():
    svc, ml = service(ml=FakeMl(match(0.97, 0.6)), llm=FakeLlm(error=TimeoutError()))
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CONFIRMED and "／" not in r.card.facts[0].value
    assert ml.calls[0][1] == "デイビュークリニック"  # 한글화 실패 → 원문으로 검색


def test_from_env_builds_reading_only_service_without_llm(monkeypatch):
    monkeypatch.setenv("CLINIC_ML_FACTORY", "fakes:FakeMl")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    svc = ClinicService.from_env(with_reader=False)
    assert run(svc.identify_from_reading(READING)).status is ClinicStatus.NOT_FOUND  # 빈 FakeMl, ERROR가 아니면 배선 OK
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.ERROR  # reader 없음


# ML 모델 판정(verdict)


def test_brand_confirm_asks_for_the_branch_with_up_to_12_buttons_and_no_rerank():
    llm = FakeLlm(order=["C14"])
    svc, _ = service(ml=FakeMl(match(*[0.97] * 14, verdict="brand_confirm")), llm=llm)
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CANDIDATES and r.question == ja.BRANCH_QUESTION
    assert [c.id for c in r.candidates] == [f"C{i}" for i in range(1, 13)] and "rerank" not in llm.calls


# 확인 절차 (D23): 확인이면 카드, 후보면 1위를 묻고, いいえ면 거절한 곳을 빼고 다시


def test_candidates_verdict_asks_about_the_top_one_with_reading_and_no_llm():
    llm = FakeLlm()
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, verdict="candidates")), llm=llm)
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.VERIFY and r.question == ja.VERIFY_QUESTION and r.card is None
    assert [c.id for c in r.candidates] == ["C1"] and r.reading.clinic_name == "デイビュークリニック"
    assert "rerank" not in llm.calls  # 첫 질문은 ML 1위 그대로


def test_confirm_verdict_shows_the_card_right_away():
    svc, _ = service(ml=FakeMl(match(0.6, verdict="confirm")))
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.CONFIRMED


def test_reject_removes_rejected_and_reranks_only_then():
    llm = FakeLlm(order=["C3", "C2"])
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, 0.5, verdict="candidates")), llm=llm)
    r = run(svc.reject(READING, ["C1"]))
    assert r.status is ClinicStatus.VERIFY and [c.id for c in r.candidates] == ["C3"] and llm.calls == ["rerank"]


def test_reject_failure_of_llm_keeps_model_order():
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, 0.5, verdict="candidates")), llm=FakeLlm(error=TimeoutError()))
    assert [c.id for c in run(svc.reject(READING, ["C1"])).candidates] == ["C2"]


def test_reject_follows_the_verdict_and_gives_up_after_three():
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, verdict="ask")))
    assert run(svc.reject(READING, ["C1"])).status is ClinicStatus.NOT_FOUND
    svc, _ = service(ml=FakeMl(match(*[0.8] * 5, verdict="candidates")))
    r = run(svc.reject(READING, ["C1", "C2", "C3"]))
    assert r.status is ClinicStatus.NOT_FOUND and r.card.title == ja.TITLE_NOT_FOUND
    assert run(svc.reject(READING, ["C1"])).status is ClinicStatus.VERIFY


def test_reject_never_confirms_even_on_a_confirm_verdict():
    svc, _ = service(ml=FakeMl(match(0.97, 0.6, verdict="confirm")))
    assert run(svc.reject(READING, ["C1"])).status is ClinicStatus.VERIFY


def test_select_builds_the_card_from_the_model_row_found_again_with_reading():
    ml = FakeMl(match(0.8, 0.6, verdict="candidates"), records={"C2": record("C2", "우리명단의원")})
    svc, _ = service(ml=ml)
    r = run(svc.select("C2", READING))
    assert r.status is ClinicStatus.CONFIRMED and r.clinic.name == "의원2"  # ML 행 (fakes.match의 이름)
    assert "デイビュークリニック" in r.card.facts[0].value


def test_select_without_reading_or_unknown_to_the_model_uses_our_index():
    ml = FakeMl(match(0.8, verdict="candidates"), records={"C9": record("C9", "우리명단의원")})
    svc, _ = service(ml=ml)
    assert run(svc.select("C9", READING)).clinic.name == "우리명단의원"
    assert run(svc.select("C9")).clinic.name == "우리명단의원"

