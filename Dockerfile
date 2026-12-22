FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY app ./app
COPY scripts ./scripts
COPY tests ./tests
COPY .env.example README.md ./

RUN mkdir -p /app/data/files

CMD ["python3", "-m", "app.main"]
