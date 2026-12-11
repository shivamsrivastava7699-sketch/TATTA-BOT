FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data

# System dependencies (wheel builds, media/audio bots, git/curl tools)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    git \
    curl \
    ffmpeg \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# Non-root user for running uploaded bot processes safely
RUN groupadd -r sandboxuser && useradd -r -g sandboxuser -d /app/data -s /usr/sbin/nologin sandboxuser

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --upgrade pip setuptools wheel && \
    pip install -r /app/requirements.txt

COPY HOSTING.py /app/HOSTING.py

RUN mkdir -p /app/data && chmod 755 /app /app/data

CMD ["python", "-u", "/app/HOSTING.py"]
