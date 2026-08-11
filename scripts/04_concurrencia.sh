#!/usr/bin/env bash
# Actividad 3: concurrencia, planificacion de solicitudes y batching
source "$(dirname "$0")/../lib.sh"
log_inicio "04_concurrencia.txt" "ACTIVIDAD 3 - CONCURRENCIA Y BATCHING"
verificar_plataforma

paso "3.1 Escenario A: batching dinamico ACTIVADO"
run "api GET $URL_I1/v2/servidor/info"
( sleep 12; docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}' > /tmp/stats_batching_on.txt 2>&1 ) &
run "python3 $RAIZ/herramientas/carga.py --url $URL_API --niveles $NIVELES --duracion $DURACION_NIVEL --etiqueta 'batching ON'"
wait 2>/dev/null || true
echo
echo "Uso de recursos durante la prueba:"
cat /tmp/stats_batching_on.txt 2>/dev/null || true

paso "3.2 Recrear las instancias con batching DESACTIVADO"
echo "Misma plataforma, misma carga, unica diferencia: cada solicitud se"
echo "ejecuta sola en el motor en lugar de agruparse en un lote."
run "BATCHING=off dc up -d --force-recreate inferencia1 inferencia2"
esperar_api "$URL_API"
run "api GET $URL_I1/v2/servidor/info"

paso "3.3 Escenario B: batching dinamico DESACTIVADO"
run "python3 $RAIZ/herramientas/carga.py --url $URL_API --niveles $NIVELES --duracion $DURACION_NIVEL --etiqueta 'batching OFF'"

paso "3.4 Restaurar la configuracion con batching activado"
run "BATCHING=on dc up -d --force-recreate inferencia1 inferencia2"
esperar_api "$URL_API"

paso "3.5 Metricas de cola y lote tras las pruebas"
run "curl -s $URL_I1/metrics | grep -E 'lote_promedio|lotes_ejecutados|espera_cola|pendientes|solicitudes_total'"

paso "3.6 Lectura de los resultados"
cat <<'TXT'
  Lo que hay que observar en las dos tablas:

  - Con batching ON el throughput crece mucho mas rapido que la latencia
    al subir la concurrencia, y el "lote efectivo medio" sube de 1 hacia
    el maximo configurado. El servidor esta amortizando el costo fijo de
    cada ejecucion del modelo entre varias solicitudes.
  - Con batching OFF cada solicitud paga el costo completo, la cola crece
    y la latencia sube casi proporcionalmente a la concurrencia.
  - En ambos casos, pasado cierto punto, agregar clientes ya no aumenta el
    throughput: solo alarga la cola. Ese es el punto de saturacion.
TXT

log_fin
