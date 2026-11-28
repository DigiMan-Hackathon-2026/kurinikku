"""공개 진입점 (docs/integration_plan.md 2장). 상태를 저장하지 않고, 실패는 예외 대신 ClinicResult.status로 돌려준다."""

import asyncio
import importlib
import logging
import os
from typing import Protocol

from kurinikku import templates_ja as ja
from kurinikku._ml_contract import ClinicRecord, MatchCandidate, MatchResult, MlClient
from kurinikku.card import TRANSLATED, candidate_buttons, confirmed_card, not_found_card
from kurinikku.contracts import AdReading, ClinicResult, ClinicStatus, Lang
from kurinikku.gate import gate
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
        진입점 B만 쓰는 메인은 with_reader=False로 VLM 설정 없이 만든다.
        """
        from kurinikku.llm import OpenAICompatLlm
        from kurinikku.reader import GeminiAdReader, OpenAICompatAdReader

        reader = None
        if with_reader:
            timeout = float(os.environ.get("CLINIC_VLM_TIMEOUT") or TIMEOUT_MS / 1000)
            reader = GeminiAdReader.from_env() if os.environ.get("CLINIC_VLM") == "gemini" else OpenAICompatAdReader.from_env(timeout)
        if factory := os.environ.get("CLINIC_ML_FACTORY"):
            module, func = factory.split(":")
            ml = getattr(importlib.import_module(module), func)()
        else:
            from kurinikku.fallback import SqliteMl
            from kurinikku.ml_http import TIMEOUT_S, HttpMlClient

            ml = SqliteMl(os.environ.get("CLINIC_DB", "data/clinics.db"))
            if url := os.environ.get("CLINIC_ML_URL"):
                ml = HttpMlClient(url, ml, float(os.environ.get("CLINIC_ML_TIMEOUT") or TIMEOUT_S))
        llm = OpenAICompatLlm.from_env_or_none()
        return cls(reader, ml, ranker=llm, translator=llm, koreanizer=llm)

    async def identify_from_image(self, image: bytes, mime_type: str = "image/jpeg", lang: Lang = "ja") -> ClinicResult:
        """[A] 메인이 이미지를 넘김 → clinic이 VLM을 부른다."""
        try:
            if self._reader is None:
                raise RuntimeError("reader 없이 만든 ClinicService (with_reader=False)")
            reading = await asyncio.to_thread(self._reader.read, image, mime_type)
        except Exception:
            log.exception("clinic 글자 인식 실패")
            return ClinicResult(status=ClinicStatus.ERROR)
        return await self.identify_from_reading(reading, lang)

    async def identify_from_reading(self, reading: AdReading, lang: Lang = "ja") -> ClinicResult:
        """[B] 메인이 VLM을 직접 불러 피처를 넘김."""
        ad_name = (reading.clinic_name or "").strip() or None
        if ad_name is None:
            return ClinicResult(status=ClinicStatus.READ_FAILED)
        reading = await self._koreanize(reading)
        try:
            match = await asyncio.to_thread(
                self._ml.match_clinic, ad_name, reading.region_hint, reading.station_hint, reading.name_ko, reading.region_ko
            )
        except Exception:
            log.exception("clinic 매칭 실패")
            return ClinicResult(status=ClinicStatus.ERROR)

        status, picked = gate(match, await self._rerank(reading, match))
        if status is ClinicStatus.CONFIRMED:
            return await self._confirmed(picked[0].record, ad_name, lang)
        if status is ClinicStatus.CANDIDATES:
            question = ja.BRANCH_QUESTION if match.verdict == "brand_confirm" else ja.CANDIDATE_QUESTION
            return ClinicResult(status=status, ad_name=ad_name, candidates=candidate_buttons(picked), question=question)
        return ClinicResult(status=status, ad_name=ad_name, card=not_found_card())

    async def select(self, candidate_id: str, ad_name: str | None = None, lang: Lang = "ja") -> ClinicResult:
        """후보 버튼(postback)으로 고른 곳. 상태를 저장하지 않으므로 광고 이름은 메인이 postback에 실어 다시 넘긴다."""
        try:
            record = await asyncio.to_thread(self._ml.get_clinic, candidate_id)
        except Exception:
            log.exception("clinic 후보 조회 실패")
            return ClinicResult(status=ClinicStatus.ERROR)
        if record is None:
            return ClinicResult(status=ClinicStatus.NOT_FOUND, card=not_found_card())
        return await self._confirmed(record, ad_name, lang)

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

    async def _rerank(self, reading: AdReading, match: MatchResult) -> list[str] | None:
        status, _ = gate(match)
        # 없음이면 부를 이유가 없고, 브랜드 확인은 지점 고르기라 광고만으로 순서를 정할 수 없다
        if self._ranker is None or status is ClinicStatus.NOT_FOUND or match.verdict == "brand_confirm":
            return None
        top = (match.candidates if match.verdict else sorted(match.candidates, key=lambda c: c.p, reverse=True))[:RERANK_K]
        if len(top) < 2:
            return None
        try:
            return await asyncio.to_thread(self._ranker.rerank, reading, top)
        except Exception:
            log.warning("clinic 재정렬 실패, 점수 순서 유지", exc_info=True)
            return None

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
