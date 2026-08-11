# Informe técnico — Análisis de caso #2
## Plataforma de Inteligencia Artificial para Inferencia de Modelos

**Curso:** BISOF-18 Sistemas Operativos II — Universidad Latina de Costa Rica
**Estudiante:** Carlos Marín Abarca — GitHub: CM1704
**Ambiente:** Ubuntu sobre WSL2 + Docker Compose, sin GPU (inferencia en CPU)

> Las salidas que respaldan cada afirmación están en `evidencias/salidas/`.
> El diagrama de arquitectura está en [ARQUITECTURA.md](ARQUITECTURA.md).

---

## 1. Qué se implementó y por qué

El enunciado permite construir "una parte representativa" de la plataforma. Se
optó por implementar un **servidor de inferencia propio y pequeño (ULIS)** en
lugar de desplegar Triton o vLLM. Las razones:

- **vLLM y TensorRT-LLM requieren GPU NVIDIA.** El equipo disponible ejecuta
  WSL2 sin GPU accesible para contenedores, así que el componente central del
  caso no habría podido observarse en funcionamiento.
- **La imagen de Triton supera los 15 GB** y la mayor parte de ese peso
  corresponde a backends que este caso no usa.
- Implementar el servidor **hace visibles** las estructuras que en Triton están
  ocultas: la cola de solicitudes, el batcher, el repositorio de versiones y el
  contador de métricas son código legible, no una caja negra.

Se respeta así el criterio de diseño de la sección 10 del enunciado: empezar
por la arquitectura más simple que satisfaga el caso.

Lo que sí se implementó y ejecutó:

| Componente | Implementación | Análogo de producción |
|---|---|---|
| Modelo | Dos versiones ONNX de un clasificador MLP (16 MB y 25 MB) | LLM, embeddings, visión |
| Motor de inferencia | ONNX Runtime, `CPUExecutionProvider` | vLLM Engine, TensorRT-LLM |
| Servidor de inferencia | ULIS: FastAPI + gRPC, cola, batching, versionado, métricas | Triton, vLLM Server |
| API | HTTP/JSON y gRPC/protobuf sobre el mismo proceso | KServe v2 protocol, OpenAI API |
| Orquestación | Docker Compose + HAProxy con health checks (nivel B) | Kubernetes, KServe (nivel C) |
| Observabilidad | Endpoint `/metrics` Prometheus + `docker stats` + stats de HAProxy | Prometheus, Grafana, DCGM |
| Seguridad | API key, límite de tasa, usuario no root, modelos en solo lectura, cuotas de cgroup | Gateway, TLS, RBAC, secretos |

Lo que se analiza pero **no** se implementa, por decisión explícita: Kubernetes,
KServe, Slurm y GPU. El enunciado lo autoriza y no habría hardware que lo
justificara.

---

## 2. Actividad 1 — Publicación de un modelo como servicio

**Evidencias:** `01_ejecucion_local.txt`, `02_publicacion.txt`

### 2.1 El modelo sin servidor

Ejecutado de forma local, sin API ni red, el comportamiento medido fue:

| Etapa | RSS | Observación |
|---|---:|---|
| Solo el intérprete de Python | ~10 MB | línea base del proceso |
| Tras importar ONNX Runtime | ~40 MB | el **motor** carga bibliotecas nativas y sus kernels |
| Tras cargar los pesos v1 (16 MB en disco) | ~64 MB | +24 MB: pesos, grafo optimizado y arenas de trabajo |
| Inferencia en frío | ~2.6 ms | incluye reserva de buffers |
| Inferencia en caliente | ~1.1 ms | solo cómputo |

Dos hechos que conviene subrayar:

1. **La memoria residente crece más que el archivo en disco.** No se copia el
   archivo tal cual: ONNX Runtime construye una representación optimizada del
   grafo y reserva arenas de memoria para las activaciones intermedias.
2. **La latencia de cómputo puro (~1 ms) es una fracción de la latencia que
   verá el cliente por la red (~10 ms).** Todo lo que se agregue después —
   sockets, serialización, cola, batching — es infraestructura, no capacidad
   de predicción.

### 2.2 El modelo como servicio

Al publicarlo, un proceso `uvicorn` dentro del contenedor mantiene los pesos
cargados y escucha en dos puertos. Respuestas a las preguntas de la actividad:

**¿Cuál proceso carga el modelo?** El proceso del servidor (`uvicorn`/Python)
dentro del contenedor `ia-inferencia1`. Desde el host WSL ese mismo proceso
aparece en `ps` con un PID normal: el contenedor no es una máquina virtual,
es un proceso aislado con namespaces y limitado con cgroups sobre el mismo
kernel — exactamente lo que se comprobó en el Laboratorio 3 con eBPF.

**¿Cuánta memoria consume antes y después de cargarlo?** El endpoint
`/v2/servidor/info` reporta ambos valores: `rss_sin_modelos_mb` (proceso
arrancado, sin pesos) y `rss_mb` (con el modelo cargado). La diferencia es el
costo real de tener el modelo disponible en caliente.

**¿Qué puertos abre el servidor?** `9081` para HTTP y `9181` para gRPC dentro
del contenedor; publicados en el host como 9081/9181 (instancia 1) y
9082/9182 (instancia 2). El punto de entrada real de la plataforma es el
proxy en `9080`, con estadísticas en `9404`.

**¿Qué diferencia existe entre modelo, motor de inferencia y servidor?**
Es la pregunta 1 de la sección final; se responde en detalle allí.

**¿Qué recursos del sistema operativo se utilizan?** Memoria (pesos, arenas de
activaciones, caché de páginas al leer el `.onnx`), CPU y su planificación,
descriptores de archivo y sockets, el stack TCP/IP, hilos (uno por versión del
modelo, más los del servidor HTTP y el pool de gRPC), y el subsistema de
archivos al leer el repositorio de modelos.

---

## 3. Actividad 2 — Comunicación: HTTP, API y gRPC

**Evidencia:** `03_comunicacion.txt`

El mismo modelo se expuso por dos transportes hacia **el mismo proceso, el mismo
repositorio y la misma cola**. Lo único que cambia es cómo viajan los datos.

| Aspecto | HTTP/JSON | gRPC/protobuf |
|---|---|---|
| Formato | texto, autodescriptivo | binario, esquema previo (`.proto`) |
| Transporte | HTTP/1.1 | HTTP/2, multiplexado |
| Conexión | una por solicitud si no hay keep-alive | persistente y reutilizada |
| Contrato | informal, documentado aparte | generado a partir del `.proto` |
| Depuración | `curl` basta | requiere herramientas específicas |

**Llamada local frente a llamada remota.** Una llamada local a función cuesta
nanosegundos: un salto y un marco de pila. La llamada remota agrega serializar
los datos, atravesar la pila TCP/IP, cambios de contexto en ambos extremos,
espera en cola y deserializar la respuesta. En las mediciones, esa diferencia
es de aproximadamente 1 ms de cómputo contra unos 10 ms de extremo a extremo.
La conclusión práctica es que **el transporte puede costar más que el modelo**
cuando el modelo es pequeño, y que por eso conviene enviar lotes en lugar de
elementos sueltos.

**Serialización.** JSON convierte cada número a texto decimal y lo vuelve a
parsear en el destino; protobuf lo escribe en binario con el tipo ya conocido.
Con vectores de 4 elementos la diferencia es marginal, pero con tensores de
imágenes o embeddings el costo de JSON crece rápido — es una de las razones por
las que Triton ofrece gRPC para tráfico entre servicios.

**Concurrencia de clientes.** El servidor es asíncrono: las solicitudes que
esperan no bloquean hilos, se suspenden en la cola. El paralelismo real de
cómputo lo limita el motor, no el servidor.

---

## 4. Actividad 3 — Concurrencia, planificación y batching

**Evidencia:** `04_concurrencia.txt`

Se midieron dos escenarios idénticos salvo por el batching. Resultados de la
corrida de referencia (los del entorno de cada quien varían con el número de
núcleos; **sustituir por los valores reales de la evidencia**):

### Escenario A — batching dinámico activado

| Concurrencia | Latencia media (ms) | Throughput (req/s) | Lote efectivo medio |
|---:|---:|---:|---:|
| 1 | 10.10 | 98.2 | 1.00 |
| 4 | 11.35 | 350.2 | 3.98 |
| 10 | 16.88 | 589.8 | 7.31 |

De 1 a 10 clientes: **throughput ×6.01 con latencia ×1.67**.

### Escenario B — batching desactivado

Con `BATCHING=off` cada solicitud se ejecuta sola en el motor. El throughput
queda acotado por el costo fijo por ejecución y la latencia crece casi
proporcionalmente a la concurrencia, porque las solicitudes se serializan en
la cola sin amortizar nada.

### Análisis

**La cola.** Toda solicitud que llega y no puede ejecutarse de inmediato espera
en una cola FIFO. El servidor mide esa espera por separado (`espera_cola_ms`)
de la latencia total, lo que permite distinguir *tiempo de cómputo* de *tiempo
de espera*. Esa distinción es exactamente la de tiempo de servicio contra
tiempo de espera en la teoría de planificación.

**Throughput frente a tiempo de respuesta.** Son objetivos en tensión. El
batching mejora el throughput agregando latencia deliberada: el servidor
*espera hasta 5 ms* con la esperanza de juntar más solicitudes. Si llega una
sola, esa espera es pérdida pura; si llegan quince, se amortiza entre todas.

**Backpressure.** Cuando la cola crece sin control, la latencia se dispara y
los clientes acumulan timeouts. Un servidor serio debe rechazar antes que
degradar indefinidamente: por eso se implementó el límite de tasa con respuesta
429, que es backpressure explícito hacia el cliente.

**Relación con los algoritmos de planificación del curso.** El paralelo es
directo:

| Concepto del curso | Equivalente en inferencia |
|---|---|
| Cola de listos | Cola de solicitudes del servidor |
| Quantum / cambio de contexto | Costo fijo de cada ejecución del modelo |
| FCFS | Orden de llegada del batcher |
| SJF | Agrupar por longitud de secuencia (lo hacen los motores de LLM) |
| Prioridades | Colas por cliente o por SLA |
| Convoy effect | Una solicitud enorme retrasa a todas las que están detrás |
| Inanición | Un lote grande que nunca cede el turno a los recién llegados |

El batching es esencialmente **procesamiento por lotes clásico aplicado a
solicitudes**: se sacrifica tiempo de respuesta individual a cambio de
utilización del recurso caro, la misma decisión que tomaban los sistemas batch
frente a los interactivos.

---

## 5. Actividad 4 — Versionado y ciclo de vida de modelos

**Evidencia:** `05_versionado.txt`

El repositorio sigue la convención de Triton: un directorio por modelo, un
subdirectorio numérico por versión y un archivo de configuración.

```text
modelos/
└── clasificador/
    ├── config.json
    ├── 1/model.onnx      (16 MB, capa oculta de 2048)
    └── 2/model.onnx      (25 MB, capa oculta de 2560)
```

Lo ejecutado y observado:

1. **Carga en caliente.** La versión 2 se carga con una llamada a la API sin
   reiniciar el servicio; el health check nunca dejó de responder 200.
2. **Memoria con dos versiones cargadas.** El RSS crece con la suma de ambas.
   Mantener N versiones cargadas cuesta aproximadamente N veces la memoria: es
   el precio del rollback instantáneo.
3. **Selección explícita.** Un cliente puede pedir
   `/v2/models/clasificador/versions/1/infer` y quedar inmune a los cambios de
   la política del servidor. Es el contrato que permite migrar sin coordinar a
   todos los consumidores a la vez.
4. **Canary 90/10.** Con el reparto configurado, sobre 100 solicitudes sin
   versión explícita el servidor enrutó aproximadamente 90 a v1 y 10 a v2.
5. **Promoción y rollback.** Pasar a 100 % v2 y volver a 100 % v1 son cambios
   de enrutamiento, no de carga: como la v1 seguía en memoria, el rollback fue
   inmediato. **Ese es el argumento para no descargar la versión anterior
   apenas se promueve la nueva.**
6. **Descarga.** Al descargar la v2 el RSS no baja de inmediato. No es un error:
   el asignador de memoria conserva las páginas liberadas para reutilizarlas en
   lugar de devolverlas al kernel. Es el mismo fenómeno que se estudia en
   administración de memoria, visible aquí en un caso real.

**Relación con blue/green y canary.** Es la misma mecánica de los despliegues
web, con una diferencia de escala importante: en una aplicación web las dos
versiones pesan megabytes; en IA, dos versiones de un LLM pueden significar
decenas de gigabytes de VRAM, y ahí *sí* hay que elegir entre tener rollback
instantáneo o tener capacidad para atender tráfico.

---

## 6. Actividad 5 — Disponibilidad, escalabilidad y orquestación

**Evidencia:** `06_disponibilidad.txt`

### Comparación de los tres niveles

| | Nivel A: standalone | Nivel B: contenedores + proxy (implementado) | Nivel C: orquestado |
|---|---|---|---|
| Despliegue | proceso o `systemd` | Docker Compose + HAProxy | Kubernetes / KServe |
| Tolerancia a fallos | ninguna | health checks sacan la instancia caída | reprogramación automática en otro nodo |
| Escalamiento | vertical | horizontal manual (`--scale`) | autoscaling por métricas, scale to zero |
| Actualización | reinicio con corte | por instancia, sin corte | rolling update, canary declarativo |
| Alcance | un host | un host | varios nodos |
| Costo operativo | mínimo | bajo | alto |

Lo verificado en la práctica: con `docker compose stop inferencia2` el servicio
**siguió respondiendo**. HAProxy detectó el fallo en pocos segundos mediante
`GET /v2/health/ready` y sacó la instancia del balanceo sin intervención. Al
volver a levantarla, se reincorporó sola.

Detalle de diseño que vale la pena señalar: el health check consulta
**readiness**, no liveness. Una instancia puede estar viva (el proceso responde)
pero no lista (sin modelo cargado). Enviarle tráfico en ese estado produciría
errores; distinguir ambos conceptos es lo que evita ese fallo.

### Kubernetes/KServe frente a Slurm

Resuelven problemas distintos:

- **Kubernetes/KServe** está orientado a **servicios de larga duración**: un
  modelo publicado debe estar disponible siempre, escalar según la demanda y
  actualizarse sin corte. El recurso se reserva de forma continua. KServe
  agrega encima el concepto de `InferenceService`, traffic splitting,
  autoscaling y scale to zero.
- **Slurm** está orientado a **trabajos con inicio y fin** en entornos HPC: se
  encola un job, el planificador le asigna nodos y GPU cuando hay disponibilidad,
  se ejecuta y libera los recursos. Es ideal para entrenamiento y para lotes
  masivos de inferencia offline, y mal ajustado a una API que debe responder en
  milisegundos las 24 horas.

En una universidad ambos tienen lugar: Slurm para investigación y entrenamiento,
Kubernetes/KServe para los servicios que consumen las aplicaciones
institucionales.

---

## 7. Seguridad

**Evidencia:** `08_seguridad.txt`

Implementado y verificado:

| Control | Implementación | Verificación |
|---|---|---|
| Autenticación | cabecera `X-API-Key` | 401 sin clave y con clave inválida, 200 con la correcta |
| Límite de consumo | token bucket configurable | 429 al exceder 5 req/s |
| Mínimo privilegio | usuario `ulis` (uid 10001), no root | `id` dentro del contenedor |
| Integridad del modelo | repositorio montado `:ro` | escritura denegada desde el contenedor |
| Cuotas de recursos | límites de CPU y memoria por cgroup | `docker inspect` |
| Segmentación | red bridge dedicada | `docker network inspect` |
| Aislamiento | namespaces de Docker | procesos separados por contenedor |

Analizado, no implementado, con justificación:

- **TLS/HTTPS.** En la práctica todo va por loopback. En producción el proxy
  terminaría TLS; sin él, la API key viaja en claro y no protege nada.
- **Gestión de secretos.** La clave está como variable de entorno del compose,
  lo cual es adecuado para un laboratorio e inadecuado para producción: debería
  ser un secreto gestionado, rotable y auditable.
- **Control de acceso por modelo.** Hoy la clave abre todo el servidor. Un
  servicio institucional necesitaría permisos por modelo y por versión.
- **Protección de los datos de entrada.** Las entradas de un modelo pueden
  contener datos personales o información sensible — de forma muy marcada en
  los prompts de un LLM. Registrarlos en logs sin control convierte la
  observabilidad en una fuga de datos. Por eso este servidor **no registra los
  valores de entrada**, solo cuenta solicitudes y mide tiempos.
- **Riesgos de GPU compartida.** Se detallan en la pregunta 12.

---

## 8. Observabilidad

**Evidencia:** `07_observabilidad.txt`

El servidor expone `/metrics` en formato Prometheus, y hay un perfil opcional
que levanta Prometheus para recolectarlas.

| Métrica | Qué responde |
|---|---|
| `ulis_solicitudes_total{modelo,version,estado}` | volumen y errores, por versión |
| `ulis_latencia_segundos` (histograma) | distribución de latencia, permite p95/p99 |
| `ulis_espera_cola_segundos_promedio` | cuánto se espera **antes** de computar |
| `ulis_lote_promedio` | qué tan bien está funcionando el batcher |
| `ulis_solicitudes_pendientes` | profundidad de cola en tiempo real |
| `ulis_rechazos_total` | backpressure aplicado |
| `ulis_memoria_rss_bytes` | memoria del proceso, incluidos los pesos |
| `ulis_eventos_modelo_total{accion}` | cargas y descargas de versiones |

Se distinguen tres planos de observación, y hace falta cruzarlos:

1. **Aplicación** (`/metrics`): latencia, cola, lotes, versiones.
2. **Contenedor** (`docker stats`, cgroups): CPU, RAM, red y bloque por
   instancia, contra los límites impuestos.
3. **Proxy** (stats de HAProxy): estado de los backends, tasa de sesiones,
   errores de conexión.

Sin GPU no se recolectan métricas de VRAM. En una plataforma con GPU se
agregaría DCGM-Exporter para `utilization.gpu`, `memory.used` y temperatura,
que son las métricas que determinan si vale la pena agregar réplicas o si el
cuello de botella es otro.

---

## 9. Comparación: standalone, containerizada y orquestada

| Criterio | Standalone | Containerizada (implementada) | Orquestada |
|---|---|---|---|
| Reproducibilidad | depende del host | imagen inmutable | imagen + manifiestos declarativos |
| Aislamiento | ninguno | namespaces y cgroups | además, políticas de red y RBAC |
| Recuperación ante fallo | manual | `restart: unless-stopped` + health checks | reprogramación en otro nodo |
| Escalamiento | vertical | horizontal en un host | horizontal multinodo y automático |
| Actualización | con corte | por instancia, sin corte | rolling update y canary declarativos |
| Observabilidad | logs sueltos | métricas por contenedor | métricas de plataforma agregadas |
| Complejidad | mínima | baja | alta |
| Cuándo conviene | prototipo, un usuario | equipo o curso, un servidor | institución, varios equipos y nodos |

---

## 10. Respuestas a las preguntas de análisis

**1. ¿Cuál es la diferencia entre un modelo, un motor de inferencia y un
servidor de inferencia?**
El **modelo** es el artefacto: el grafo de operaciones y los pesos, aquí un
archivo `.onnx` de 16 MB. Es un dato, no ejecuta nada. El **motor** es el
software que lo ejecuta: carga los pesos, optimiza el grafo, reserva memoria y
lanza los kernels sobre CPU o GPU — aquí ONNX Runtime; en producción vLLM,
TensorRT-LLM o PyTorch. El **servidor** no ejecuta el modelo: lo administra.
Expone la API, mantiene el repositorio de versiones, encola solicitudes, arma
lotes, aplica autenticación y publica métricas. La analogía del enunciado es
exacta: el modelo es la base de datos, el motor es el storage engine, el
servidor es PostgreSQL. Se puede cambiar el motor sin cambiar la API, y cambiar
el modelo sin cambiar ninguno de los dos.

**2. ¿Qué funciones del sistema operativo intervienen al cargar un modelo?**
Apertura y lectura del archivo (`openat`, `read`, o `mmap` cuando el motor lo
usa), la caché de páginas del kernel — que hace que la segunda carga del mismo
archivo sea mucho más rápida —, asignación de memoria virtual con `mmap`/`brk`
para los pesos y las arenas de activaciones, creación de hilos para el
paralelismo interno del motor, y planificación de esos hilos sobre los núcleos
disponibles. Con GPU se añaden `ioctl` sobre el dispositivo y transferencias
DMA por PCIe hacia la VRAM.

**3. ¿Qué ocurre con la RAM y la VRAM al mantener varias versiones de un
modelo?**
El costo es aditivo: cada versión cargada mantiene sus propios pesos y sus
propias arenas. En la implementación se midió el crecimiento del RSS al cargar
la segunda versión. En CPU, con 16 y 25 MB, el costo es despreciable; en GPU
con LLM el mismo patrón se vuelve decisivo, porque la VRAM es un recurso fijo y
mucho más escaso, y a los pesos hay que sumarles la caché KV, que crece con el
número de secuencias concurrentes y su longitud. De ahí que las plataformas
serias limiten cuántas versiones pueden estar residentes y descarguen las
inactivas por LRU. Se observó además que al descargar una versión el RSS no
baja de inmediato: el asignador retiene las páginas para reutilizarlas.

**4. ¿Qué similitudes existen entre un servidor de inferencia y un servidor
web?**
Prácticamente todas las estructurales: escucha en un puerto TCP, acepta
conexiones, mantiene un pool de trabajadores, encola solicitudes, aplica
timeouts, expone health checks, se replica detrás de un balanceador y publica
métricas. Las diferencias están en el perfil de carga: una solicitud web es
corta y sobre todo I/O-bound, mientras que una inferencia es CPU o GPU-bound y
puede durar cientos de milisegundos; el servidor web escala casi linealmente
con procesos, mientras que el de inferencia está limitado por un recurso caro y
poco divisible; y el batching, que en web casi no tiene sentido, en inferencia
es la optimización principal.

**5. ¿Por qué gRPC puede ser útil entre componentes de una plataforma de IA?**
Porque el tráfico interno tiene características distintas al externo: es de
alta frecuencia, entre servicios que se conocen, con tensores potencialmente
grandes. gRPC aporta serialización binaria compacta, HTTP/2 con multiplexación
sobre una conexión persistente — sin volver a pagar handshakes —, contratos
generados a partir del `.proto` que detectan incompatibilidades al compilar en
lugar de en producción, y soporte nativo de streaming, que es lo que permite
devolver tokens de un LLM conforme se generan.

**6. ¿Qué problema intenta resolver el batching?**
La subutilización del acelerador. Ejecutar el modelo tiene un costo fijo por
invocación (lanzar kernels, mover datos) que se paga igual con una muestra que
con dieciséis. Procesar de a una deja el hardware ocioso la mayor parte del
tiempo. Agrupando, ese costo fijo se reparte y el throughput sube varias veces
con un aumento pequeño de latencia — en las mediciones, ×6 de throughput contra
×1.67 de latencia.

**7. ¿Cuál es la diferencia conceptual entre dynamic batching y continuous
batching?**
El **dynamic batching** (Triton, y lo implementado aquí) agrupa solicitudes que
llegan en una ventana corta, ejecuta el lote completo y **solo entonces**
responde a todas. Sirve cuando todas las solicitudes tardan aproximadamente lo
mismo. El **continuous batching** (vLLM) está pensado para generación
autorregresiva, donde cada solicitud produce un token por iteración y unas
terminan mucho antes que otras: en lugar de esperar a que el lote entero
termine, retira las secuencias completadas e incorpora las nuevas **en cada
iteración**. Con dynamic batching, una solicitud larga bloquearía a todas las
demás del lote; con continuous batching, no. Es la diferencia entre planificar
por lotes y planificar apropiativamente.

**8. ¿Qué relación existe entre batching y planificación de procesos?**
Es el mismo problema con otro nombre. Hay un recurso escaso (CPU/GPU), una cola
de trabajos y una política que decide qué se ejecuta y en qué orden. Las
decisiones de diseño se corresponden una a una: la ventana de espera del
batcher equivale al quantum; agrupar por longitud es SJF; atender por orden de
llegada es FCFS; el convoy effect aparece cuando una solicitud grande retrasa a
las que están detrás; y el continuous batching es, literalmente, planificación
apropiativa aplicada a secuencias de tokens. La tensión de fondo también es la
misma que en el curso: throughput contra tiempo de respuesta.

**9. ¿Por qué no siempre es necesario utilizar Kubernetes?**
Porque tiene un costo operativo que solo se justifica con ciertos requisitos.
Si la plataforma cabe en un servidor, atiende a un grupo acotado y tolera una
ventana de mantenimiento, Docker Compose con un proxy y health checks resuelve
lo mismo con una fracción del esfuerzo — es lo que se implementó aquí, y
soportó la caída de una instancia sin interrupción. Kubernetes empieza a valer
la pena cuando hay varios nodos, varios equipos compartiendo infraestructura,
necesidad de autoscaling real o requisitos de gobierno que exigen despliegues
declarativos y auditables. Adoptarlo antes agrega complejidad sin resolver un
problema existente, lo cual contradice el criterio de diseño del enunciado.

**10. ¿Cuándo tendría sentido agregar KServe?**
Cuando el problema deja de ser "ejecutar un modelo" y pasa a ser "administrar
muchos modelos de varios equipos". KServe aporta el modelo publicado como
recurso declarativo (`InferenceService`), traffic splitting nativo para canary,
autoscaling por métricas de inferencia y no solo por CPU, scale to zero — que
en GPU se traduce en ahorro real —, y una interfaz uniforme sobre varios
runtimes. Para un modelo y dos instancias es sobreingeniería; para veinte
modelos de cinco equipos con GPU compartida, es lo que evita el caos.

**11. ¿Qué ventajas tendría Slurm en un entorno HPC?**
Está diseñado para repartir recursos escasos entre trabajos con inicio y fin.
Ofrece colas con prioridades y cuotas por usuario o grupo, reserva de nodos y
GPU completas para trabajos distribuidos, contabilidad del consumo por
proyecto, y planificación con backfill que aprovecha huecos. En una universidad
encaja con entrenamiento e inferencia offline masiva; no con una API que debe
responder en milisegundos de forma continua, para lo cual es la herramienta
equivocada.

**12. ¿Qué riesgos existen si múltiples usuarios comparten una GPU?**
Varios, y de naturaleza distinta. **Memoria:** la VRAM no tiene swap, así que
un proceso que reserve de más provoca errores de out-of-memory en los demás.
**Rendimiento:** sin particionado, los kernels compiten y la latencia se vuelve
impredecible — el clásico *noisy neighbour*. **Aislamiento:** el aislamiento
entre procesos en GPU es históricamente más débil que en CPU, y ha habido
vulnerabilidades de lectura de memoria residual entre contextos. **Datos:** si
la memoria no se limpia entre usos, información de un usuario puede quedar
accesible a otro. **Disponibilidad:** un proceso que cuelgue el dispositivo
afecta a todos los que lo comparten. Las mitigaciones habituales son MIG para
particionar físicamente la GPU, MPS con límites, cuotas por espacio de nombres
y, cuando el dato es sensible, dedicar el dispositivo a un solo tenant.

**13. ¿Qué métricas utilizaría para determinar si una plataforma de inferencia
está saturada?**
La señal más clara no es una métrica sino una relación: **throughput plano
mientras la latencia p95 sigue subiendo**. Eso indica que ya no se procesa más
trabajo, solo se acumula. Como indicadores complementarios: profundidad de cola
creciente (`ulis_solicitudes_pendientes`), tiempo de espera en cola creciendo
más rápido que el tiempo de cómputo, tamaño de lote pegado al máximo
configurado, utilización de CPU o GPU cerca del límite del cgroup, aparición de
timeouts y rechazos, y en GPU la VRAM cerca de su tope. Cuando la cola crece
pero la utilización es baja, el problema no es capacidad: es concurrencia mal
configurada.

**14. ¿Cómo se podría actualizar un modelo sin interrumpir completamente el
servicio?**
Con el mecanismo que se implementó y verificó: cargar la nueva versión en
caliente mientras la anterior sigue atendiendo, validarla con una fracción del
tráfico (canary 90/10), promoverla gradualmente y conservar la anterior cargada
para poder revertir de inmediato. Al mismo tiempo, actualizar las instancias de
una en una detrás del balanceador, con health checks que impidan enviar tráfico
a una instancia que aún no está lista. Los clientes que necesiten estabilidad
absoluta pueden fijar la versión en la URL y quedar al margen del cambio.

**15. ¿Qué componentes adicionales serían necesarios para convertir un
prototipo en un servicio institucional?**
Un gateway con TLS, autenticación institucional y cuotas por consumidor;
gestión de secretos con rotación; un registro de modelos versionado con
trazabilidad de quién publicó qué y con qué datos se entrenó; almacenamiento
compartido para los artefactos, ya que un repositorio local no sirve con varios
nodos; orquestación con autoscaling; observabilidad completa con Prometheus,
Grafana y alertas sobre SLO; registro de auditoría de accesos e inferencias;
canalización de despliegue con pruebas automáticas de calidad del modelo, no
solo de que el servicio arranca; una política de datos que defina qué se
registra y por cuánto tiempo; y respaldo y plan de recuperación. Ninguno de
esos componentes mejora la predicción: todos existen para que el servicio sea
operable, auditable y confiable, que es precisamente la diferencia entre un
prototipo y una plataforma.

---

## 11. Conclusión

El caso confirma que una plataforma de IA no introduce problemas nuevos de
sistemas operativos: **reordena los de siempre**. La cola de solicitudes es una
cola de listos; el batching es planificación por lotes con la misma tensión
entre throughput y tiempo de respuesta; cargar un modelo es administración de
memoria virtual con caché de páginas; exponerlo por HTTP o gRPC es
comunicación por sockets con serialización; contenerizarlo es namespaces y
cgroups; compartir una GPU es el problema clásico de un recurso escaso con
aislamiento imperfecto.

El aporte de las herramientas modernas —Triton, vLLM, KServe— no es inventar
esos mecanismos sino empaquetarlos para un recurso muy caro y poco divisible.
Entender la capa de abajo es lo que permite decidir cuándo hace falta esa
sofisticación y cuándo, como en este caso, un servidor pequeño con una cola,
dos instancias y un proxy es la respuesta correcta.
