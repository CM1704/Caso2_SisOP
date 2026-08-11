#!/usr/bin/env bash
# Actividad 1a: ejecutar el modelo localmente, sin servidor de inferencia
source "$(dirname "$0")/../lib.sh"
log_inicio "01_ejecucion_local.txt" "ACTIVIDAD 1a - EL MODELO SIN SERVIDOR"

paso "Ejecucion directa del modelo (proceso unico, sin API ni red)"
echo "Se ejecuta en un contenedor efimero con el mismo motor que usara el"
echo "servidor, para que la comparacion posterior sea justa."
run "dc run --rm --entrypoint python inferencia1 /app/herramientas/local.py"

paso "Version 2 del modelo, para comparar tamano y tiempo de carga"
run "dc run --rm --entrypoint python -e VERSION=2 inferencia1 /app/herramientas/local.py"

paso "Conclusion de la actividad"
cat <<'TXT'
  modelo              = el archivo .onnx (grafo de operaciones + pesos)
  motor de inferencia = ONNX Runtime: carga el grafo, lo optimiza, reserva
                        memoria de trabajo y ejecuta los kernels sobre CPU
  servidor            = todavia NO existe: no hay puerto, ni cola, ni
                        versionado, ni concurrencia. Eso se agrega despues.
TXT

log_fin
