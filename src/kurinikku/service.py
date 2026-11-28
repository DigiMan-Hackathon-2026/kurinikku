"""공개 진입점 (docs/integration_plan.md 2장). 상태를 저장하지 않고, 실패는 예외 대신 ClinicResult.status로 돌려준다."""

import asyncio
import importlib
import logging
import os
import time
from typing import Protocol

from pydantic import ValidationError

from kurinikku import templates_ja as ja
from kurinikku._ml_contract import ClinicRecord, MatchCandidate, MatchResult, MlClient
from kurinikku.card import TRANSLATED, candidate_buttons, confirmed_card, not_found_card
from kurinikku.contracts import AdReading, ClinicResult, ClinicStatus, Lang
from kurinikku.gate import MAX_CANDIDATES, gate
from kurinikku.reader import TIMEOUT_MS, ClinicAdReader

log = logging.getLogger(__name__)

RERANK_K = 5  # LLM 재정렬에 넘길 검색 상위 개수


class CandidateRanker(Protocol):
    def rerank(self, reading: AdReading, candidates: list[MatchCandidate]) -> list[str]: ...  # id 순서


class Translator(Protocol):
    def translate(self, texts: dict[str, str], lang: Lang) -> dict[str, str]: ...  # 같은 키로 번역


class NameKoreanizer(Protocol):
    def to_korean(self, name: str, region: str | None) -> tuple[str | None, str | None]: ...  # (name_ko, region_ko)


class ClinicService:
    """reader가 없으면 진입점 A(이미지)를 쓸 수 없다. LLM 포트는 없으면 그 단계를 건너뛴다."""

    def __init__(
        self,
        reader: ClinicAdReader | None,
        ml: MlClient,
        ranker: CandidateRanker | None = None,
        translator: Translator | None = None,
        koreanizer: NameKoreanizer | None = None,
    ):
        self._reader, self._ml = reader, ml
        self._ranker, self._translator, self._koreanizer = ranker, translator, koreanizer

    @classmethod
    def from_env(cls, with_reader: bool = True) -> "ClinicService":
        """CLINIC_VLM=openrouter(기본)|gemini. 매칭은 CLINIC_ML_FACTORY="pkg.mod:func" > CLINIC_ML_URL(ML 서버) > SQLite 폴백.

        ML 서버를 쓸 때도 SQLite(CLINIC_DB)는 카드 자료와 폴백에 필요하다.

        LLM은 OPENROUTER_API_KEY와 OPENROUTER_LLM_MODEL(없으면 OPENROUTER_MODEL)이 있을 때만 켠다.
        후보 재정렬은 그중에서도 CLINIC_LLM_RERANK=true일 때만 한다(D25, 기본 끔: Haiku 5.5 약 3.5초).
        이름·주소 번역은 CLINIC_LLM_TRANSLATE=false면 끈다(D28, 기본 켬). 끄면 카드는 한국어 원문만.
        한글화는 ML 서버를 쓰면 SQLite 폴백으로 갈 때만 한다(ML은 원문을 받음, D28).
        진입점 B만 쓰는 메인은 with_reader=False로 VLM 설정 없이 만든다.
        """
        from kurinikku.llm import OpenAICompatLlm
        from kurinikku.reader import GeminiAdReader, OpenAICompatAdReader

        reader = None
        if with_reader:
            timeout = float(os.environ.get("CLINIC_VLM_TIMEOUT") or TIMEOUT_MS / 1000)
            reader = GeminiAdReader.from_env() if os.environ.get("CLINIC_VLM") == "gemini" else OpenAICompatAdReader.from_env(timeout)
        llm = koreanizer = OpenAICompatLlm.from_env_or_none()
        if factory := os.environ.get("CLINIC_ML_FACTORY"):
            module, func = factory.split(":")
            ml = getattr(importlib.import_module(module), func)()
        else:
            from kurinikku.fallback import SqliteMl
            from kurinikku.ml_http import TIMEOUT_S, HttpMlClient

            ml = SqliteMl(os.environ.get("CLINIC_DB", "data/clinics.db"))
            if url := os.environ.get("CLINIC_ML_URL"):
                ml = HttpMlClient(url, ml, float(os.environ.get("CLINIC_ML_TIMEOUT") or TIMEOUT_S), koreanizer=llm)
                koreanizer = None  # 한글화는 HttpMlClient가 폴백할 때만
        rerank = os.environ.get("CLINIC_LLM_RERANK", "").strip().lower() == "true"
        translate = os.environ.get("CLINIC_LLM_TRANSLATE", "").strip().lower() != "false"
        # 시작할 때 실제로 쓰는 모델을 남긴다. OPENROUTER_LLM_MODEL이 빠지면 LLM이 VLM 모델로 조용히 대체된 일이 있었다
        log.info(
            "clinic 시작 VLM=%s LLM=%s ML=%s rerank=%s translate=%s",
            getattr(reader, "_model", None), getattr(llm, "_model", None), type(ml).__name__, rerank, translate and llm is not None,
        )
        return cls(reader, ml, ranker=llm if rerank else None, translator=llm if translate else None, koreanizer=koreanizer)

    async def identify_from_image(self, image: bytes, mime_type: str = "image/jpeg", lang: Lang = "ja") -> ClinicResult:
        """[A] 메인이 이미지를 넘김 → clinic이 VLM을 부른다."""
        try:
            if self._reader is None:
                raise RuntimeError("reader 없이 만든 ClinicService (with_reader=False)")
            reading = await asyncio.to_thread(self._reader.read, image, mime_type)
        except ValidationError as e:
            # pydantic 오류 문구에는 VLM이 읽은 광고 글자(input_value)가 들어 있다. 종류와 개수만 남긴다
            log.error("clinic 글자 인식 응답 형식 오류: %d건", e.error_count())
            return ClinicResult(status=ClinicStatus.ERROR)
        except Exception:
            log.exception("clinic 글자 인식 실패")
            return ClinicResult(status=ClinicStatus.ERROR)
        return await self.identify_from_reading(reading, lang)

    async def identify_from_reading(self, reading: AdReading, lang: Lang = "ja") -> ClinicResult:
        """[B] 메인이 VLM을 직접 불러 피처를 넘김. ML card 값대로 응답한다(gate.py 표)."""
        if not (reading.clinic_name or "").strip():
            return ClinicResult(status=ClinicStatus.READ_FAILED)
        reading = await self._koreanize(reading)
        return await self._decide(reading, lang)

    async def select(self, candidate_id: str, reading: AdReading | None = None, lang: Lang = "ja") -> ClinicResult:
        """후보·지점 버튼으로 고른 곳의 카드.

        카드는 ML 응답으로 만든다(D23). ML에 id 조회가 없으므로 메인이 돌려준 reading으로 한 번 더 찾아 그 id의 행을 쓴다
        (모델이 결정적이라 같은 결과, 약 0.03초). 없으면(폴백에서 나온 후보 등) 우리 명단에서 찾는다.
        """
        ad_name = reading.clinic_name if reading else None
        record = None
        if reading is not None and (ad_name or "").strip():
            try:
                match = await self._match(reading)
                record = next((c.record for c in match.candidates if c.id == candidate_id), None)
            except Exception:
                log.warning("clinic 선택 재조회 실패, 명단에서 찾음", exc_info=True)
        source = "ml" if record is not None else "index"
        if record is None:
            try:
                record = await asyncio.to_thread(self._ml.get_clinic, candidate_id)
            except Exception:
                log.exception("clinic 후보 조회 실패")
                return ClinicResult(status=ClinicStatus.ERROR)
        log.info("clinic 선택 source=%s found=%s", source, record is not None)  # index면 카드 기준일·등록 의미가 ML과 다르다
        if record is None:
            return ClinicResult(status=ClinicStatus.NOT_FOUND, ad_name=ad_name, card=not_found_card())
        return await self._confirmed(record, ad_name, lang)

    async def _match(self, reading: AdReading) -> MatchResult:
        return await asyncio.to_thread(
            self._ml.match_clinic, reading.clinic_name, reading.region_hint, reading.station_hint, reading.name_ko, reading.region_ko
        )

    async def _decide(self, reading: AdReading, lang: Lang) -> ClinicResult:
        ad_name = reading.clinic_name
        start = time.perf_counter()
        try:
            match = await self._match(reading)
        except Exception:
            log.exception("clinic 매칭 실패")
            return ClinicResult(status=ClinicStatus.ERROR)
        status, picked = gate(match)
        # 요청마다 한 줄: 데모에서 결과가 이상할 때 ML·폴백·LLM 중 어디였는지 가린다. 광고 글자는 남기지 않는다(ML README)
        log.info(
            "clinic 판정 status=%s verdict=%s source=%s model=%s top_p=%.3f n=%d match_ms=%d",
            status, match.verdict, match.match_source, match.model_version,
            match.candidates[0].p if match.candidates else 0.0, len(picked), (time.perf_counter() - start) * 1000,
        )
        if status is ClinicStatus.CONFIRMED:
            return await self._confirmed(picked[0].record, ad_name, lang)
        if status is ClinicStatus.CANDIDATES:
            if match.verdict == "brand_confirm":
                question = ja.BRANCH_QUESTION
            elif match.verdict == "ask":  # maybe: ML이 고른 순서 그대로(재정렬 없음)
                question, picked = ja.MAYBE_QUESTION, picked[:MAX_CANDIDATES]
            else:
                question = ja.CANDIDATE_QUESTION
                picked = (await self._rerank(reading, picked))[:MAX_CANDIDATES]  # 재정렬은 CLINIC_LLM_RERANK=true일 때만(ranker)
            return ClinicResult(
                status=status, ad_name=ad_name, candidates=candidate_buttons(picked), question=question, reading=reading,
                none_label=ja.NONE_LABEL, none_reply=ja.RETRY_PROMPT,
            )
        return ClinicResult(status=status, ad_name=ad_name, card=not_found_card(), question=ja.RETRY_PROMPT)

    async def _confirmed(self, record: ClinicRecord, ad_name: str | None, lang: Lang) -> ClinicResult:
        translated = await self._translate(record, lang)
        card = confirmed_card(record, ad_name, translated=translated)
        return ClinicResult(status=ClinicStatus.CONFIRMED, ad_name=ad_name, clinic=record, card=card)

    # 아래 LLM 단계는 실패해도 흐름을 막지 않는다: 건너뛰고 원래 값으로 진행.

    async def _koreanize(self, reading: AdReading) -> AdReading:
        if self._koreanizer is None or reading.name_ko:
            return reading
        try:
            name_ko, region_ko = await asyncio.to_thread(self._koreanizer.to_korean, reading.clinic_name, reading.region_hint)
        except Exception:
            log.warning("clinic 한글화 실패, 원문으로 검색", exc_info=True)
            return reading
        return reading.model_copy(update={"name_ko": name_ko, "region_ko": reading.region_ko or region_ko})

    async def _rerank(self, reading: AdReading, candidates: list[MatchCandidate]) -> list[MatchCandidate]:
        top = candidates[:RERANK_K]
        if self._ranker is None or len(top) < 2:
            return candidates
        try:
            order = await asyncio.to_thread(self._ranker.rerank, reading, top)
        except Exception:
            log.warning("clinic 재정렬 실패, 원래 순서 유지", exc_info=True)
            return candidates
        by_id = {c.id: c for c in top}
        first = [by_id[i] for i in dict.fromkeys(order) if i in by_id]  # 입력에 없는 id는 버림
        return first + [c for c in candidates if c not in first]  # 빠진 후보는 원래 순서로 뒤에

    async def _translate(self, record: ClinicRecord, lang: Lang) -> dict[str, str]:
        if self._translator is None:
            return {}
        texts = {k: getattr(record, k) for k in TRANSLATED}
        try:
            out = await asyncio.to_thread(self._translator.translate, texts, lang)
        except Exception:
            log.warning("clinic 번역 실패, 원문 표시", exc_info=True)
            return {}
        return {k: v for k, v in out.items() if k in texts and isinstance(v, str) and v.strip()}
