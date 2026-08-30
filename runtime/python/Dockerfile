FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY tradepulse_runtime ./tradepulse_runtime
RUN pip install --no-cache-dir .
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "tradepulse_runtime.strategy_runner.main"]
