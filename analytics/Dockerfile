# Pipeline de análisis. Contexto de build: raíz del repositorio (necesita docs/api/openapi.yaml).
FROM python:3.11-slim

# LightGBM necesita OpenMP
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY analytics/requirements.txt analytics/requirements.txt
RUN pip install --no-cache-dir -r analytics/requirements.txt

COPY analytics/ analytics/
COPY docs/api/openapi.yaml docs/api/openapi.yaml

ENV PYTHONUNBUFFERED=1
# El Excel se monta en /app/input/datos.xlsx y los resultados en /app/results
CMD ["python", "analytics/run.py", "--excel", "/app/input/datos.xlsx", "--out", "/app/results"]
