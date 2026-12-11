FROM rust:1.85-slim AS builder

WORKDIR /app

# Sin dependencias del sistema: el backend no usa base de datos ni OpenSSL

# Copiar manifiestos primero para aprovechar caché de capas
COPY Cargo.toml Cargo.lock ./

# Build de dependencias en blanco para cachear (truco estándar en Rust + Docker)
RUN mkdir src && echo "fn main() {}" > src/main.rs
RUN cargo build --release
RUN rm -rf src

# Copiar el código fuente real y compilar
COPY src ./src
RUN touch src/main.rs && cargo build --release

# Imagen final mínima
FROM debian:bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /app/target/release/backend ./backend
# Los datos (Excel y results.json) se montan en tiempo de ejecución; no se copian a la imagen

EXPOSE 8000

CMD ["./backend"]
