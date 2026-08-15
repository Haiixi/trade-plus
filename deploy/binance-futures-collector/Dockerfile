FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY runtime/python/pyproject.toml ./pyproject.toml
COPY runtime/python/tradepulse_runtime ./tradepulse_runtime

RUN pip install --no-cache-dir . \
    && useradd --system --uid 10001 --create-home collector \
    && mkdir -p /var/lib/tradepulse-collector \
    && chown collector:collector /var/lib/tradepulse-collector

USER collector

VOLUME ["/var/lib/tradepulse-collector"]

ENTRYPOINT ["tradepulse-crypto-marketdata-collector"]
