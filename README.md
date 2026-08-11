# Análisis de caso #2 — Plataforma de IA para inferencia de modelos

**Curso:** BISOF-18 Sistemas Operativos II — Universidad Latina de Costa Rica
**Estudiante:** Carlos Marín Abarca (CM1704)
**Ambiente:** Ubuntu sobre WSL2 + Docker Compose, inferencia en CPU

Plataforma de inferencia funcional que publica un modelo ONNX como servicio y
permite observar, sobre un caso real, los temas del curso: procesos, memoria,
sockets, concurrencia, planificación, contenedores y aislamiento.

En lugar de desplegar Triton (imagen de más de 15 GB) o vLLM (requiere GPU), se
implementó **ULIS**, un servidor de inferencia propio y pequeño con las mismas
responsabilidades: repositorio de versiones, cola con batching dinámico, API
HTTP y gRPC, métricas Prometheus y controles de seguridad. La justificación
está en la sección 1 del [INFORME.md](INFORME.md).

---

## Arquitectura

```text
curl / Python                 ┌──► ia-inferencia1  HTTP :9081 · gRPC :9181 ──┐
      │                       │      ONNX Runtime + cola + batching          │
      ▼                       │                                              ▼
HAProxy :9080 ────────────────┤                                    modelos/ (solo lectura)
  health checks + roundrobin  │                                    clasificador v1 · v2
  stats :9404                 └──► ia-inferencia2  HTTP :9082 · gRPC :9182 ──┘
                                            │
                                            └─ /metrics ──► Prometheus :9099 (opcional)
```

Diagramas completos en [ARQUITECTURA.md](ARQUITECTURA.md).

### Puertos y convivencia con los otros trabajos

| Puerto | Uso |
|---:|---|
| 9080 / 9404 | HAProxy: API y estadísticas |
| 9081 / 9181 | inferencia1: HTTP y gRPC |
| 9082 / 9182 | inferencia2: HTTP y gRPC |
| 9099 | Prometheus (perfil opcional) |

No se solapan con 803 y 8404 (Taller 2 y Laboratorio 3, WordPress HA) ni con
18080 y 18404 (proyecto CacheProxy). El script `scripts/00_prep.sh` lo verifica
antes de construir nada.

---

## Ejecución

Caso completo, con todas las evidencias:

```bash
cd ~/Caso2_SisOP
bash run_all.sh
```

La primera corrida construye la imagen y genera los modelos, así que tarda algo
más. Actividad individual:

```bash
bash scripts/04_concurrencia.sh
```

Uso manual de la plataforma:

```bash
docker compose build
docker compose run --rm --user "$(id -u):$(id -g)" generador   # crea los .onnx
docker compose up -d

curl -s http://localhost:9080/v2/models | python3 -m json.tool
curl -s -X POST http://localhost:9080/v2/models/clasificador/infer \
     -H 'Content-Type: application/json' \
     -d '{"inputs":[[5.1,3.5,1.4,0.2]]}' | python3 -m json.tool

python3 herramientas/carga.py --url http://localhost:9080 --niveles 1,2,5,10
docker compose --profile observabilidad up -d prometheus   # opcional
docker compose down
```

---

## API del servidor

| Método y ruta | Función |
|---|---|
| `GET /v2/health/live` | el proceso está vivo |
| `GET /v2/health/ready` | hay al menos un modelo cargado (lo usa HAProxy) |
| `GET /v2/servidor/info` | PID, RSS con y sin modelos, motor, configuración de batching |
| `GET /v2/models` | índice del repositorio |
| `GET /v2/models/{modelo}` | versiones en disco y cargadas, memoria y tiempo de carga |
| `POST /v2/models/{modelo}/infer` | inferencia según la política del servidor |
| `POST /v2/models/{modelo}/versions/{v}/infer` | inferencia contra una versión fija |
| `POST /v2/repository/models/{modelo}/versions/{v}/load` | carga en caliente |
| `POST /v2/repository/models/{modelo}/versions/{v}/unload` | descarga |
| `POST /v2/repository/models/{modelo}/trafico` | reparto canary, ej. `{"1":90,"2":10}` |
| `GET /metrics` | métricas en formato Prometheus |

gRPC expone `Vivo`, `Metadatos` e `Inferir` sobre el mismo proceso y la misma
cola; el contrato está en `servidor/inferencia.proto`.

### Variables de configuración

| Variable | Por omisión | Efecto |
|---|---|---|
| `BATCHING` | `on` | activa o desactiva el batching dinámico |
| `LOTE_MAXIMO` | `16` | tamaño máximo del lote |
| `ESPERA_MAXIMA_MS` | `5` | ventana de espera del batcher |
| `HILOS_MOTOR` | `1` | hilos internos de ONNX Runtime |
| `VERSIONES_INICIALES` | `1` | versiones cargadas al arrancar |
| `API_KEY` | vacío | si se define, exige la cabecera `X-API-Key` |
| `LIMITE_RPS` | `0` | límite de solicitudes por segundo (0 = sin límite) |
| `CPUS_POR_INSTANCIA` | `2.0` | cuota de CPU por contenedor |
| `RAM_POR_INSTANCIA` | `1g` | cuota de memoria por contenedor |

Ejemplo: `BATCHING=off docker compose up -d --force-recreate inferencia1`

---

## Estructura

```text
Caso2_SisOP/
├── INFORME.md              # informe técnico y las 15 preguntas  ← entregable principal
├── ARQUITECTURA.md         # diagramas de arquitectura
├── README.md
├── docker-compose.yml
├── config.sh · lib.sh · run_all.sh · subir_github.sh
├── servidor/
│   ├── app.py              # API HTTP, repositorio, batcher, métricas, seguridad
│   ├── grpc_server.py      # fachada gRPC sobre el mismo proceso
│   ├── inferencia.proto    # contrato gRPC
│   ├── requirements.txt
│   └── Dockerfile
├── herramientas/
│   ├── crear_modelos.py    # genera clasificador v1 y v2 en ONNX
│   ├── local.py            # ejecución del modelo sin servidor (actividad 1)
│   ├── cliente_http.py     # cliente HTTP (biblioteca estándar)
│   ├── cliente_grpc.py     # cliente gRPC
│   └── carga.py            # prueba de concurrencia 1/2/5/10
├── haproxy/haproxy.cfg     # balanceo y health checks
├── prometheus/prometheus.yml
├── modelos/                # repositorio de modelos (generado, no versionado)
├── scripts/                # las actividades del enunciado, una por script
└── evidencias/
    ├── salidas/            # salidas de texto (generadas)
    └── capturas/           # capturas de pantalla
```

---

## Mapa de entregables (sección 9 del enunciado)

| Entregable | Dónde está |
|---|---|
| Informe técnico | `INFORME.md` |
| Diagrama de arquitectura | `ARQUITECTURA.md` |
| Procesos | `02_publicacion.txt` |
| Puertos | `00_preparacion.txt`, `02_publicacion.txt` |
| Consumo de CPU/RAM | `01_ejecucion_local.txt`, `02_publicacion.txt`, `07_observabilidad.txt` |
| Consumo de GPU | `00_preparacion.txt` (sin GPU en el equipo; análisis conceptual en el informe) |
| Solicitudes a la API | `03_comunicacion.txt` |
| Pruebas de concurrencia | `04_concurrencia.txt` |
| Análisis de rendimiento y memoria | informe, secciones 2 a 5 |
| Análisis de concurrencia | informe, sección 4 |
| Análisis de seguridad | informe, sección 7 y `08_seguridad.txt` |
| Disponibilidad y escalabilidad | informe, sección 6 y `06_disponibilidad.txt` |
| Mecanismo de versionado | informe, sección 5 y `05_versionado.txt` |
| Comparación standalone / containerizada / orquestada | informe, sección 9 |
| Respuestas a las preguntas de análisis | informe, sección 10 |

---

## Nota sobre los modelos

Los archivos `.onnx` **no se versionan en Git** (41 MB entre las dos versiones).
Se regeneran de forma determinista con:

```bash
docker compose run --rm --user "$(id -u):$(id -g)" generador
```

Los pesos son aleatorios con semilla fija: el caso trata sobre el ciclo de vida
del artefacto —tamaño, carga, versionado, memoria— y no sobre la calidad de las
predicciones.

## Licencia

MIT — ver [LICENSE](LICENSE).
