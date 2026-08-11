#!/usr/bin/env python3
"""
Fachada gRPC del servidor de inferencia.

Punto importante del caso: NO hay un segundo motor ni una segunda copia del
modelo. gRPC y HTTP son dos transportes distintos hacia el mismo proceso, el
mismo repositorio de modelos y la misma cola de batching. Lo que cambia es la
serializacion (protobuf binario contra JSON de texto) y el transporte
(HTTP/2 multiplexado y persistente contra HTTP/1.1).
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from concurrent import futures

import grpc

import inferencia_pb2 as pb
import inferencia_pb2_grpc as pb_grpc


class Servicio(pb_grpc.ServicioInferenciaServicer):
    def __init__(self, bucle, inferir, repo, instancia, motor):
        self.bucle = bucle
        self.inferir = inferir          # corrutina _inferir(modelo, ver, dict)
        self.repo = repo
        self.instancia = instancia
        self.motor = motor

    def Vivo(self, solicitud, contexto):
        return pb.EstadoServidor(vivo=True, instancia=self.instancia,
                                 pid=os.getpid(), motor=self.motor)

    def Metadatos(self, solicitud, contexto):
        cargadas = sorted(v for m, v in self.repo.cargadas
                          if m == solicitud.modelo)
        detalle = {
            "modelo": solicitud.modelo,
            "versiones_en_disco": self.repo.disponibles(solicitud.modelo),
            "cargadas": cargadas,
            "trafico": self.repo.trafico.get(solicitud.modelo, {}),
        }
        return pb.RespuestaMetadatos(modelo=solicitud.modelo,
                                     cargadas=cargadas,
                                     detalle_json=json.dumps(detalle))

    def Inferir(self, solicitud, contexto):
        entradas = [list(f.valores) for f in solicitud.entradas]
        if not entradas:
            contexto.abort(grpc.StatusCode.INVALID_ARGUMENT, "sin entradas")
        version = solicitud.version if solicitud.version > 0 else None

        # El handler gRPC corre en un hilo del pool; la cola de batching vive
        # en el bucle asyncio. Se cruza el limite con run_coroutine_threadsafe.
        tarea = asyncio.run_coroutine_threadsafe(
            self.inferir(solicitud.modelo, version, {"inputs": entradas}),
            self.bucle)
        try:
            r = tarea.result(timeout=60)
        except Exception as exc:                          # noqa: BLE001
            contexto.abort(grpc.StatusCode.INTERNAL, str(exc))

        return pb.RespuestaInferencia(
            modelo=r["modelo"], version=r["version"], instancia=r["instancia"],
            probabilidades=[pb.Fila(valores=fila)
                            for fila in r["probabilidades"]],
            clases=r["clases"], lote_efectivo=r["lote_efectivo"],
            latencia_ms=r["latencia_ms"], espera_cola_ms=r["espera_cola_ms"])


def arrancar(puerto: int, bucle, inferir, repo, instancia: str, motor: str):
    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=32))
    pb_grpc.add_ServicioInferenciaServicer_to_server(
        Servicio(bucle, inferir, repo, instancia, motor), servidor)
    servidor.add_insecure_port(f"0.0.0.0:{puerto}")
    servidor.start()
    print(f"[ULIS] gRPC escuchando en 0.0.0.0:{puerto}", flush=True)
    threading.Thread(target=servidor.wait_for_termination,
                     daemon=True, name="grpc").start()
    return servidor
