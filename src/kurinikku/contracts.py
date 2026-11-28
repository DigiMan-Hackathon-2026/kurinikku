"""clinic이 소유하는 계약 (TRD 7장: 계약은 돌려주는 저장소가 소유)."""

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from kurinikku._ml_contract import ClinicRecord


Lang = Literal["ja"]  # 카드 언어. 고정 문구는 templates_<lang>.py, 지금은 ja만


class AdReading(BaseModel):
    """광고에서 읽은 피처. 메인이 VLM을 직접 부르면(진입점 B) 이 형태로 넘긴다."""

    clinic_name: str | None  # 광고에 적힌 그대로. 못 읽으면 None → READ_FAILED
    name_ko: str | None = None  # 한글 표기 추정 (JK整形外科 → 제이케이성형외과). 없으면 clinic이 LLM으로 채움
    region_hint: str | None = None  # 동네·구 (예: 江南)
    region_ko: str | None = None  # 지역의 한글 표기 (江南 → 강남)
    station_hint: str | None = None  # 역 이름
    treatment: str | None = None
    ad_text: str = ""


class ClinicStatus(StrEnum):
    CONFIRMED = "confirmed"  # ML 확인 → 카드
    CANDIDATES = "candidates"  # ML 후보(앞 3개) 또는 브랜드 확인(지점 최대 12개) 버튼 → select
    NOT_FOUND = "not_found"  # ML 되묻기 → '확인하지 못했습니다' 카드 + 다시 찍기·직접 입력 안내(question)
    READ_FAILED = "read_failed"  # 병원 이름을 읽지 못함 → 웹훅이 되묻기
    ERROR = "error"  # 인식 엔진·ml 오류 → 웹훅은 되묻지 않고 '잠시 후 다시' 안내


class Candidate(BaseModel):
    id: str
    label: str  # 버튼 문구: 기관명・동 (겹치면 도로명), LINE 라벨 20자 이내
    address: str  # 질문 아래 함께 보여 줄 상세 주소


class Fact(BaseModel):
    label: str
    value: str
    source: str | None = None


class ClinicCard(BaseModel):
    """채널 중립 카드. 웹훅이 Flex / HTML로 그린다."""

    title: str
    facts: list[Fact]
    unconfirmed: list[str]
    next_hint: str
    footer: str
    ref_date: date | None


class ClinicResult(BaseModel):
    status: ClinicStatus
    ad_name: str | None = None  # 광고에서 읽은 이름 (공식 명칭과 나란히 보여 줌)
    clinic: ClinicRecord | None = None
    candidates: list[Candidate] = []
    question: str | None = None  # candidates: 버튼 위 질문, not_found: 다시 찍기·직접 입력 안내
    card: ClinicCard | None = None
    # candidates에서만: 메인이 보관했다가 select에 그대로 돌려준다(카드를 ML 응답으로 만들 때 필요, clinic은 상태 비저장 D3)
    reading: AdReading | None = None
