"""공개 함수 handle_clinic_photo, select_clinic (TRD 2·7장). 상태를 저장하지 않는다."""

import logging

from clinic import templates_ja as ja
from clinic._ml_contract import MlClient
from clinic.card import candidate_buttons, confirmed_card, not_found_card
from clinic._ml_contract import ClinicRecord
from clinic.contracts import ClinicResult, ClinicStatus
from clinic.enrich import HiraEnricher
from clinic.gate import gate
from clinic.reader import ClinicAdReader

log = logging.getLogger(__name__)


class ClinicService:
    def __init__(self, reader: ClinicAdReader, ml: MlClient, enricher: HiraEnricher | None = None):
        self._reader = reader
        self._ml = ml
        self._enricher = enricher  # None이면 보강하지 않음 (키 발급 전 기본)

    def _confirmed(self, record: ClinicRecord) -> ClinicResult:
        specialists = self._enricher.specialists(record) if self._enricher else None
        return ClinicResult(status=ClinicStatus.CONFIRMED, clinic=record, card=confirmed_card(record, specialists))

    def handle_clinic_photo(self, image: bytes, mime_type: str = "image/jpeg") -> ClinicResult:
        try:
            reading = self._reader.read(image, mime_type)
            if not reading.clinic_name:
                return ClinicResult(status=ClinicStatus.READ_FAILED)
            match = self._ml.match_clinic(reading.clinic_name, reading.region_hint, reading.station_hint)
        except Exception:
            log.exception("clinic 인식·매칭 실패")
            return ClinicResult(status=ClinicStatus.ERROR)

        status, picked = gate(match)
        if status is ClinicStatus.CONFIRMED:
            return self._confirmed(picked[0].record)
        if status is ClinicStatus.CANDIDATES:
            return ClinicResult(status=status, candidates=candidate_buttons(picked), question=ja.CANDIDATE_QUESTION)
        return ClinicResult(status=status, card=not_found_card())

    def select_clinic(self, candidate_id: str) -> ClinicResult:
        """후보 버튼(postback)으로 고른 곳. 사용자가 직접 고른 것이므로 확인 카드로 보여 준다."""
        try:
            record = self._ml.get_clinic(candidate_id)
        except Exception:
            log.exception("clinic 후보 조회 실패")
            return ClinicResult(status=ClinicStatus.ERROR)
        if record is None:
            return ClinicResult(status=ClinicStatus.NOT_FOUND, card=not_found_card())
        return self._confirmed(record)
