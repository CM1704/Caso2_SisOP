#!/usr/bin/env python3
"""
ULIS - ULatina Inference Server
Servidor de inferencia minimo para el Analisis de Caso 2 (BISOF-18).

Implementa, en pequeno, las mismas responsabilidades que Triton o vLLM Server:

  repositorio de modelos por version  -> carga / descarga / rollback / canary
  motor de inferencia (ONNX Runtime)  -> ejecuta el grafo sobre CPU
  API HTTP (y gRPC en grpc_server.py) -> expone el modelo por red
  cola + batching dinamico            -> planificacion de solicitudes
  metricas Prometheus                 -> observabilidad
  API key + limite de tasa            -> seguridad basica

La separacion modelo / motor / servidor es deliberada y esta comentada porque
es una de las preguntas de analisis del caso.
"""
from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

# --------------------------------------------------------------- configuracion
MODELOS_DIR = os.environ.get("MODELOS_DIR", "/modelos")
INSTANCIA = os.environ.get("INSTANCIA", socket.gethostname())
BATCHING = os.environ.get("BATCHING", "on").lower() in ("on", "1", "true", "si")
LOTE_MAXIMO = int(os.environ.get("LOTE_MAXIMO", "16"))
ESPERA_MAXIMA_MS = float(os.environ.get("ESPERA_MAXIMA_MS", "5"))
HILOS_MOTOR = int(os.environ.get("HILOS_MOTOR", "1"))
API_KEY = os.environ.get("API_KEY", "")
LIMITE_RPS = float(os.environ.get("LIMITE_RPS", "0"))
VERSIONES_INICIALES = os.environ.get("VERSIONES_INICIALES", "1")
GRPC_PUERTO = int(os.environ.get("GRPC_PUERTO", "0"))

CUBOS = [0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5]


# ------------------------------------------------------------------- metricas
class Metricas:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.solicitudes = defaultdict(int)      # (modelo, version, estado)
        self.lat_suma = defaultdict(float)       # (modelo, version)
        self.lat_cuenta = defaultdict(int)
        self.lat_cubos = defaultdict(lambda: [0] * (len(CUBOS) + 1))
        self.cola_suma = 0.0
        self.cola_cuenta = 0
        self.lote_suma = 0
        self.lote_cuenta = 0
        self.pendientes = 0
        self.rechazos = 0
        self.eventos_modelo = defaultdict(int)   # (accion, modelo, version)

    def observar(self, modelo, version, estado, latencia, espera_cola):
        with self.lock:
            self.solicitudes[(modelo, version, estado)] += 1
            if estado == "ok":
                clave = (modelo, version)
                self.lat_suma[clave] += latencia
                self.lat_cuenta[clave] += 1
                cubos = self.lat_cubos[clave]
                for i, limite in enumerate(CUBOS):
                    if latencia <= limite:
                        cubos[i] += 1
                        break
                else:
                    cubos[-1] += 1
                self.cola_suma += espera_cola
                self.cola_cuenta += 1

    def observar_lote(self, tamano):
        with self.lock:
            self.lote_suma += tamano
            self.lote_cuenta += 1

    def evento_modelo(self, accion, modelo, version):
        with self.lock:
            self.eventos_modelo[(accion, modelo, version)] += 1


METRICAS = Metricas()


def rss_bytes() -> int:
    """Memoria residente del proceso, leida directamente de /proc."""
    try:
        with open("/proc/self/statm", encoding="utf-8") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except OSError:
        return 0


# ------------------------------------------------------- repositorio de modelos
class VersionCargada:
    """Una version del modelo con su sesion de ONNX Runtime (motor)."""

    def __init__(self, modelo: str, version: int, ruta: str):
        self.modelo = modelo
        self.version = version
        self.ruta = ruta
        self.bytes_disco = os.path.getsize(ruta)

        rss_antes = rss_bytes()
        t0 = time.perf_counter()

        opciones = ort.SessionOptions()
        opciones.intra_op_num_threads = HILOS_MOTOR
        opciones.inter_op_num_threads = 1
        opciones.graph_optimization_level = \
            ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # El "motor de inferencia" es esto: carga los pesos, optimiza el grafo
        # y reserva la memoria de trabajo. El servidor solo lo administra.
        self.sesion = ort.InferenceSession(
            ruta, sess_options=opciones, providers=["CPUExecutionProvider"])

        self.segundos_carga = time.perf_counter() - t0
        self.rss_delta = rss_bytes() - rss_antes
        self.cargada_en = time.time()
        self.entrada = self.sesion.get_inputs()[0].name
        self.salidas = [s.name for s in self.sesion.get_outputs()]
        self.proveedores = self.sesion.get_providers()
        self.inferencias = 0

        # Un hilo por version: serializa la ejecucion del motor, igual que una
        # "instancia" de modelo en Triton. Hace visible el efecto de la cola.
        self.ejecutor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"motor-{modelo}-v{version}")

    def ejecutar(self, lote: np.ndarray):
        salida = self.sesion.run(None, {self.entrada: lote})
        self.inferencias += 1
        return salida

    def cerrar(self):
        self.ejecutor.shutdown(wait=False)
        self.sesion = None


class Repositorio:
    def __init__(self, directorio: str):
        self.directorio = directorio
        self.cargadas: dict[tuple[str, int], VersionCargada] = {}
        self.trafico: dict[str, dict[int, float]] = {}
        self.lock = threading.Lock()

    def disponibles(self, modelo: str) -> list[int]:
        base = os.path.join(self.directorio, modelo)
        if not os.path.isdir(base):
            return []
        versiones = []
        for entrada in os.listdir(base):
            ruta = os.path.join(base, entrada, "model.onnx")
            if entrada.isdigit() and os.path.isfile(ruta):
                versiones.append(int(entrada))
        return sorted(versiones)

    def modelos(self) -> list[str]:
        if not os.path.isdir(self.directorio):
            return []
        return sorted(d for d in os.listdir(self.directorio)
                      if os.path.isdir(os.path.join(self.directorio, d)))

    def cargar(self, modelo: str, version: int) -> VersionCargada:
        with self.lock:
            clave = (modelo, version)
            if clave in self.cargadas:
                return self.cargadas[clave]
            ruta = os.path.join(self.directorio, modelo, str(version),
                                "model.onnx")
            if not os.path.isfile(ruta):
                raise FileNotFoundError(ruta)
            vc = VersionCargada(modelo, version, ruta)
            self.cargadas[clave] = vc
            METRICAS.evento_modelo("carga", modelo, version)
            return vc

    def descargar(self, modelo: str, version: int) -> bool:
        with self.lock:
            vc = self.cargadas.pop((modelo, version), None)
            if vc is None:
                return False
            vc.cerrar()
            METRICAS.evento_modelo("descarga", modelo, version)
            return True

    def resolver(self, modelo: str, version: int | None) -> VersionCargada:
        if version is not None:
            clave = (modelo, version)
            if clave not in self.cargadas:
                raise KeyError(f"version {version} de {modelo} no esta cargada")
            return self.cargadas[clave]

        pesos = self.trafico.get(modelo)
        candidatas = [v for (m, v) in self.cargadas if m == modelo]
        if not candidatas:
            raise KeyError(f"modelo {modelo} sin versiones cargadas")
        if pesos:
            activos = {v: p for v, p in pesos.items() if v in candidatas}
            total = sum(activos.values())
            if total > 0:
                punto = np.random.random() * total
                acumulado = 0.0
                for v, p in sorted(activos.items()):
                    acumulado += p
                    if punto <= acumulado:
                        return self.cargadas[(modelo, v)]
        # politica por defecto: la ultima version cargada
        return self.cargadas[(modelo, max(candidatas))]


REPO = Repositorio(MODELOS_DIR)


# ------------------------------------------------------ batching dinamico
class Peticion:
    __slots__ = ("datos", "futuro", "encolada")

    def __init__(self, datos: np.ndarray, futuro: asyncio.Future):
        self.datos = datos
        self.futuro = futuro
        self.encolada = time.perf_counter()


class Planificador:
    """
    Cola de solicitudes + batching dinamico.

    Es el equivalente pequeno del dynamic batching de Triton: acumula
    solicitudes independientes durante una ventana corta y las ejecuta como
    un solo lote. Con BATCHING=off cada solicitud se ejecuta sola, lo que
    permite comparar ambos comportamientos en la prueba de concurrencia.
    """

    def __init__(self):
        self.colas: dict[tuple[str, int], asyncio.Queue] = {}
        self.tareas: dict[tuple[str, int], asyncio.Task] = {}

    def cola_de(self, vc: VersionCargada) -> asyncio.Queue:
        clave = (vc.modelo, vc.version)
        if clave not in self.colas:
            self.colas[clave] = asyncio.Queue()
            self.tareas[clave] = asyncio.create_task(
                self._trabajador(vc, self.colas[clave]))
        return self.colas[clave]

    async def _trabajador(self, vc: VersionCargada, cola: asyncio.Queue):
        bucle = asyncio.get_running_loop()
        while True:
            primera: Peticion = await cola.get()
            grupo = [primera]

            if BATCHING:
                limite = time.perf_counter() + ESPERA_MAXIMA_MS / 1000.0
                while len(grupo) < LOTE_MAXIMO:
                    restante = limite - time.perf_counter()
                    if restante <= 0:
                        break
                    try:
                        grupo.append(
                            await asyncio.wait_for(cola.get(), restante))
                    except asyncio.TimeoutError:
                        break

            lote = np.concatenate([p.datos for p in grupo], axis=0)
            METRICAS.observar_lote(len(grupo))
            try:
                salidas = await bucle.run_in_executor(
                    vc.ejecutor, vc.ejecutar, lote)
                inicio = 0
                for p in grupo:
                    n = p.datos.shape[0]
                    recorte = [s[inicio:inicio + n] for s in salidas]
                    inicio += n
                    if not p.futuro.done():
                        p.futuro.set_result((recorte, len(grupo)))
            except Exception as exc:                      # noqa: BLE001
                for p in grupo:
                    if not p.futuro.done():
                        p.futuro.set_exception(exc)

    async def enviar(self, vc: VersionCargada, datos: np.ndarray):
        futuro = asyncio.get_running_loop().create_future()
        peticion = Peticion(datos, futuro)
        cola = self.cola_de(vc)
        METRICAS.pendientes += 1
        try:
            await cola.put(peticion)
            resultado = await futuro
        finally:
            METRICAS.pendientes -= 1
        espera = time.perf_counter() - peticion.encolada
        return resultado[0], resultado[1], espera


PLANIFICADOR = Planificador()


# ------------------------------------------------------------- limite de tasa
class LimiteTasa:
    def __init__(self, rps: float):
        self.rps = rps
        self.fichas = rps
        self.ultimo = time.monotonic()
        self.lock = threading.Lock()

    def permitir(self) -> bool:
        if self.rps <= 0:
            return True
        with self.lock:
            ahora = time.monotonic()
            self.fichas = min(self.rps,
                              self.fichas + (ahora - self.ultimo) * self.rps)
            self.ultimo = ahora
            if self.fichas >= 1:
                self.fichas -= 1
                return True
            return False


LIMITE = LimiteTasa(LIMITE_RPS)


def autorizar(clave: str | None):
    if API_KEY and clave != API_KEY:
        raise HTTPException(status_code=401, detail="API key invalida o ausente")
    if not LIMITE.permitir():
        with METRICAS.lock:
            METRICAS.rechazos += 1
        raise HTTPException(status_code=429, detail="limite de solicitudes")


# --------------------------------------------------------------- aplicacion
@asynccontextmanager
async def ciclo_vida(app: FastAPI):
    app.state.inicio = time.time()
    app.state.rss_vacio = rss_bytes()
    for parte in VERSIONES_INICIALES.split(","):
        parte = parte.strip()
        if not parte:
            continue
        try:
            vc = REPO.cargar("clasificador", int(parte))
            print(f"[ULIS] modelo clasificador v{vc.version} cargado "
                  f"({vc.bytes_disco/1048576:.1f} MB en disco, "
                  f"+{vc.rss_delta/1048576:.1f} MB RSS, "
                  f"{vc.segundos_carga*1000:.0f} ms)", flush=True)
        except Exception as exc:                          # noqa: BLE001
            print(f"[ULIS] no se pudo cargar v{parte}: {exc}", flush=True)
    servidor_grpc = None
    if GRPC_PUERTO:
        try:
            from grpc_server import arrancar
            servidor_grpc = arrancar(
                GRPC_PUERTO, asyncio.get_running_loop(), _inferir, REPO,
                INSTANCIA, f"onnxruntime {ort.__version__}")
        except Exception as exc:                          # noqa: BLE001
            print(f"[ULIS] gRPC no disponible: {exc}", flush=True)

    print(f"[ULIS] instancia={INSTANCIA} pid={os.getpid()} "
          f"batching={'on' if BATCHING else 'off'} "
          f"lote_max={LOTE_MAXIMO} espera_max={ESPERA_MAXIMA_MS}ms "
          f"rss={rss_bytes()/1048576:.1f} MB", flush=True)
    yield
    if servidor_grpc is not None:
        servidor_grpc.stop(0)


app = FastAPI(title="ULIS - ULatina Inference Server", version="1.0",
              lifespan=ciclo_vida)


@app.get("/v2/health/live")
async def vivo():
    return {"vivo": True, "instancia": INSTANCIA, "pid": os.getpid()}


@app.get("/v2/health/ready")
async def listo():
    if not REPO.cargadas:
        return JSONResponse({"listo": False, "motivo": "sin modelos cargados"},
                            status_code=503)
    return {"listo": True, "instancia": INSTANCIA,
            "versiones": sorted(v for _, v in REPO.cargadas)}


@app.get("/v2/servidor/info")
async def info():
    return {
        "instancia": INSTANCIA,
        "pid": os.getpid(),
        "hostname": socket.gethostname(),
        "rss_mb": round(rss_bytes() / 1048576, 2),
        "rss_sin_modelos_mb": round(app.state.rss_vacio / 1048576, 2),
        "motor": f"onnxruntime {ort.__version__}",
        "proveedores": ort.get_available_providers(),
        "batching": "on" if BATCHING else "off",
        "lote_maximo": LOTE_MAXIMO,
        "espera_maxima_ms": ESPERA_MAXIMA_MS,
        "hilos_motor": HILOS_MOTOR,
        "api_key_requerida": bool(API_KEY),
        "limite_rps": LIMITE_RPS,
        "segundos_activo": round(time.time() - app.state.inicio, 1),
    }


@app.get("/v2/models")
async def indice():
    salida = []
    for modelo in REPO.modelos():
        salida.append({
            "nombre": modelo,
            "versiones_en_disco": REPO.disponibles(modelo),
            "versiones_cargadas": sorted(v for m, v in REPO.cargadas
                                         if m == modelo),
            "trafico": REPO.trafico.get(modelo, {}),
        })
    return {"modelos": salida}


@app.get("/v2/models/{modelo}")
async def metadatos(modelo: str):
    cargadas = []
    for (m, v), vc in sorted(REPO.cargadas.items()):
        if m != modelo:
            continue
        cargadas.append({
            "version": v,
            "mb_disco": round(vc.bytes_disco / 1048576, 2),
            "mb_rss_al_cargar": round(vc.rss_delta / 1048576, 2),
            "ms_carga": round(vc.segundos_carga * 1000, 1),
            "entrada": vc.entrada,
            "salidas": vc.salidas,
            "proveedores": vc.proveedores,
            "inferencias": vc.inferencias,
        })
    if not cargadas and modelo not in REPO.modelos():
        raise HTTPException(404, f"modelo {modelo} no existe en el repositorio")
    return {"modelo": modelo, "versiones_en_disco": REPO.disponibles(modelo),
            "cargadas": cargadas, "trafico": REPO.trafico.get(modelo, {}),
            "instancia": INSTANCIA}


async def _inferir(modelo: str, version: int | None, cuerpo: dict):
    entradas = cuerpo.get("inputs") or cuerpo.get("entradas")
    if not entradas:
        raise HTTPException(400, "falta el campo 'inputs'")
    try:
        datos = np.asarray(entradas, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"entrada invalida: {exc}") from exc
    if datos.ndim == 1:
        datos = datos.reshape(1, -1)
    if datos.ndim != 2 or datos.shape[1] != 4:
        raise HTTPException(400, "se esperan vectores de 4 caracteristicas")

    try:
        vc = REPO.resolver(modelo, version)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc

    t0 = time.perf_counter()
    try:
        salidas, tam_lote, espera = await PLANIFICADOR.enviar(vc, datos)
    except Exception as exc:                              # noqa: BLE001
        METRICAS.observar(modelo, vc.version, "error", 0, 0)
        raise HTTPException(500, f"error de inferencia: {exc}") from exc
    latencia = time.perf_counter() - t0
    METRICAS.observar(modelo, vc.version, "ok", latencia, espera)

    return {
        "modelo": modelo,
        "version": vc.version,
        "motor": f"onnxruntime {ort.__version__}",
        "instancia": INSTANCIA,
        "pid": os.getpid(),
        "probabilidades": [[round(float(x), 6) for x in fila]
                           for fila in salidas[0]],
        "clases": [int(c) for c in salidas[1]],
        "lote_efectivo": tam_lote,
        "espera_cola_ms": round(espera * 1000, 3),
        "latencia_ms": round(latencia * 1000, 3),
    }


@app.post("/v2/models/{modelo}/infer")
async def inferir(modelo: str, request: Request,
                  x_api_key: str | None = Header(default=None)):
    autorizar(x_api_key)
    return await _inferir(modelo, None, await request.json())


@app.post("/v2/models/{modelo}/versions/{version}/infer")
async def inferir_version(modelo: str, version: int, request: Request,
                          x_api_key: str | None = Header(default=None)):
    autorizar(x_api_key)
    return await _inferir(modelo, version, await request.json())


@app.post("/v2/repository/models/{modelo}/versions/{version}/load")
async def cargar(modelo: str, version: int,
                 x_api_key: str | None = Header(default=None)):
    autorizar(x_api_key)
    antes = rss_bytes()
    try:
        vc = REPO.cargar(modelo, version)
    except FileNotFoundError as exc:
        raise HTTPException(404, f"no existe {exc}") from exc
    return {"accion": "carga", "modelo": modelo, "version": version,
            "ms_carga": round(vc.segundos_carga * 1000, 1),
            "mb_disco": round(vc.bytes_disco / 1048576, 2),
            "rss_antes_mb": round(antes / 1048576, 2),
            "rss_despues_mb": round(rss_bytes() / 1048576, 2),
            "cargadas": sorted(v for m, v in REPO.cargadas if m == modelo)}


@app.post("/v2/repository/models/{modelo}/versions/{version}/unload")
async def descargar(modelo: str, version: int,
                    x_api_key: str | None = Header(default=None)):
    autorizar(x_api_key)
    antes = rss_bytes()
    if not REPO.descargar(modelo, version):
        raise HTTPException(404, "esa version no estaba cargada")
    return {"accion": "descarga", "modelo": modelo, "version": version,
            "rss_antes_mb": round(antes / 1048576, 2),
            "rss_despues_mb": round(rss_bytes() / 1048576, 2),
            "cargadas": sorted(v for m, v in REPO.cargadas if m == modelo),
            "nota": ("el RSS puede no bajar de inmediato: al liberar la sesion "
                     "el asignador de memoria conserva las paginas para "
                     "reutilizarlas y no siempre las devuelve al kernel")}


@app.post("/v2/repository/models/{modelo}/trafico")
async def trafico(modelo: str, request: Request,
                  x_api_key: str | None = Header(default=None)):
    autorizar(x_api_key)
    cuerpo = await request.json()
    pesos = {int(k): float(v) for k, v in cuerpo.items()}
    REPO.trafico[modelo] = pesos
    return {"modelo": modelo, "trafico": pesos,
            "nota": "reparto aplicado a /infer sin version explicita"}


@app.get("/metrics", response_class=PlainTextResponse)
async def metricas():
    lineas = []
    with METRICAS.lock:
        lineas.append("# HELP ulis_solicitudes_total Solicitudes de inferencia")
        lineas.append("# TYPE ulis_solicitudes_total counter")
        for (m, v, e), n in sorted(METRICAS.solicitudes.items()):
            lineas.append(f'ulis_solicitudes_total{{modelo="{m}",version="{v}",'
                          f'estado="{e}",instancia="{INSTANCIA}"}} {n}')

        lineas.append("# HELP ulis_latencia_segundos Latencia de inferencia")
        lineas.append("# TYPE ulis_latencia_segundos histogram")
        for (m, v), cubos in sorted(METRICAS.lat_cubos.items()):
            acumulado = 0
            for i, limite in enumerate(CUBOS):
                acumulado += cubos[i]
                lineas.append(
                    f'ulis_latencia_segundos_bucket{{modelo="{m}",version="{v}",'
                    f'le="{limite}"}} {acumulado}')
            acumulado += cubos[-1]
            lineas.append(
                f'ulis_latencia_segundos_bucket{{modelo="{m}",version="{v}",'
                f'le="+Inf"}} {acumulado}')
            lineas.append(
                f'ulis_latencia_segundos_sum{{modelo="{m}",version="{v}"}} '
                f'{METRICAS.lat_suma[(m, v)]:.6f}')
            lineas.append(
                f'ulis_latencia_segundos_count{{modelo="{m}",version="{v}"}} '
                f'{METRICAS.lat_cuenta[(m, v)]}')

        lote_prom = (METRICAS.lote_suma / METRICAS.lote_cuenta
                     if METRICAS.lote_cuenta else 0)
        cola_prom = (METRICAS.cola_suma / METRICAS.cola_cuenta
                     if METRICAS.cola_cuenta else 0)
        lineas += [
            "# TYPE ulis_lote_promedio gauge",
            f'ulis_lote_promedio{{instancia="{INSTANCIA}"}} {lote_prom:.4f}',
            "# TYPE ulis_lotes_ejecutados_total counter",
            f'ulis_lotes_ejecutados_total{{instancia="{INSTANCIA}"}} '
            f'{METRICAS.lote_cuenta}',
            "# TYPE ulis_espera_cola_segundos_promedio gauge",
            f'ulis_espera_cola_segundos_promedio{{instancia="{INSTANCIA}"}} '
            f'{cola_prom:.6f}',
            "# TYPE ulis_solicitudes_pendientes gauge",
            f'ulis_solicitudes_pendientes{{instancia="{INSTANCIA}"}} '
            f'{METRICAS.pendientes}',
            "# TYPE ulis_rechazos_total counter",
            f'ulis_rechazos_total{{instancia="{INSTANCIA}"}} '
            f'{METRICAS.rechazos}',
            "# TYPE ulis_modelos_cargados gauge",
            f'ulis_modelos_cargados{{instancia="{INSTANCIA}"}} '
            f'{len(REPO.cargadas)}',
            "# TYPE ulis_memoria_rss_bytes gauge",
            f'ulis_memoria_rss_bytes{{instancia="{INSTANCIA}"}} {rss_bytes()}',
            "# TYPE ulis_proceso_pid gauge",
            f'ulis_proceso_pid{{instancia="{INSTANCIA}"}} {os.getpid()}',
        ]
        lineas.append("# TYPE ulis_eventos_modelo_total counter")
        for (accion, m, v), n in sorted(METRICAS.eventos_modelo.items()):
            lineas.append(f'ulis_eventos_modelo_total{{accion="{accion}",'
                          f'modelo="{m}",version="{v}",'
                          f'instancia="{INSTANCIA}"}} {n}')
    return "\n".join(lineas) + "\n"
