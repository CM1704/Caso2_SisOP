#!/usr/bin/env python3
"""
Cliente gRPC del servidor de inferencia.

Se ejecuta DENTRO del contenedor (docker compose exec), porque ahi ya estan
instalados grpcio y los stubs generados desde inferencia.proto. Asi se evita
instalar dependencias en el host.

Compara la misma inferencia por gRPC contra la latencia reportada por HTTP.
"""
import argparse
import sys
import time

import os                                          # noqa: E402

# Los stubs generados desde inferencia.proto viven junto al servidor:
# /app dentro del contenedor, ../servidor si se ejecuta desde el repositorio.
_AQUI = os.path.dirname(os.path.abspath(__file__))
for _ruta in ("/app", os.path.join(os.path.dirname(_AQUI), "servidor"), _AQUI):
    if os.path.isdir(_ruta) and _ruta not in sys.path:
        sys.path.insert(0, _ruta)

import grpc                                        # noqa: E402
import inferencia_pb2 as pb                        # noqa: E402
import inferencia_pb2_grpc as pb_grpc              # noqa: E402

MUESTRAS = [
    [5.1, 3.5, 1.4, 0.2],
    [6.7, 3.1, 4.4, 1.4],
    [7.2, 3.6, 6.1, 2.5],
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--destino", default="localhost:9181")
    ap.add_argument("--modelo", default="clasificador")
    ap.add_argument("--version", type=int, default=0)
    ap.add_argument("--repeticiones", type=int, default=3)
    args = ap.parse_args()

    print(f"Canal gRPC hacia {args.destino}")
    # Una sola conexion HTTP/2 reutilizada para todas las llamadas:
    # es la diferencia mas visible contra HTTP/1.1 sin keep-alive.
    with grpc.insecure_channel(args.destino) as canal:
        stub = pb_grpc.ServicioInferenciaStub(canal)

        estado = stub.Vivo(pb.Vacio())
        print(f"  Vivo -> instancia={estado.instancia} pid={estado.pid} "
              f"motor={estado.motor}")

        meta = stub.Metadatos(pb.SolicitudModelo(modelo=args.modelo))
        print(f"  Metadatos -> versiones cargadas {list(meta.cargadas)}")
        print()

        entradas = [pb.Fila(valores=v) for v in MUESTRAS]
        latencias = []
        for i in range(args.repeticiones):
            t0 = time.perf_counter()
            r = stub.Inferir(pb.SolicitudInferencia(
                modelo=args.modelo, version=args.version, entradas=entradas))
            ms = (time.perf_counter() - t0) * 1000
            latencias.append(ms)
            print(f"  #{i+1}  instancia={r.instancia:<12} version={r.version} "
                  f"lote_efectivo={r.lote_efectivo}  "
                  f"servidor={r.latencia_ms:.2f} ms  "
                  f"extremo_a_extremo={ms:.2f} ms")
            print(f"       clases={list(r.clases)}  "
                  f"probabilidades[0]="
                  f"{[round(x, 6) for x in r.probabilidades[0].valores]}")

        print(f"\n  latencia media extremo a extremo (gRPC): "
              f"{sum(latencias)/len(latencias):.2f} ms")
        print("  el payload viaja como protobuf binario sobre HTTP/2, sin")
        print("  reabrir la conexion en cada llamada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
