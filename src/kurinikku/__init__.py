"""DigiMan 클리닉 모듈 kurinikku. 공개 진입점은 ClinicService.identify_from_image / identify_from_reading / select (docs/integration_plan.md)."""

from kurinikku.contracts import AdReading, ClinicCard, ClinicResult, ClinicStatus, Lang
from kurinikku.service import ClinicService

__all__ = ["AdReading", "ClinicCard", "ClinicResult", "ClinicService", "ClinicStatus", "Lang"]
