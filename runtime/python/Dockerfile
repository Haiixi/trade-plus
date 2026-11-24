FROM python:3.12-slim
WORKDIR /app
# psycopg's pure-Python driver needs libpq at runtime; the slim base lacks it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY tradepulse_runtime ./tradepulse_runtime
RUN pip install --no-cache-dir .
ENV PYTHONUNBUFFERED=1
EXPOSE 8080 8091
CMD ["python", "-m", "tradepulse_runtime.strategy_runner.main"]
