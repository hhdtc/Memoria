FROM rust:1.89-slim-bookworm AS native
# Build the CPython stable-ABI extension without installing Python in the builder.
RUN --mount=type=bind,source=native,target=/src \
    --mount=type=secret,id=build_ca,target=/etc/ssl/certs/ca-certificates.crt \
    PYO3_NO_PYTHON=1 cargo build --manifest-path /src/Cargo.toml --target-dir /build \
        --release --locked --features pyo3/extension-module

FROM python:3.12-slim-bookworm AS encoder
RUN --mount=type=bind,source=download.py,target=/build/download.py \
    --mount=type=secret,id=build_ca,target=/etc/ssl/certs/ca-certificates.crt \
    python /build/download.py

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MEMORIA_HOST=0.0.0.0 MEMORIA_DB=/app/data/memory.db MEMORIA_BACKEND=rust
WORKDIR /app
RUN --mount=type=bind,source=requirements.txt,target=/requirements.txt \
    --mount=type=secret,id=build_ca,target=/etc/ssl/certs/ca-certificates.crt \
    apt-get update && apt-get install -y --no-install-recommends libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 memoria && useradd --uid 10001 --gid memoria --create-home memoria \
    && install -d -m 0700 -o memoria -g memoria /app/data \
    && python -m pip install --no-cache-dir -r /requirements.txt
# Only ship the compiled extension, verified model and allowlisted application files.
RUN --mount=type=bind,from=native,source=/build/release,target=/native \
    --mount=type=bind,from=encoder,source=/build/model,target=/encoder \
    --mount=type=bind,target=/src \
    install -m 0644 /native/libmemoria_native.so memoria_native.abi3.so \
    && install -m 0644 /src/*.py /src/MODEL-LICENSE.txt . \
    && install -d model static \
    && install -m 0644 /encoder/* model/ \
    && install -m 0644 /src/static/* static/
USER memoria
RUN python -c "import indexer, memory; assert indexer.BACKEND == 'rust' and memory.semantic; assert memory.vector('测试').shape == (384,)"
EXPOSE 3000
CMD ["python", "app.py", "web"]
