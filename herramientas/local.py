#!/usr/bin/env python3
"""
Actividad 1 del caso: ejecutar el modelo LOCALMENTE, sin servidor de inferencia.

Sirve como linea base contra la cual comparar el resto del caso. Aqui no hay
API, ni sockets, ni cola, ni versionado: solo un proceso que carga un archivo
ONNX y llama a una funcion. Todo lo que se agrega despues es infraestructura,
no capacidad de prediccion.

Mide y reporta:
  - PID y nombre del proceso que carga el modelo
  - RSS antes de importar el motor, despues de importarlo y despues de cargar
    los pesos
  - tiempo de carga y latencia de una inferencia en frio y en caliente
"""
import os
import time


def rss_mb() -> float:
    with open("/proc/self/statm", encoding="utf-8") as fh:
        paginas = int(fh.read().split()[1])
    return paginas * os.sysconf("SC_PAGE_SIZE") / 1048576


def main() -> int:
    modelos = os.environ.get("MODELOS_DIR", "/modelos")
    version = os.environ.get("VERSION", "1")
    ruta = os.path.join(modelos, "clasificador", version, "model.onnx")

    print(f"proceso            : pid={os.getpid()} "
          f"comm={open('/proc/self/comm').read().strip()}")
    print(f"archivo del modelo : {ruta}")
    print(f"tamano en disco    : "
          f"{os.path.getsize(ruta)/1048576:.2f} MB")
    print()

    base = rss_mb()
    print(f"RSS inicial (solo Python)          : {base:8.2f} MB")

    t0 = time.perf_counter()
    import numpy as np
    import onnxruntime as ort
    ms_import = (time.perf_counter() - t0) * 1000
    tras_import = rss_mb()
    print(f"RSS tras importar el motor         : {tras_import:8.2f} MB "
          f"(+{tras_import-base:.2f} MB, {ms_import:.0f} ms)")
    print(f"  motor: onnxruntime {ort.__version__}  "
          f"proveedores: {ort.get_available_providers()}")

    t0 = time.perf_counter()
    sesion = ort.InferenceSession(ruta, providers=["CPUExecutionProvider"])
    ms_carga = (time.perf_counter() - t0) * 1000
    tras_carga = rss_mb()
    print(f"RSS tras cargar los pesos          : {tras_carga:8.2f} MB "
          f"(+{tras_carga-tras_import:.2f} MB, {ms_carga:.0f} ms)")
    print()

    entrada = sesion.get_inputs()[0].name
    muestra = np.array([[5.1, 3.5, 1.4, 0.2]], dtype=np.float32)

    t0 = time.perf_counter()
    salida = sesion.run(None, {entrada: muestra})
    ms_frio = (time.perf_counter() - t0) * 1000

    tiempos = []
    for _ in range(50):
        t0 = time.perf_counter()
        sesion.run(None, {entrada: muestra})
        tiempos.append((time.perf_counter() - t0) * 1000)
    tiempos.sort()

    print(f"inferencia en frio                 : {ms_frio:8.2f} ms")
    print(f"inferencia en caliente (mediana)   : "
          f"{tiempos[len(tiempos)//2]:8.2f} ms")
    print(f"inferencia en caliente (minima)    : {tiempos[0]:8.2f} ms")
    print(f"RSS final                          : {rss_mb():8.2f} MB")
    print()
    print(f"salida: clase={int(salida[1][0])} "
          f"probabilidades={[round(float(x), 6) for x in salida[0][0]]}")
    print()
    print("Observacion: esta latencia es SOLO computo. No incluye red,")
    print("serializacion, cola ni batching, que es lo que agregara el")
    print("servidor de inferencia en las siguientes actividades.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
