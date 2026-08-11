#!/usr/bin/env python3
"""
Genera el repositorio de modelos ONNX del caso (dos versiones del clasificador).

No se entrena nada: los pesos son aleatorios pero deterministas (semilla fija).
El objetivo del caso no es la calidad del modelo sino el ciclo de vida del
artefacto: tamano en disco, carga en memoria, versionado y servicio.

  version 1 -> capa oculta de 2048 neuronas  (~16 MB)
  version 2 -> capa oculta de 2560 neuronas  (~26 MB)
"""
import os
import sys

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESTINO = os.environ.get("MODELOS_DIR", os.path.join(RAIZ, "modelos"))

ENTRADAS = 4      # 4 caracteristicas de entrada (estilo Iris)
CLASES = 3        # 3 clases de salida


def construir(oculta: int, semilla: int, nombre: str) -> onnx.ModelProto:
    rng = np.random.default_rng(semilla)

    def denso(entrada, salida, escala):
        w = (rng.standard_normal((entrada, salida)) * escala).astype(np.float32)
        b = np.zeros((salida,), dtype=np.float32)
        return w, b

    w1, b1 = denso(ENTRADAS, oculta, 0.5)
    w2, b2 = denso(oculta, oculta, 1.0 / np.sqrt(oculta))
    w3, b3 = denso(oculta, CLASES, 1.0 / np.sqrt(oculta))

    inicializadores = [
        numpy_helper.from_array(w1, "W1"), numpy_helper.from_array(b1, "B1"),
        numpy_helper.from_array(w2, "W2"), numpy_helper.from_array(b2, "B2"),
        numpy_helper.from_array(w3, "W3"), numpy_helper.from_array(b3, "B3"),
    ]

    nodos = [
        helper.make_node("Gemm", ["entrada", "W1", "B1"], ["h1"], name="capa1"),
        helper.make_node("Relu", ["h1"], ["a1"], name="relu1"),
        helper.make_node("Gemm", ["a1", "W2", "B2"], ["h2"], name="capa2"),
        helper.make_node("Relu", ["h2"], ["a2"], name="relu2"),
        helper.make_node("Gemm", ["a2", "W3", "B3"], ["logits"], name="capa3"),
        helper.make_node("Softmax", ["logits"], ["probabilidades"], axis=1,
                         name="softmax"),
        helper.make_node("ArgMax", ["probabilidades"], ["clase"], axis=1,
                         keepdims=0, name="argmax"),
    ]

    entrada = helper.make_tensor_value_info(
        "entrada", TensorProto.FLOAT, ["lote", ENTRADAS])
    salida_probs = helper.make_tensor_value_info(
        "probabilidades", TensorProto.FLOAT, ["lote", CLASES])
    salida_clase = helper.make_tensor_value_info(
        "clase", TensorProto.INT64, ["lote"])

    grafo = helper.make_graph(nodos, nombre, [entrada],
                              [salida_probs, salida_clase], inicializadores)
    modelo = helper.make_model(
        grafo,
        producer_name="ULatina-SisOP2-Caso2",
        opset_imports=[helper.make_opsetid("", 13)],
    )
    modelo.ir_version = 9
    onnx.checker.check_model(modelo)
    return modelo


def main() -> int:
    destino = os.path.join(DESTINO, "clasificador")
    versiones = {1: (2048, 1), 2: (2560, 2)}

    for version, (oculta, semilla) in versiones.items():
        carpeta = os.path.join(destino, str(version))
        os.makedirs(carpeta, exist_ok=True)
        ruta = os.path.join(carpeta, "model.onnx")
        modelo = construir(oculta, semilla, f"clasificador_v{version}")
        onnx.save(modelo, ruta)
        mb = os.path.getsize(ruta) / (1024 * 1024)
        print(f"  version {version}: oculta={oculta:<5} "
              f"{mb:6.2f} MB  -> {ruta}")

    config = os.path.join(destino, "config.json")
    with open(config, "w", encoding="utf-8") as fh:
        fh.write(
            '{\n'
            '  "nombre": "clasificador",\n'
            '  "plataforma": "onnxruntime_onnx",\n'
            '  "entrada":  { "nombre": "entrada", "tipo": "FP32", "forma": [-1, 4] },\n'
            '  "salidas": [\n'
            '    { "nombre": "probabilidades", "tipo": "FP32",  "forma": [-1, 3] },\n'
            '    { "nombre": "clase",          "tipo": "INT64", "forma": [-1] }\n'
            '  ],\n'
            '  "politica_version": "ultima",\n'
            '  "batching_dinamico": { "lote_maximo": 16, "espera_maxima_ms": 5 }\n'
            '}\n'
        )
    print(f"  configuracion -> {config}")
    print("\nRepositorio de modelos listo en:", destino)
    return 0


if __name__ == "__main__":
    sys.exit(main())
