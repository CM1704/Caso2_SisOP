#!/usr/bin/env python3
"""
Cliente HTTP del servidor de inferencia (solo biblioteca estandar).

Se ejecuta en el host: no requiere instalar nada en Ubuntu/WSL.
Muestra explicitamente el costo de la llamada remota frente a una llamada
local a funcion: serializar JSON, abrir socket, esperar respuesta, deserializar.
"""
import argparse
import json
import time
import urllib.error
import urllib.request

MUESTRAS = [
    [5.1, 3.5, 1.4, 0.2],
    [6.7, 3.1, 4.4, 1.4],
    [7.2, 3.6, 6.1, 2.5],
]


def pedir(url, cuerpo, api_key=None, timeout=30):
    datos = json.dumps(cuerpo).encode()
    peticion = urllib.request.Request(
        url, data=datos, method="POST",
        headers={"Content-Type": "application/json"})
    if api_key:
        peticion.add_header("X-API-Key", api_key)
    t0 = time.perf_counter()
    with urllib.request.urlopen(peticion, timeout=timeout) as resp:
        respuesta = json.loads(resp.read())
    return respuesta, (time.perf_counter() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:9080")
    ap.add_argument("--modelo", default="clasificador")
    ap.add_argument("--version", type=int, default=0,
                    help="0 = dejar que el servidor aplique su politica")
    ap.add_argument("--repeticiones", type=int, default=3)
    ap.add_argument("--api-key", default=None)
    args = ap.parse_args()

    destino = f"{args.url}/v2/models/{args.modelo}"
    destino += f"/versions/{args.version}/infer" if args.version else "/infer"

    print(f"POST {destino}")
    print(f"lote de {len(MUESTRAS)} vectores de 4 caracteristicas\n")

    latencias = []
    for i in range(args.repeticiones):
        try:
            r, ms = pedir(destino, {"inputs": MUESTRAS}, args.api_key)
        except urllib.error.HTTPError as exc:
            print(f"  error HTTP {exc.code}: {exc.read().decode()[:200]}")
            return 1
        latencias.append(ms)
        print(f"  #{i+1}  instancia={r['instancia']:<12} "
              f"version={r['version']}  pid={r['pid']}  "
              f"lote_efectivo={r['lote_efectivo']}  "
              f"servidor={r['latencia_ms']:.2f} ms  "
              f"extremo_a_extremo={ms:.2f} ms")
        print(f"       clases={r['clases']}  "
              f"probabilidades[0]={r['probabilidades'][0]}")

    servidor = sum(latencias) / len(latencias)
    print(f"\n  latencia media extremo a extremo: {servidor:.2f} ms")
    print("  la diferencia contra la latencia reportada por el servidor es el")
    print("  costo de red + serializacion, es decir, lo que no existe en una")
    print("  llamada local a funcion.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
