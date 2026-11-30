# PulseTech Open-Source FastAPI Backend (MIT License)
FROM python:3.11-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app/
COPY alembic ./alembic/
COPY alembic.ini setup_db.py stored_proc.sql celery_worker.py ./

RUN mkdir -p gnn/checkpoints logs
ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
