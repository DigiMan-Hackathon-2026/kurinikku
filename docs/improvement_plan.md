# 개선 계획 (2026-11-28 코드 리뷰)

리뷰어 세 명(코드 품질, FastAPI 운영, 조용한 실패)의 지적 중 코드에서 직접 확인한 것만 담았습니다. 범위는 가이드 질문에서 고른 세 묶음이고, 지연·용량(전체 마감 시간, 스레드 풀, Gemini 타임아웃)은 이번 범위에서 뺐습니다(마감은 호출하는 쪽 타임아웃에 맡김).

우선순위 기준은 decision.md의 첫 원칙, **틀린 클리닉이나 틀린 사실을 확인으로 보여 주지 않는다**입니다.

## 1단계. 틀린 확인 막기 (완료)

16장 eval(SQLite 폴백, 번역 끔): 틀린 확인 0, 확인 5/12, 1위 정답 9/12. 1위가 바뀐 3장은 옛 점수와 새 점수의 순위가 같아 이번 변경이 아니라 VLM 읽기 차이(예: 「id 明洞」처럼 지역이 이름에 붙음, 같은 이름 지점 3곳 동점)였다. 명단 재생성 후 등록 여부: 등록 2,147 / 모름 17,785 (이전 미등록 13,136이 모름으로).

| # | 문제 (위치) | 고칠 방법 | 확인할 테스트 |
|---|---|---|---|
| 1-1 | ML 응답의 행 하나가 깨지면(`ykiho` 없음, 날짜 형식 다름 등) 응답 전체를 실패로 보고 SQLite 폴백으로 간다. 폴백은 이름이 정확히 같으면 확인을 낸다 (`ml_http.py` `match_clinic`·`_record`) | **깨진 행만 버리고 ML 판정은 유지**(가이드 답). 폴백은 연결 오류·타임아웃·알 수 없는 `card_code`일 때만. 날짜는 `_date()` 도우미로 `YYYY-MM-DD`만 받고 아니면 None | 깨진 행 하나 + `candidates` 응답 → 폴백 호출 없음, 나머지 행 유지 |
| 1-2 | `normalize()`가 끝의 의원·병원·클리닉을 떼서, 광고의 「OO병원」이 명단의 「OO의원」과 p=1.0으로 확인된다 (`fallback.py` `normalize`·`score`) | 뗀 접미사가 서로 다르면 `BELOW_CONFIRM`으로 묶어 후보로만 | 「바른병원」 → 「바른의원」은 확인 아님 |
| 1-3 | 정규화 후 1~2자 이름(바른, 연세, 미소)은 `LIKE … LIMIT 50`에 정렬이 없어 정확히 같은 기관이 잘린다 (`fallback.py` `_search`) | `order by (name_norm = ?) desc, length(name_norm)` 후 limit | 「바른의원」 검색 결과 1위가 정확 일치 |
| 1-4 | 폴백에서 LLM이 만든 `name_ko`가 다른 실제 기관 이름과 우연히 같으면 p=1.0 확인 | LLM이 만든 `name_ko`로만 맞은 경우는 `BELOW_CONFIRM`으로 묶음(광고 원문·VLM이 읽은 한글명은 그대로) | 원문 불일치 + LLM 한글명 일치 → 후보 |
| 1-5 | 등록 명단과 이름 매칭이 안 되면 `is_registered=False`로 저장되어 API `clinic` 필드에 '미등록'처럼 보인다. 카드는 '확인하지 못함'으로 안전 (`fallback.py` build) | 이름이 명단에 없으면 NULL(확인 못 함)으로 저장. 목록에 있을 때만 True | build 후 매칭 안 된 기관은 None |

## 2단계. 오류·계약 구멍 막기 (완료)

`clinic_name` 상한은 200이 아니라 2000자로 했다. line-agent가 OCR 전문(2000자 이하)을 `clinic_name`에 넣기 때문이다. 사진이 아닌 JSON 요청은 본문 64KB로 제한했다.

메인은 "항상 200 + `ClinicResult`"를 믿고 `status`만 봅니다(README). 이 약속이 깨지는 곳들입니다.

| # | 문제 (위치) | 고칠 방법 |
|---|---|---|
| 2-1 | VLM이 `"ad_text": null`을 주면 `ValidationError` → 읽을 수 있는 광고가 ERROR (`contracts.py` `AdReading.ad_text: str`). 재현 확인 | `ad_text: str \| None = None`, 쓰는 곳은 `or ""` |
| 2-2 | 전역 예외 처리기가 없어 카드 조립·gate의 예외가 평문 500 (`api.py`) | `exception_handler(Exception)` → 로그 + `ClinicResult(status=ERROR)` 200 |
| 2-3 | 잘못된 `Content-Length` 헤더 → Guard 안에서 `ValueError` 500 (`api.py` Guard) | try/except → 400 |
| 2-4 | 미래 개설일은 「開院1か月未満」, 1900년 같은 자리표시 값은 「126年目」 (`card.py` `opening_period`) | 오늘 이후이거나 1950년 이전이면 `NO_INFO` |
| 2-5 | 주소가 비면 카드 주소 칸이 빈칸 (`ml_http.py` `_record`, `card.py`) | 빈 주소는 `NO_INFO`, 이름이 빈 행은 1-1에서 버림 |
| 2-6 | 입력 길이 제한이 없어 큰 `clinic_name`이 ML·LLM 프롬프트로 그대로 간다 (`contracts.py`, `api.py` `SelectRequest`) | `Field(max_length=…)`: 이름·지역 200, `ad_text` 5000, `candidate_id` 64 |

## 3단계. 관측·정리 (완료)

판정 로그가 보이도록 앱 시작 시 `logging.basicConfig(INFO)`를 둔다(uvicorn은 자기 로거만 설정). 시설정보(수술실·병상)를 빼면서 명단 생성은 시설정보 CSV를 더는 읽지 않는다.

| # | 할 일 |
|---|---|
| 3-1 | 요청마다 INFO 한 줄: status, ML verdict, 출처(ML/폴백), 1위 p, 후보 수, 걸린 시간. **광고 글자는 남기지 않음**(ML README 권고). `select`가 우리 명단(get_clinic)으로 카드를 만든 경우도 출처로 남김 |
| 3-2 | VLM 응답 파싱 실패 로그에 pydantic 오류 원문(`input_value`=광고 글자)이 들어가지 않게 예외 종류만 기록 (`service.py` identify_from_image) |
| 3-3 | compose: clinic은 ML이 건강하지 않아도 시작(`depends_on: service_started`, 가이드 답) + `restart: unless-stopped`. 그동안은 SQLite 폴백으로 동작 |
| 3-4 | OpenAPI에 401·413·415 응답 표시, 다시 생성(`scripts/export_openapi.py`) |
| 3-5 | 정리: 쓰지 않는 `surgery_rooms`·`inpatient_beds`, `reader._post_json`·`message_text`를 `ml_http`·`llm`이 가져다 쓰는 비공개 import를 작은 `_http.py`로 |
| 3-6 | 테스트 추가: `_rerank` 병합(빠진 id·중복), Guard 잘못된 헤더, `fit()` 자르기. 1·2단계 항목의 테스트는 각 수정과 함께 |

## 하지 않는 것

- 전체 마감 시간·VLM 동시 실행 제한·Gemini 타임아웃(가이드 답: 호출 쪽 타임아웃에 맡김). line-agent는 사진 경로가 아니라 `identify-reading`만 쓰므로 지금은 VLM 지연을 겪지 않습니다.
- 번역 주소의 숫자 검증(리뷰 제안). 한국어 원문이 항상 앞에 있어(D8) 택시·간판 확인은 원문으로 합니다. 필요하면 3단계 뒤에 다시 봅니다.
- '되묻기' 처리(D27, ML 쪽 개선).

## 진행 방식

단계마다 로컬 커밋, 테스트 통과 후 다음 단계. 1단계는 SQLite 명단을 다시 만들어야 하므로(1-5) 끝나면 `scripts/build_index.py`를 다시 돌리고 16장 평가(틀린 확인 0 유지)를 확인합니다.
