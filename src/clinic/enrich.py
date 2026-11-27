"""병원정보서비스 보강 (TRD 7장 enrich_clinic). 확정된 클리닉 1건의 전문의 수만 가져온다.

키(HIRA_API_KEY)가 없으면 만들지 않으므로 호출하지 않는다. 2초를 넘기거나 실패하면 None → 카드에서 항목 숨김.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from clinic._ml_contract import ClinicRecord

log = logging.getLogger(__name__)
TIMEOUT_S = 2.0  # TRD 9장 후처리 예산
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hira")


class HiraEnricher:
    def __init__(self, api_key: str):
        self._api_key = api_key

    @classmethod
    def from_env(cls) -> "HiraEnricher | None":
        key = os.environ.get("HIRA_API_KEY")
        return cls(key) if key else None

    def specialists(self, record: ClinicRecord) -> dict[str, int] | None:
        """진료과목별 전문의 수. 실패·지연은 모두 None."""
        future = _pool.submit(self._fetch, record)
        try:
            return future.result(timeout=TIMEOUT_S) or None
        except FutureTimeout:
            log.warning("병원정보서비스 2초 초과: %s", record.id)
        except Exception:
            log.warning("병원정보서비스 보강 실패: %s", record.id, exc_info=True)
        return None

    def _fetch(self, record: ClinicRecord) -> dict[str, int]:
        # shortcut: 키 발급 전이라 엔드포인트·응답 필드(전문의 수)를 확인하지 못했다. 키를 받으면 여기만 구현한다 (TRD 열린 질문 4).
        raise NotImplementedError("병원정보서비스 응답 파싱 미구현")
