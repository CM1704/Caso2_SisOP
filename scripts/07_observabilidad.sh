#!/usr/bin/env bash
# Seccion 4: observabilidad
source "$(dirname "$0")/../lib.sh"
log_inicio "07_observabilidad.txt" "OBSERVABILIDAD"
verificar_plataforma

paso "Generar trafico para tener metricas frescas"
run "python3 $RAIZ/herramientas/carga.py --url $URL_API --niveles 4 --duracion 8"

paso "Metricas expuestas por el servidor (formato Prometheus)"
run "curl -s $URL_I1/metrics"

paso "Metricas de la segunda instancia (resumen)"
run "curl -s $URL_I2/metrics | grep -E 'solicitudes_total|latencia_segundos_count|memoria_rss_bytes|lote_promedio'"

paso "Metricas de contenedor: CPU, RAM y limites (cgroups)"
run "docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}\t{{.BlockIO}}\t{{.PIDs}}'"

paso "Metricas de GPU"
if command -v nvidia-smi >/dev/null 2>&1; then
  run "nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total --format=csv"
else
  echo "Sin GPU NVIDIA visible en este host."
  echo "En una plataforma con GPU las metricas equivalentes serian:"
  echo "  utilization.gpu  -> ocupacion de los SM (analogo a %CPU)"
  echo "  memory.used      -> VRAM ocupada por pesos, activaciones y cache KV"
  echo "  encoder/decoder  -> uso de motores especializados"
  echo "y se exportarian con DCGM-Exporter hacia Prometheus."
fi

paso "Latencia observada por el proxy (HAProxy)"
run "curl -s '$URL_STATS;csv' | cut -d, -f1,2,5,8,9,18 | column -s, -t | head -n 12"

paso "Logs del servidor de inferencia"
run "dc logs --tail 25 inferencia1"

paso "Prometheus (perfil opcional)"
echo "Para levantarlo:  docker compose --profile observabilidad up -d prometheus"
echo "Consulta luego:   $URL_PROMETHEUS/targets"
if curl -sf "$URL_PROMETHEUS/-/ready" >/dev/null 2>&1; then
  run "curl -s '$URL_PROMETHEUS/api/v1/query?query=ulis_solicitudes_total' | head -c 600"
else
  echo "(Prometheus no esta levantado en este momento)"
fi

paso "Que metricas indican saturacion"
cat <<'TXT'
  ulis_solicitudes_pendientes         -> crece = la cola no se vacia
  ulis_espera_cola_segundos_promedio  -> crece mas rapido que el computo
  ulis_lote_promedio cerca del maximo -> el batcher ya no puede absorber mas
  latencia p95 subiendo con throughput plano -> punto de saturacion
  %CPU en el limite del cgroup        -> falta capacidad, no falta software
TXT

log_fin
