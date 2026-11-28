# chikumyeon-matching ML 서버 (decision.md D21). clinic(kurinikku)과 약 모듈(kusuri)이 함께 부른다.
#
#   docker build --secret id=hf_token,src=$HOME/.cache/huggingface/token -t chikumyeon-ml ml
#   docker run -p 127.0.0.1:8101:8101 chikumyeon-ml          # POST /clinic, POST /drug
#
# 비공개 HF 저장소라 읽기 토큰이 필요하다. 토큰은 빌드 중 secret으로만 쓰고 이미지 레이어에 남기지 않는다.
# 인증 없음(프로토타입, D22): 이 포트를 공용 네트워크에 열지 않는다.

# linux/amd64 고정: arm64에서는 부동소수 차이로 모델 테스트 2건이 기록과 다르게 나온다(1등 이름만 다르고 카드는 같음).
# Apple Silicon에서는 에뮬레이션으로 돈다(테스트 2.5초 → 5초).
FROM --platform=linux/amd64 python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "huggingface_hub[cli]==2.5.0"

ARG ML_REVISION=c8c257d41ebb9def6f0d1ef42aa182b00bc1a3c9  # v1.2.0 (병원 v1.1: 영문 약자 별칭, 확인 기준 0.93)
RUN --mount=type=secret,id=hf_token,required=true \
    HF_TOKEN="$(cat /run/secrets/hf_token)" hf download chikumyeon-team/chikumyeon-matching \
        --revision "$ML_REVISION" --local-dir /ml >/dev/null \
    && rm -rf /ml/.cache

WORKDIR /ml
# 모델 README: 버전을 바꾸면 결과가 달라질 수 있다. requirements.txt 고정 버전 + 예시 서버용 FastAPI
RUN pip install --no-cache-dir -r requirements.txt fastapi==0.165.0 uvicorn==0.54.0
# README의 성능 숫자가 그대로 다시 나와야(통과) 이미지가 만들어진다
RUN python tests/run_tests.py

RUN useradd --create-home --uid 10001 app
USER app
EXPOSE 8101
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8101), 3)"]
CMD ["uvicorn", "examples.server:app", "--host", "0.0.0.0", "--port", "8101"]
