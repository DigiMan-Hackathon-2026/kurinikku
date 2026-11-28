from datetime import date

from kurinikku._ml_contract import ClinicRecord, MatchCandidate, MatchResult, Thresholds


def record(id: str = "C1", name: str = "데이뷰의원", is_registered: bool | None = True, specialists: dict[str, int] | None = None) -> ClinicRecord:
    return ClinicRecord(
        id=id,
        name=name,
        district="강남구",
        dong="신사동",
        address="서울특별시 강남구 도산대로 118",
        kind="의원",
        departments=["피부과"],
        specialists=specialists or {},
        opened_on=date(2019, 3, 2),
        is_registered=is_registered,
        ref_date=date(2025, 12, 31),
    )


def match(*ps: float, confirm: float = 0.93, verdict=None) -> MatchResult:
    return MatchResult(
        candidates=[MatchCandidate(id=f"C{i}", p=p, record=record(f"C{i}", f"의원{i}")) for i, p in enumerate(ps, 1)],
        match_source="model",
        thresholds=Thresholds(confirm=confirm),
        model_version="fake",
        verdict=verdict,
    )


class FakeMl:
    """고정 응답을 돌려주는 가짜 ml (MlClient 형태)."""

    def __init__(self, result: MatchResult | None = None, records: dict[str, ClinicRecord] | None = None):
        self.result = result or match()
        self.records = records or {}
        self.calls: list[tuple] = []

    def match_clinic(self, name, region, station, name_ko=None, region_ko=None):
        self.calls.append(("match_clinic", name, region, station))
        self.korean = (name_ko, region_ko)
        return self.result

    def get_clinic(self, clinic_id):
        self.calls.append(("get_clinic", clinic_id))
        return self.records.get(clinic_id)
