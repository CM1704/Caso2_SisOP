#!/usr/bin/env python3
"""
Prueba de concurrencia y batching (solo biblioteca estandar).

Genera la tabla que pide la actividad 3 del caso: para cada nivel de
concurrencia mide latencia media, p95, throughput y tamano de lote efectivo.

Uso:
  python3 carga.py --url http://localhost:9080 --niveles 1,2,5,10 --duracion 8
"""
import argparse
import json
import statistics
import threading
import time
import urllib.error
import urllib.request

MUESTRA = [[5.1, 3.5, 1.4, 0.2]]


def una_solicitud(url, api_key, timeout=30):
    datos = json.dumps({"inputs": MUESTRA}).encode()
    peticion = urllib.request.Request(
        url, data=datos, method="POST",
        headers={"Content-Type": "application/json"})
    if api_key:
        peticion.add_header("X-API-Key", api_key)
    t0 = time.perf_counter()
    with urllib.request.urlopen(peticion, timeout=timeout) as resp:
        cuerpo = json.loads(resp.read())
    return (time.perf_counter() - t0) * 1000, cuerpo


def nivel(url, concurrencia, duracion, api_key):
    latencias, lotes, errores = [], [], 0
    candado = threading.Lock()
    fin = time.perf_counter() + duracion

    def trabajador():
        nonlocal errores
        while time.perf_counter() < fin:
            try:
                ms, cuerpo = una_solicitud(url, api_key)
            except (urllib.error.URLError, OSError, ValueError):
                with candado:
                    errores += 1
                continue
            with candado:
                latencias.append(ms)
                lotes.append(cuerpo.get("lote_efectivo", 1))

    hilos = [threading.Thread(target=trabajador, daemon=True)
             for _ in range(concurrencia)]
    t0 = time.perf_counter()
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    transcurrido = time.perf_counter() - t0

    if not latencias:
        return None
    ordenadas = sorted(latencias)
    p95 = ordenadas[min(len(ordenadas) - 1, int(len(ordenadas) * 0.95))]
    return {
        "concurrencia": concurrencia,
        "solicitudes": len(latencias),
        "errores": errores,
        "media_ms": statistics.mean(latencias),
        "p95_ms": p95,
        "rps": len(latencias) / transcurrido,
        "lote_promedio": statistics.mean(lotes),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:9080")
    ap.add_argument("--modelo", default="clasificador")
    ap.add_argument("--niveles", default="1,2,5,10")
    ap.add_argument("--duracion", type=float, default=8.0)
    ap.add_argument("--api-key", default=None)
    ap.add_argument("--etiqueta", default="")
    args = ap.parse_args()

    destino = f"{args.url}/v2/models/{args.modelo}/infer"
    niveles = [int(x) for x in args.niveles.split(",")]

    print(f"Destino     : {destino}")
    print(f"Duracion    : {args.duracion:.0f} s por nivel")
    if args.etiqueta:
        print(f"Escenario   : {args.etiqueta}")
    print()

    # calentamiento: la primera inferencia paga la reserva de buffers del motor
    try:
        una_solicitud(destino, args.api_key)
    except Exception as exc:                              # noqa: BLE001
        print(f"[ERROR] el servidor no responde: {exc}")
        return 1

    filas = []
    for c in niveles:
        print(f"  ejecutando concurrencia {c} ...", flush=True)
        r = nivel(destino, c, args.duracion, args.api_key)
        if r:
            filas.append(r)

    print()
    print("| Concurrencia | Solicitudes | Latencia media (ms) | p95 (ms) "
          "| Throughput (req/s) | Lote efectivo medio | Errores |")
    print("|---:|---:|---:|---:|---:|---:|---:|")
    for r in filas:
        print(f"| {r['concurrencia']} | {r['solicitudes']} "
              f"| {r['media_ms']:.2f} | {r['p95_ms']:.2f} "
              f"| {r['rps']:.1f} | {r['lote_promedio']:.2f} "
              f"| {r['errores']} |")

    if len(filas) > 1:
        base, ultimo = filas[0], filas[-1]
        print()
        print(f"De concurrencia {base['concurrencia']} a "
              f"{ultimo['concurrencia']}: "
              f"throughput x{ultimo['rps']/base['rps']:.2f}, "
              f"latencia media x{ultimo['media_ms']/base['media_ms']:.2f}, "
              f"lote medio {base['lote_promedio']:.2f} -> "
              f"{ultimo['lote_promedio']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
