FROM python:3.13-slim

WORKDIR /app

COPY pyproject.toml constraints.txt ./
COPY gateway ./gateway
COPY measure ./measure

RUN pip install --no-cache-dir -c constraints.txt .

ENV PORT=8080

CMD ["sh", "-c", "exec uvicorn --factory gateway.main:make_app --host 0.0.0.0 --port ${PORT}"]
