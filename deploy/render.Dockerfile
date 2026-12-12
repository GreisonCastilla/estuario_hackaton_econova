# Imagen autocontenida del backend para Render (o cualquier host de contenedores).
# Contexto de build: raíz del repositorio.
#
# A diferencia de backend/Dockerfile (que espera results/ montado como volumen), esta imagen
# lleva results/ adentro: los hosts gestionados no tienen el Excel ni un volumen compartido.
# results/ sale de una corrida publicada como release (README → "Publicar una corrida"):
#
#   docker build -f deploy/render.Dockerfile \
#     --build-arg RESULTS_URL=https://github.com/GreisonCastilla/estuario_hackaton_econova/releases/download/results-<run_id>/results-<run_id>.zip .
#
# En Render, RESULTS_URL se define como variable de entorno del servicio (Render la pasa como build arg).

# ---------- 1. Compilar el backend ----------
FROM rust:1-slim-bookworm AS builder
WORKDIR /app
COPY backend/Cargo.toml backend/Cargo.lock ./
# Dependencias en una capa aparte para aprovechar la caché
RUN mkdir src && echo "fn main() {}" > src/main.rs && echo "" > src/lib.rs \
    && cargo build --release --locked && rm -rf src
COPY backend/src ./src
RUN touch src/main.rs src/lib.rs && cargo build --release --locked

# ---------- 2. Descargar la corrida publicada ----------
FROM debian:bookworm-slim AS results
ARG RESULTS_URL
RUN test -n "$RESULTS_URL" || (echo "Falta RESULTS_URL: URL del zip results-<run_id>.zip de una release" && exit 1)
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL "$RESULTS_URL" -o /tmp/results.zip \
    && mkdir -p /results && unzip -q /tmp/results.zip -d /results \
    && test -f /results/meta.json || (echo "El zip no trae meta.json en la raíz: no es una corrida válida" && exit 1)

# ---------- 3. Imagen final ----------
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 rdop
WORKDIR /app
COPY --from=builder /app/target/release/backend ./backend
COPY --from=results /results ./results
ENV RESULTS_PATH=/app/results \
    RUST_LOG=info \
    PORT=8000
USER rdop
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fs "http://localhost:${PORT}/health" || exit 1
CMD ["./backend"]
