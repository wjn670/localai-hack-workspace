# Intel's DL Streamer image plus the one Python package of ours it lacks.
ARG BASE
FROM ${BASE}
ARG BASE_USER
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3-yaml && rm -rf /var/lib/apt/lists/*
USER ${BASE_USER}
