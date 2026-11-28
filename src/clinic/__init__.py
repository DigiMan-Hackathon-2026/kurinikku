"""DigiMan clinic 모듈. 공개 진입점은 ClinicService.identify_from_image / identify_from_reading / select (docs/integration_plan.md)."""

from clinic.contracts import AdReading, ClinicCard, ClinicResult, ClinicStatus, Lang
from clinic.service import ClinicService

__all__ = ["AdReading", "ClinicCard", "ClinicResult", "ClinicService", "ClinicStatus", "Lang"]
