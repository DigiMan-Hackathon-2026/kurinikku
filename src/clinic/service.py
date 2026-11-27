"""공개 함수 handle_clinic_photo, select_clinic (TRD 2·7장). 상태를 저장하지 않는다."""

import logging

from clinic import templates_ja as ja
from clinic._ml_contract import MlClient
from clinic.card import candidate_buttons, confirmed_card, not_found_card
from clinic._ml_contract import ClinicRecord
from clinic.ad_field import ad_field
from clinic.contracts import ClinicResult, ClinicStatus
from clinic.gate import gate
from clinic.reader import ClinicAdReader

log = logging.getLogger(__name__)


class ClinicService:
    def __init__(self, reader: ClinicAdReader, ml: MlClient):
        self._reader = reader
        self._ml = ml

    @staticmethod
    def _confirmed(record: ClinicRecord, ad_name: str | None, field: str | None) -> ClinicResult:
        card = confirmed_card(record, ad_name, field)
        return ClinicResult(status=ClinicStatus.CONFIRMED, ad_name=ad_name, clinic=record, card=card)

    def handle_clinic_photo(self, image: bytes, mime_type: str = "image/jpeg") -> ClinicResult:
        try:
            reading = self._reader.read(image, mime_type)
            if not reading.clinic_name:
                return ClinicResult(status=ClinicStatus.READ_FAILED)
            match = self._ml.match_clinic(reading.clinic_name, reading.region_hint, reading.station_hint)
        except Exception:
            log.exception("clinic 인식·매칭 실패")
            return ClinicResult(status=ClinicStatus.ERROR)

        ad_name, field = reading.clinic_name, ad_field(reading.treatment, reading.ad_text)
        status, picked = gate(match)
        if status is ClinicStatus.CONFIRMED:
            return self._confirmed(picked[0].record, ad_name, field)
        if status is ClinicStatus.CANDIDATES:
            return ClinicResult(status=status, ad_name=ad_name, candidates=candidate_buttons(picked), question=ja.CANDIDATE_QUESTION)
        return ClinicResult(status=status, ad_name=ad_name, card=not_found_card())

    def select_clinic(self, candidate_id: str, ad_name: str | None = None, field: str | None = None) -> ClinicResult:
        """후보 버튼(postback)으로 고른 곳. 사용자가 직접 고른 것이므로 확인 카드로 보여 준다.

        상태를 저장하지 않으므로 광고 이름과 분야는 웹훅이 postback 데이터에 실어 다시 넘긴다.
        """
        try:
            record = self._ml.get_clinic(candidate_id)
        except Exception:
            log.exception("clinic 후보 조회 실패")
            return ClinicResult(status=ClinicStatus.ERROR)
        if record is None:
            return ClinicResult(status=ClinicStatus.NOT_FOUND, card=not_found_card())
        return self._confirmed(record, ad_name, field)
