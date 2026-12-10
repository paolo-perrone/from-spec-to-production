# The Python and package versions Part 4's baseline ran on (constraints.txt).
FROM python:3.13.18-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

COPY pyproject.toml constraints.txt ./
COPY gateway/ gateway/
COPY measure/ measure/

RUN pip install --no-cache-dir -c constraints.txt .

RUN useradd --create-home --shell /usr/sbin/nologin appuser
USER appuser

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn --factory gateway.main:make_app --host 0.0.0.0 --port ${PORT:-8080}"]
