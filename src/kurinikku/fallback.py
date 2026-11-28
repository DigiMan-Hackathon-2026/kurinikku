"""ml 모듈이 없을 때 쓰는 MlClient 폴백 (docs/integration_plan.md 4장).

공공데이터 CSV(CP949)를 서울만 미리 조인해 SQLite 하나로 만들고, 이름은 FTS5 trigram으로 찾는다.
ponytail: 점수 p는 보정되지 않은 휴리스틱이다. ml이 배포되면 CLINIC_ML_FACTORY로 교체하고 이 모듈은 오프라인 개발·eval용으로 남긴다.
"""

import csv
import difflib
import re
import sqlite3
import unicodedata
from collections import Counter
from collections.abc import Iterator
from datetime import date
from fnmatch import fnmatch
from pathlib import Path

from kurinikku._ml_contract import ClinicRecord, MatchCandidate, MatchResult, Thresholds

SUFFIXES = ("의원", "병원", "클리닉", "clinic")
SEARCH_LIMIT = 50  # FTS에서 가져와 점수를 매길 후보 수
TOP_K = 10  # MatchResult에 담는 후보 수
THRESHOLDS = Thresholds(confirm=0.9)  # 임시값. scripts/eval.py 결과로 다시 정한다
BELOW_CONFIRM = 0.89  # 확인할 수 없는 후보의 점수 상한
MODEL_VERSION = "sqlite-fallback"

SCHEMA = """
create table meta(key text primary key, value text);
create table clinics(
    id text primary key, name text, name_norm text, kind text, district text, dong text, address text,
    opened_on text, surgery_rooms integer, inpatient_beds integer, is_registered integer, main_dept text
);
create virtual table clinics_fts using fts5(id unindexed, name_norm, tokenize='trigram');
"""


def normalize(name: str) -> str:
    """'(VOM) 봄안과 의원' → 'vom봄안과'. 공백·기호를 지우고 괄호 안 글자는 남긴다. 끝의 의원·병원 등은 뗀다."""
    s = re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", name).lower())
    for suffix in SUFFIXES:
        if s.endswith(suffix) and len(s) > len(suffix):
            return s[: -len(suffix)]
    return s


def kind_suffix(name: str) -> str:
    """'바른병원' → '병원', '한의원'·'OO의원' → '의원', 그 외 ''. normalize()가 떼는 접미사 중 기관 종류를 가르는 것만 본다.

    클리닉·clinic은 종류를 알려 주지 않는다(「OO클리닉」 광고의 공식 명칭은 보통 「OO의원」).
    """
    s = re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", name))
    return next((k for k in ("병원", "의원") if s.endswith(k)), "")


def score(query_norm: str, cand_norm: str, region_hint: str | None, cand_district: str, cand_dong: str) -> float:
    """0~1. gate가 이 값으로 확인(>= THRESHOLDS.confirm) / 후보(>= 0.5) / 없음을 가른다.

    query_norm, cand_norm은 normalize()를 거친 이름. region_hint는 한글 지역(예: '강남', '명동') 또는 None.
    확인은 '이름이 정확히 같고, 광고 지역이 있으면 구·동에 들어 있을 때'만. 아니면 확인 바로 아래로 묶어 후보로 묻는다.
    ponytail: 지역은 문자열 포함만 본다. 생활권과 구가 어긋나면(강남역↔서초구) 후보로 떨어진다. 부족하면 역 좌표로.
    """
    p = difflib.SequenceMatcher(None, query_norm, cand_norm).ratio()
    region = _region(region_hint)
    if query_norm != cand_norm or (region and region not in cand_district + cand_dong):
        p = min(p, BELOW_CONFIRM)
    return p


def _region(region_hint: str | None) -> str:
    """'서울 강남역' → '강남'. 넓은 지역(서울)과 끝의 '역'은 비교에서 뺀다."""
    region = re.sub(r"[\W_]|서울특별시|서울시|서울", "", unicodedata.normalize("NFKC", region_hint or ""))
    return region.removesuffix("역")


def main_dept(name: str, kind: str, specialists: dict[str, int]) -> str:
    """주 진료과목 하나. ML 명단의 규칙(표시과목 기준)을 우리 자료로 흉내 낸다.

    ML: 이름에 '성형'이 있거나 성형외과만 있으면 성형외과, 피부과가 있거나 이름에 '피부'가 있으면 피부과, 아니면 일반의.
    우리 자료에는 표시과목이 없어 전문의가 있는 과목을 표시과목으로 본다. ML처럼 의원은 이 두 과가 아니면 일반의.
    ML 명단 밖의 병원·치과·한의원 등은 전문의가 가장 많은 과목(없으면 첫 과목).
    """
    has = {d for d, n in specialists.items() if n > 0}
    if "성형" in name or ("성형외과" in has and "피부과" not in has):
        return "성형외과"
    if "피부" in name or "피부과" in has:
        return "피부과"
    if kind == "의원":
        return "일반의"
    return max(has, key=lambda d: specialists[d]) if has else next(iter(specialists), "")


# ---- 빌드 (scripts/build_index.py가 부름) ----


def _rows(path: Path) -> Iterator[dict[str, str]]:
    with path.open(encoding="cp949", newline="") as f:
        yield from csv.DictReader(f)


def _int(value: str) -> int:
    return int(value or 0)


def _one(data_dir: Path, pattern: str) -> Path:
    # macOS는 한글 파일 이름을 NFD로 저장해 NFC 패턴 glob이 맞지 않는다. 이름을 NFC로 바꿔 비교.
    found = sorted(p for p in data_dir.iterdir() if fnmatch(unicodedata.normalize("NFC", p.name), pattern))
    if not found:
        raise FileNotFoundError(f"{data_dir}/{pattern}")
    return found[-1]


def build(data_dir: Path, db_path: Path) -> int:
    """data_dir의 CSV로 db_path를 새로 만든다. 서울 기관 수를 돌려준다."""
    hospitals = _one(data_dir, "1.병원정보서비스*.csv")
    m = re.search(r"\((\d{4})\.(\d{1,2})\.\)", unicodedata.normalize("NFC", hospitals.name))
    if not m:
        raise ValueError(f"파일 이름에서 기준월을 찾지 못함: {hospitals.name}")
    ref_date = date(int(m[1]), int(m[2]), 1)

    seoul = {r["암호화요양기호"]: r for r in _rows(hospitals) if r["시도코드명"] == "서울"}
    norm = {i: normalize(r["요양기관명"]) for i, r in seoul.items()}
    facilities = {
        r["암호화요양기호"]: (_int(r["수술실병상수"]), _int(r["일반입원실상급병상수"]) + _int(r["일반입원실일반병상수"]))
        for r in _rows(_one(data_dir, "3.*시설정보*.csv"))
        if r["암호화요양기호"] in seoul
    }
    # 유치기관 현황에는 기관 ID가 없어 서울·정규화 이름으로 붙인다. 같은 이름이 둘 이상이면 어느 지점인지 몰라 NULL.
    # 이름이 안 맞는 것은 '미등록'이 아니라 '붙이지 못함'(표기 차이일 수 있음)이라 False가 아니라 NULL.
    registered = {normalize(r["상호명"]) for r in _rows(_one(data_dir, "*외국인환자 유치기관 현황*.csv")) if r["지역"] == "서울" and r["상태"] == "유지"}
    same_name = Counter(norm.values())
    specialists: dict[str, dict[str, int]] = {}  # 주 진료과목을 정하는 데만 쓰고 저장하지 않는다
    for r in _rows(_one(data_dir, "5.*진료과목정보*.csv")):
        if r["암호화요양기호"] in seoul:
            specialists.setdefault(r["암호화요양기호"], {})[r["진료과목코드명"]] = _int(r["과목별 전문의수"])

    db_path.unlink(missing_ok=True)
    with sqlite3.connect(db_path) as db:
        db.executescript(SCHEMA)
        db.execute("insert into meta values ('ref_date', ?)", (ref_date.isoformat(),))
        for i, r in seoul.items():
            n = norm[i]
            is_registered = True if same_name[n] == 1 and n in registered else None
            surgery, beds = facilities.get(i, (None, None))
            dept = main_dept(r["요양기관명"], r["종별코드명"], specialists.get(i, {}))
            db.execute(
                "insert into clinics values (?,?,?,?,?,?,?,?,?,?,?,?)",
                (i, r["요양기관명"], n, r["종별코드명"], r["시군구코드명"], r["읍면동"], r["주소"], r["개설일자"] or None, surgery, beds, is_registered, dept),
            )
            db.execute("insert into clinics_fts values (?, ?)", (i, n))
    return len(seoul)


# ---- 질의 ----


class SqliteMl:
    """MlClient 구현. 읽기 전용으로 열어 asyncio.to_thread의 여러 스레드에서 같이 쓴다."""

    def __init__(self, db_path: str | Path):
        if not Path(db_path).exists():
            raise FileNotFoundError(f"{db_path} 없음: uv run python scripts/build_index.py 로 먼저 만드세요")
        self._db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._ref_date = date.fromisoformat(self._db.execute("select value from meta where key='ref_date'").fetchone()[0])

    def match_clinic(
        self, name: str, region: str | None, station: str | None, name_ko: str | None = None, region_ko: str | None = None
    ) -> MatchResult:
        # 명단이 한국어라 한글 표기를 먼저 쓴다. ponytail: station은 쓰지 않는다(역-주소 데이터 없음). ML 모델이 역 좌표를 다룬다.
        q, region = normalize(name_ko or name), region_ko or region
        rows = self._search(q) if q else []
        kind = kind_suffix(name_ko or name)
        scored = sorted(((self._score(q, kind, region, r), r) for r in rows), key=lambda x: x[0], reverse=True)
        if sum(p >= THRESHOLDS.confirm for p, _ in scored) > 1:  # 같은 이름 지점이 여럿이면 어느 곳인지 묻는다
            scored = [(min(p, BELOW_CONFIRM), r) for p, r in scored]
        candidates = [MatchCandidate(id=r["id"], p=round(p, 4), record=self._record(r)) for p, r in scored[:TOP_K]]
        return MatchResult(candidates=candidates, match_source="code", thresholds=THRESHOLDS, model_version=f"{MODEL_VERSION}-{self._ref_date:%Y.%m}")

    @staticmethod
    def _score(q: str, kind: str, region: str | None, r: sqlite3.Row) -> float:
        p = score(q, r["name_norm"], region, r["district"], r["dong"])
        # normalize가 의원·병원을 떼므로 「바른병원」과 「바른의원」이 같은 이름이 된다. 종류가 다르면 확인하지 않는다
        if kind and (other := kind_suffix(r["name"])) and other != kind:
            p = min(p, BELOW_CONFIRM)
        return p

    def get_clinic(self, clinic_id: str) -> ClinicRecord | None:
        row = self._db.execute("select * from clinics where id = ?", (clinic_id,)).fetchone()
        return self._record(row) if row else None

    def _search(self, q: str) -> list[sqlite3.Row]:
        if len(q) < 3:  # trigram은 3자 미만 검색어를 지원하지 않는다
            like = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            # 짧은 이름(바른·연세)은 수백 곳에 걸린다. 정확히 같은 이름, 짧은 이름 순으로 잘라야 정답이 남는다
            return self._db.execute(
                r"select * from clinics where name_norm like ? escape '\' order by name_norm = ? desc, length(name_norm) limit ?",
                (f"%{like}%", q, SEARCH_LIMIT),
            ).fetchall()
        # 검색어의 trigram 중 하나라도 겹치면 후보. bm25가 흔한 조각(성형외·형외과)보다 드문 조각을 앞에 둔다.
        grams = dict.fromkeys(q[i : i + 3] for i in range(len(q) - 2))
        expr = " OR ".join('"' + g.replace('"', '""') + '"' for g in grams)
        return self._db.execute(
            "select c.* from clinics_fts f join clinics c on c.id = f.id where clinics_fts match ? order by f.rank limit ?",
            (expr, SEARCH_LIMIT),
        ).fetchall()

    def _record(self, r: sqlite3.Row) -> ClinicRecord:
        return ClinicRecord(
            id=r["id"],
            name=r["name"],
            district=r["district"],
            dong=r["dong"],
            address=r["address"],
            kind=r["kind"],
            departments=[r["main_dept"]] if r["main_dept"] else [],
            opened_on=date.fromisoformat(r["opened_on"]) if r["opened_on"] else None,
            is_registered=None if r["is_registered"] is None else bool(r["is_registered"]),
            surgery_rooms=r["surgery_rooms"],
            inpatient_beds=r["inpatient_beds"],
            ref_date=self._ref_date,
        )
