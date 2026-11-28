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


# ML card 값대로 응답 (D25)


def test_candidates_card_gives_top_three_buttons_with_reading():
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, 0.5, 0.4, verdict="candidates")))
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CANDIDATES and r.question == ja.CANDIDATE_QUESTION and r.card is None
    assert [c.id for c in r.candidates] == ["C1", "C2", "C3"] and r.reading.clinic_name == "デイビュークリニック"


def test_confirm_card_shows_the_card_right_away_even_if_llm_disagrees():
    svc, _ = service(ml=FakeMl(match(0.6, 0.5, verdict="confirm")), llm=FakeLlm(order=["C2", "C1"]))
    assert run(svc.identify_from_image(b"img")).status is ClinicStatus.CONFIRMED


def test_ask_without_maybe_is_not_found_with_retry_prompt():
    svc, _ = service(ml=FakeMl(match(verdict="ask")))
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.NOT_FOUND and r.card.title == ja.TITLE_NOT_FOUND and r.question == ja.RETRY_PROMPT


def test_ask_with_maybe_asks_maybe_in_model_order_with_a_none_button():
    llm = FakeLlm(order=["C3", "C2", "C1"])
    svc, _ = service(ml=FakeMl(match(0.4, 0.3, 0.2, 0.1, verdict="ask")), llm=llm)
    r = run(svc.identify_from_image(b"img"))
    assert r.status is ClinicStatus.CANDIDATES and r.question == ja.MAYBE_QUESTION and "rerank" not in llm.calls
    assert [c.id for c in r.candidates] == ["C1", "C2", "C3"] and r.none_label == ja.NONE_LABEL and r.none_reply == ja.RETRY_PROMPT


def test_rerank_reorders_candidate_buttons_when_a_ranker_is_given():
    llm = FakeLlm(order=["C4", "C2"])
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, 0.5, 0.4, verdict="candidates")), llm=llm)
    assert [c.id for c in run(svc.identify_from_image(b"img")).candidates] == ["C4", "C2", "C1"]


def test_rerank_is_off_unless_env_is_true(monkeypatch):
    monkeypatch.setenv("CLINIC_ML_FACTORY", "fakes:FakeMl")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_MODEL", "m")
    for value, on in [("", False), ("false", False), ("TRUE", True), ("true", True)]:
        monkeypatch.setenv("CLINIC_LLM_RERANK", value)
        assert (ClinicService.from_env(with_reader=False)._ranker is not None) is on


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


def test_translate_is_on_unless_env_is_false(monkeypatch):
    monkeypatch.setenv("CLINIC_ML_FACTORY", "fakes:FakeMl")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_MODEL", "m")
    for value, on in [("", True), ("true", True), ("FALSE", False), ("false", False)]:
        monkeypatch.setenv("CLINIC_LLM_TRANSLATE", value)
        assert (ClinicService.from_env(with_reader=False)._translator is not None) is on


def test_with_ml_server_koreanize_moves_into_the_fallback(monkeypatch, tmp_path):
    import sqlite3

    with sqlite3.connect(tmp_path / "c.db") as db:
        db.execute("create table meta(key text, value text)")
        db.execute("insert into meta values ('ref_date', '2026-09-01')")
    monkeypatch.delenv("CLINIC_ML_FACTORY", raising=False)
    monkeypatch.setenv("CLINIC_ML_URL", "http://127.0.0.1:8101")
    monkeypatch.setenv("CLINIC_DB", str(tmp_path / "c.db"))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_MODEL", "m")
    svc = ClinicService.from_env(with_reader=False)
    assert svc._koreanizer is None and svc._ml._koreanizer is not None


def test_rerank_drops_unknown_and_duplicate_ids_and_keeps_the_rest():
    llm = FakeLlm(order=["C3", "ZZ", "C3", "C1"])
    svc, _ = service(ml=FakeMl(match(0.8, 0.6, 0.5, 0.4, verdict="candidates")), llm=llm)
    assert [c.id for c in run(svc.identify_from_image(b"img")).candidates] == ["C3", "C1", "C2"]


def test_each_decision_is_logged_without_the_ad_text(caplog):
    svc, _ = service(ml=FakeMl(match(0.97, verdict="confirm")))
    with caplog.at_level("INFO", logger="kurinikku.service"):
        run(svc.identify_from_image(b"img"))
    line = next(r.getMessage() for r in caplog.records if "판정" in r.getMessage())
    assert "status=confirmed" in line and "verdict=confirm" in line and "デイビュー" not in line


def test_startup_logs_the_models_in_use(monkeypatch, caplog):
    monkeypatch.setenv("CLINIC_ML_FACTORY", "fakes:FakeMl")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_MODEL", "vlm-x")
    monkeypatch.setenv("OPENROUTER_LLM_MODEL", "llm-y")
    with caplog.at_level("INFO", logger="kurinikku.service"):
        ClinicService.from_env(with_reader=True)
    line = next(r.getMessage() for r in caplog.records if "시작" in r.getMessage())
    assert "VLM=vlm-x" in line and "LLM=llm-y" in line and "ML=FakeMl" in line
