# Arquitectura de la plataforma

Documento del punto 7 del enunciado: propuesta de arquitectura de una
plataforma de IA institucional. Se presentan tres vistas: lo **implementado**,
la **capa por capa** y la **propuesta institucional** hacia la que evolucionaría.

---

## 1. Lo implementado en este caso

```mermaid
flowchart TD
    C1[curl / cliente_http.py<br/>host WSL]
    C2[cliente_grpc.py<br/>dentro del contenedor]
    C3[carga.py<br/>1-10 clientes concurrentes]

    C1 --> P
    C3 --> P
    P[HAProxy :9080<br/>roundrobin + health checks<br/>stats :9404]

    P --> I1[ia-inferencia1<br/>HTTP :9081 · gRPC :9181]
    P --> I2[ia-inferencia2<br/>HTTP :9082 · gRPC :9182]
    C2 -.gRPC directo.-> I1

    I1 --> M1[Motor: ONNX Runtime<br/>cola + batching dinamico]
    I2 --> M2[Motor: ONNX Runtime<br/>cola + batching dinamico]

    M1 --> R[(Repositorio de modelos<br/>solo lectura<br/>clasificador v1 · v2)]
    M2 --> R

    M1 --> CPU[CPU / RAM<br/>limitadas por cgroups]
    M2 --> CPU

    I1 -. /metrics .-> O[Prometheus :9099<br/>perfil opcional]
    I2 -. /metrics .-> O
```

### Puertos

| Puerto | Componente | Uso |
|---:|---|---|
| 9080 | HAProxy | entrada única a la plataforma |
| 9404 | HAProxy | estadísticas y estado de los backends |
| 9081 / 9181 | inferencia1 | HTTP / gRPC directos (para comparar contra el balanceo) |
| 9082 / 9182 | inferencia2 | HTTP / gRPC directos |
| 9099 | Prometheus | recolección de métricas (perfil opcional) |

Ninguno colisiona con los otros trabajos del curso: 803 y 8404 pertenecen al
Taller 2 y al Laboratorio 3 (WordPress HA), y 18080 y 18404 al proyecto
CacheProxy.

---

## 2. Las cinco capas del enunciado

```text
┌──────────────────────────────────────────────────────────────┐
│ 5. ORQUESTACION Y PLATAFORMA                                 │
│    Implementado : Docker Compose + HAProxy (nivel B)         │
│    Analizado    : Kubernetes / KServe / Ray / Slurm          │
├──────────────────────────────────────────────────────────────┤
│ 4. SERVIDOR DE INFERENCIA                    ULIS            │
│    API HTTP + gRPC · repositorio de versiones · cola +       │
│    batching dinamico · metricas · API key · limite de tasa   │
│    Equivalentes : Triton, vLLM Server, SGLang                │
├──────────────────────────────────────────────────────────────┤
│ 3. MOTOR DE INFERENCIA                  ONNX Runtime         │
│    Carga los pesos, optimiza el grafo, reserva memoria y     │
│    ejecuta los kernels                                       │
│    Equivalentes : vLLM Engine, TensorRT-LLM, PyTorch         │
├──────────────────────────────────────────────────────────────┤
│ 2. MODELO                        clasificador v1 / v2        │
│    Archivos .onnx: grafo de operaciones + pesos              │
├──────────────────────────────────────────────────────────────┤
│ 1. INFRAESTRUCTURA DE COMPUTO                                │
│    CPU + RAM en WSL2, con cuotas por cgroup                  │
│    En produccion: GPU, VRAM, almacenamiento compartido, red  │
└──────────────────────────────────────────────────────────────┘
```

---

## 3. Recorrido de una solicitud

```text
cliente
  │  1. serializa la entrada (JSON o protobuf)
  ▼
socket TCP hacia localhost:9080
  │  2. pila TCP/IP del kernel, publicacion de puertos de Docker
  ▼
HAProxy
  │  3. elige backend por roundrobin entre los que pasan el health check
  ▼
servidor de inferencia (uvicorn)
  │  4. autentica, aplica limite de tasa, resuelve la version del modelo
  │  5. ENCOLA la solicitud  ← aqui aparece la planificacion
  ▼
batcher
  │  6. espera hasta 5 ms o hasta juntar 16 solicitudes
  │  7. concatena las entradas en un solo tensor
  ▼
ONNX Runtime (hilo dedicado por version)
  │  8. ejecuta el grafo sobre CPU
  ▼
batcher
  │  9. reparte las filas del resultado a cada solicitud
  ▼
servidor  → registra metricas → serializa → responde
```

Los pasos 5 a 9 son los que un servidor de inferencia agrega sobre una simple
llamada a función, y explican por qué la latencia de extremo a extremo es
aproximadamente diez veces la del cómputo puro.

---

## 4. Propuesta institucional

Arquitectura hacia la que evolucionaría la plataforma en la Universidad Latina,
manteniendo el criterio de agregar complejidad solo cuando haya un requisito
que la justifique.

```mermaid
flowchart TD
    A1[Aplicaciones internas]
    A2[Cursos y proyectos]
    A3[Servicios universitarios]

    A1 --> G
    A2 --> G
    A3 --> G

    G[Gateway<br/>TLS · autenticacion institucional · cuotas · auditoria]

    G --> K[Kubernetes + KServe<br/>autoscaling · traffic splitting · rollback]

    K --> S1[vLLM Server<br/>LLM]
    K --> S2[Triton<br/>vision · embeddings · ONNX]

    S1 --> G1[GPU + VRAM]
    S2 --> G2[GPU / CPU]

    RM[(Registro de modelos<br/>versionado y trazabilidad)] --> K
    K -.metricas.-> OB[Prometheus + Grafana<br/>DCGM para GPU · alertas SLO]
    K -.logs y auditoria.-> LG[(Registro de accesos)]

    SL[Slurm<br/>entrenamiento e inferencia offline] --> GC[Cluster HPC con GPU]
    RM --> SL
```

### Qué se agrega en cada frente

| Frente | Prototipo actual | Servicio institucional |
|---|---|---|
| Entrada | HAProxy sin TLS | gateway con TLS, identidad institucional y cuotas |
| Modelos | carpeta local en solo lectura | registro versionado con trazabilidad y almacenamiento compartido |
| Cómputo | CPU en un host | GPU en varios nodos, con MIG o cuotas por tenant |
| Escalamiento | dos instancias fijas | autoscaling por métricas de inferencia y scale to zero |
| Actualización | canary manual por API | traffic splitting declarativo y rollback automático |
| Observabilidad | `/metrics` y `docker stats` | Prometheus, Grafana, DCGM y alertas sobre SLO |
| Seguridad | API key y límite de tasa | RBAC por modelo, secretos rotables, auditoría |
| Entrenamiento | fuera de alcance | Slurm sobre el clúster HPC, compartiendo el registro de modelos |

Punto de diseño que conviene conservar en cualquier etapa: **el registro de
modelos es compartido entre la plataforma de servicio y la de entrenamiento**.
Es lo que permite que un modelo entrenado en el clúster HPC se publique como
servicio sin copiarlo a mano ni perder la trazabilidad de su origen.
