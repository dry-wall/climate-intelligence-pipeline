FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scripts/ ./scripts/

ENV PORT=8080
EXPOSE 8080

CMD exec functions-framework --target=ingest --source=scripts/main.py --port=${PORT}