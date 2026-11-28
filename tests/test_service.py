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


def test_candidates_flow_has_question_and_buttons_without_card():
    svc, _ = service(ml=FakeMl(match(0.8, 0.4)))
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CANDIDATES and r.question and len(r.candidates) == 2 and r.card is None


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


def test_select_confirms_chosen_record_with_passed_ad_name():
    svc, _ = service(ml=FakeMl(records={"C9": record("C9")}))
    r = run(svc.select("C9", ad_name="デイビュー"))
    assert r.status is ClinicStatus.CONFIRMED and r.clinic.id == "C9" and "デイビュー" in r.card.facts[0].value


def test_photo_result_carries_ad_name():
    reading = AdReading(clinic_name="デイビュークリニック", treatment="ボトックス")
    svc, _ = service(reading=reading, ml=FakeMl(match(0.97)))
    r = run(svc.identify_from_image(b"img"))
    assert r.ad_name == "デイビュークリニック"
    assert "デイビュークリニック" in r.card.facts[0].value


def test_select_unknown_id_is_not_found():
    svc, _ = service()
    assert run(svc.select("nope")).status is ClinicStatus.NOT_FOUND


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


def test_llm_disagreeing_with_top_score_downgrades_confirmed_to_candidates():
    svc, _ = service(ml=FakeMl(match(0.97, 0.6)), llm=FakeLlm(order=["C2", "C1"]))
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CANDIDATES and [c.id for c in r.candidates] == ["C2", "C1"]


def test_llm_cannot_promote_candidates_to_confirmed():
    svc, _ = service(ml=FakeMl(match(0.8, 0.6)), llm=FakeLlm(order=["C1"]))
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.CANDIDATES


def test_not_found_skips_rerank():
    llm = FakeLlm()
    svc, _ = service(ml=FakeMl(match(0.2, 0.1)), llm=llm)
    run(svc.identify_from_image(b"img"))
    assert "rerank" not in llm.calls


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


def test_model_verdict_is_followed_instead_of_rethresholding():
    svc, _ = service(ml=FakeMl(match(0.6, verdict="confirm")))  # p가 낮아도 모델이 확인이면 확인
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.CONFIRMED
    svc, _ = service(ml=FakeMl(match(0.99, verdict="candidates")))  # 막는 규칙에 걸려 후보면 p가 높아도 후보
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.CANDIDATES
    svc, _ = service(ml=FakeMl(match(0.99, verdict="ask")))
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.NOT_FOUND


def test_model_order_is_kept_even_when_scores_disagree():
    svc, _ = service(ml=FakeMl(match(0.3, 0.9, verdict="candidates")))
    assert [c.id for c in run(svc.identify_from_image(b"img")).candidates] == ["C1", "C2"]


def test_brand_confirm_asks_for_the_branch_with_up_to_12_buttons_and_no_rerank():
    llm = FakeLlm(order=["C14"])
    svc, _ = service(ml=FakeMl(match(*[0.97] * 14, verdict="brand_confirm")), llm=llm)
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CANDIDATES and r.question == ja.BRANCH_QUESTION
    assert [c.id for c in r.candidates] == [f"C{i}" for i in range(1, 13)] and "rerank" not in llm.calls


def test_llm_disagreement_still_downgrades_a_model_confirm():
    svc, _ = service(ml=FakeMl(match(0.97, 0.4, verdict="confirm")), llm=FakeLlm(order=["C2", "C1"]))
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.CANDIDATES
