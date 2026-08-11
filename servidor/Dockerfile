# Imagen del servidor de inferencia (ULIS)
FROM python:3.12-slim

# libgomp1: ONNX Runtime lo necesita para su paralelismo interno (OpenMP).
# curl: healthcheck del contenedor.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY servidor/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY servidor/ /app/
COPY herramientas/ /app/herramientas/

# Stubs gRPC generados en tiempo de construccion desde el .proto
RUN python -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. \
    inferencia.proto

# Principio de minimo privilegio: el servidor no corre como root
RUN useradd --uid 10001 --create-home ulis && chown -R ulis:ulis /app
USER ulis

ENV MODELOS_DIR=/modelos \
    PYTHONUNBUFFERED=1

EXPOSE 9081 9181

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
  CMD curl -fs http://localhost:9081/v2/health/ready || exit 1

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9081", \
     "--log-level", "info"]
