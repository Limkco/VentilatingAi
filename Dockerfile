FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY deploy ./deploy
RUN useradd --create-home --uid 10001 vai && mkdir -p /data && chown -R vai:vai /app /data
USER vai

CMD ["python", "-m", "ventilating_ai.coordinator"]
