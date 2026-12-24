FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /data/db \
    && chown 10001:10001 /data/db

COPY inbox.py index.html inbox.js test_inbox.py healthcheck.py ./
USER 10001:10001
RUN python test_inbox.py

EXPOSE 1025 8025
STOPSIGNAL SIGINT
HEALTHCHECK --interval=20s --timeout=7s --start-period=5s --retries=3 CMD ["python", "healthcheck.py"]
CMD ["python", "inbox.py", "--container", "--db", "/data/db/inbox.sqlite3", "--demo-if-empty"]
