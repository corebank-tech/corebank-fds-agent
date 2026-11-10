# syntax=docker/dockerfile:1

FROM python:3.11-slim-bookworm

# Keep Python output visible and avoid leaving pip caches in the runtime image.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements-model.txt requirements-api.txt ./
# The selected CPU model does not use XGBoost's optional CUDA collective library.
RUN python -m pip install --no-cache-dir --requirement requirements-api.txt \
    && python -m pip uninstall --yes nvidia-nccl-cu12

# Run the private API with a dedicated user that can only read packaged artifacts.
RUN groupadd --system --gid 10001 fds-agent \
    && useradd --system --uid 10001 --gid fds-agent \
        --home-dir /nonexistent --shell /usr/sbin/nologin fds-agent

COPY --chown=fds-agent:fds-agent fds_agent/__init__.py fds_agent/api.py \
    fds_agent/inference.py fds_agent/investigation.py ./fds_agent/
COPY --chown=fds-agent:fds-agent fds_agent/inference_config.json \
    fds_agent/feature_schema.json ./fds_agent/
COPY --chown=fds-agent:fds-agent \
    fds_agent/data/scale_50k_v1/expanded/model.json \
    fds_agent/data/scale_50k_v1/expanded/training_config.json \
    ./fds_agent/data/scale_50k_v1/expanded/

USER 10001:10001

# This documents the container port; host publication remains a Compose decision.
EXPOSE 8000

CMD ["python", "-m", "uvicorn", "fds_agent.api:app", "--host", "0.0.0.0", "--port", "8000"]
