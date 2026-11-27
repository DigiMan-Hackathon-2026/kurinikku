"""ml 저장소가 소유할 계약의 임시 사본 (TRD 7장 도구 표).

shortcut: ml 저장소가 계약을 배포하기 전까지 clinic이 대신 정의한다. ml 배포 시 이 모듈을 지우고 import를 ml로 바꾼다.
"""

from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class ClinicRecord(BaseModel):
    """공식 명단의 클리닉 한 곳 (심평원 개설현황 + 유치기관 미리 조인)."""

    id: str
    name: str
    district: str
    kind: str
    departments: list[str]
    opened_on: date | None
    is_registered: bool | None  # None = 유치기관 목록과 조인하지 못함
    ref_date: date


class MatchCandidate(BaseModel):
    id: str
    p: float = Field(ge=0, le=1)
    record: ClinicRecord


class Thresholds(BaseModel):
    confirm: float = Field(ge=0, le=1)  # 확인 기준 (현재 병원 0.93)
    candidate: float = Field(default=0.5, ge=0, le=1)  # 이 미만은 확인하지 못함


class MatchResult(BaseModel):
    candidates: list[MatchCandidate]  # p 내림차순
    match_source: Literal["code", "model"]
    thresholds: Thresholds
    model_version: str


class MlClient(Protocol):
    def match_clinic(self, name: str, region: str | None, station: str | None) -> MatchResult: ...

    def get_clinic(self, clinic_id: str) -> ClinicRecord | None: ...
