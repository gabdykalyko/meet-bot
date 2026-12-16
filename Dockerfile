# The base image is pinned by digest; Dependabot (docker) moves it. It runs as root on purpose: the production
# volume /data and meet.db in it were created by root, so a non-root user couldn't write them without a chown there.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY bot.py .
ENV DB_PATH=/data/meet.db
VOLUME /data
CMD ["python", "bot.py"]
