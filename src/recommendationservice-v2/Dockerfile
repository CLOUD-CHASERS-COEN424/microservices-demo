# Copyright 2026 Concordia University COEN 424 / COEN 6313 Project
# Dockerfile for RecommendationService v2 with NVIDIA tool calling and Cloud Firestore

ARG BUILDPLATFORM=linux/amd64
FROM --platform=$BUILDPLATFORM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /install
COPY recommendationservice-v2/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM --platform=$BUILDPLATFORM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app/recommendationservice-v2

COPY --from=builder /install /usr/local
COPY recommendationservice-v2/ .
COPY recommendationservice/ranking.py /app/recommendationservice/ranking.py

# Run as non-root user (UID 1000) to match Kubernetes securityContext
RUN useradd -u 1000 -m appuser && chown -R 1000:1000 /app/recommendationservice-v2
USER 1000

ENV PORT="8080"
ENV HTTP_PORT="8081"
EXPOSE 8080 8081

ENTRYPOINT ["python", "recommendation_server.py"]
