FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core fonts-noto-color-emoji fonts-inter \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY prompts ./prompts

RUN useradd -m pipeline && mkdir -p /app/data && chown -R pipeline /app
USER pipeline
VOLUME ["/app/data"]

# Default: Slack bot (Socket Mode) + scheduled pipeline runs
CMD ["python", "-m", "app", "serve"]
