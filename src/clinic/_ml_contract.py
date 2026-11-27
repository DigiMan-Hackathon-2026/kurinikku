"""ml 저장소가 소유할 계약의 임시 사본 (TRD 7장 도구 표).

shortcut: ml 저장소가 계약을 배포하기 전까지 clinic이 대신 정의한다. ml 배포 시 이 모듈을 지우고 import를 ml로 바꾼다.
"""

from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class ClinicRecord(BaseModel):
    """공식 명단의 클리닉 한 곳 (심평원 병원정보서비스·진료과목정보 + 유치기관 현황 미리 조인)."""

    id: str
    name: str
    district: str  # 시군구
    dong: str  # 읍면동, 같은 이름 지점 구분용
    address: str  # 상세 주소
    kind: str
    departments: list[str]  # 심평원 진료과목정보의 진료과목
    specialists: dict[str, int] = {}  # 진료과목별 전문의 수 (0명 과목도 포함)
    opened_on: date | None
    is_registered: bool | None  # 유치기관 현황 상태 '유지'만 True. None = 조인하지 못함
    surgery_rooms: int | None = None  # 심평원 시설정보 수술실 병상 수. None = 시설정보 없음
    inpatient_beds: int | None = None  # 일반입원실 병상 수 합계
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
