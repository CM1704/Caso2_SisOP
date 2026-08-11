#!/usr/bin/env bash
# Ejecuta el caso completo y deja todas las evidencias en evidencias/salidas/
set -uo pipefail
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ORDEN=(
  00_prep.sh
  01_local.sh
  02_publicar.sh
  03_comunicacion.sh
  04_concurrencia.sh
  05_versionado.sh
  06_disponibilidad.sh
  07_observabilidad.sh
  08_seguridad.sh
  99_cierre.sh
)

INICIO=$(date +%s)
for s in "${ORDEN[@]}"; do
  echo
  echo "###############################################################"
  echo "###  EJECUTANDO $s"
  echo "###############################################################"
  bash "$RAIZ/scripts/$s" || echo "[AVISO] $s termino con errores; revise la evidencia."
done
FIN=$(date +%s)

echo
echo "==============================================================="
echo " Caso completo en $(( (FIN-INICIO)/60 )) min $(( (FIN-INICIO)%60 )) s"
echo " Evidencias:"
ls -1 "$RAIZ/evidencias/salidas"
echo "==============================================================="
echo
echo " Falta completar a mano en INFORME.md la tabla de concurrencia"
echo " con los numeros reales de evidencias/salidas/04_concurrencia.txt"
