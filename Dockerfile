# 2026-12-02 - 스마트보카 - 학교 서버 배포용 이미지 (VOCA-NFR-005)
# 파일 위치: Dockerfile
# 빌드: docker build .   실행 조건: 0.0.0.0:8080, UID 10001, 쓰기는 /data(/tmp)만, 인터넷 없음, 메모리 1GB
FROM python:3.12-slim

# .pyc를 만들지 않고(/app 쓰기 방지), 로그를 바로 내보낸다
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    DB_PATH=/data/voca.db

WORKDIR /app

# 패키지를 먼저 설치해서 코드만 바뀔 때는 이 층을 다시 쓰게 한다
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY data/books/ data/books/

# 권한 없는 사용자(UID 10001)와 기록 폴더 /data
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data \
    && chown 10001:10001 /data

USER 10001:10001
EXPOSE 8080

# 워커는 1개, 동시 요청은 스레드로 처리한다. 진도를 읽고-고르고-쓰는 앱 잠금(web_app lock)이 한 프로세스 안에서만
# 유효하기 때문이다. 진행 중인 시험은 DB에 있어서 재시작해도 이어진다 (ADR-15, 데이터 설계 v2.0)
CMD ["gunicorn", "--chdir", "src", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--access-logfile", "-", "web_app:create_app()"]
