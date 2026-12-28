# The base image is pinned by digest; Dependabot (docker) moves it. It runs as root on purpose: the production
# volume /data and meet.db in it were created by root, so a non-root user couldn't write them without a chown there.
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY bot.py .
ENV DB_PATH=/data/meet.db
VOLUME /data
CMD ["python", "bot.py"]
