"""DigiMan clinic 모듈. 공개 함수는 ClinicService.handle_clinic_photo, select_clinic (TRD 7장)."""

from clinic.contracts import ClinicCard, ClinicResult, ClinicStatus
from clinic.service import ClinicService

__all__ = ["ClinicCard", "ClinicResult", "ClinicService", "ClinicStatus"]
