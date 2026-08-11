#!/usr/bin/env bash
# Funciones comunes de los scripts del caso
set -uo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$RAIZ/config.sh"

EVID="$RAIZ/evidencias/salidas"
mkdir -p "$EVID" "$RAIZ/evidencias/capturas"

dc() { ( cd "$RAIZ" && docker compose "$@" ); }

log_inicio() {
  LOG="$EVID/$1"
  : > "$LOG"
  exec > >(stdbuf -oL tee -a "$LOG") 2>&1
  echo "==============================================================="
  echo "  $2"
  echo "  Fecha: $(date -Is)"
  echo "  Host : $(hostname)   Usuario: $(id -un)"
  echo "==============================================================="
}

log_fin() {
  echo
  echo "[OK] Evidencia guardada en: $LOG"
  sleep 0.5
}

paso() { echo; echo "----------------------------------------------------------------"; echo "  $*"; echo "----------------------------------------------------------------"; }

run() { echo; echo "\$ $*"; eval "$*"; }

# Imprime JSON legible sin depender de jq
json() { python3 -m json.tool 2>/dev/null || cat; }

# curl que devuelve JSON formateado
api() {
  local metodo="$1" ruta="$2" cuerpo="${3:-}"
  if [ -n "$cuerpo" ]; then
    curl -s -X "$metodo" "$ruta" -H 'Content-Type: application/json' \
         -d "$cuerpo" | json
  else
    curl -s -X "$metodo" "$ruta" | json
  fi
}

esperar_api() {
  local url="${1:-$URL_API}" intentos="${2:-60}"
  echo -n "   esperando a $url "
  for _ in $(seq 1 "$intentos"); do
    if curl -sf "$url/v2/health/ready" >/dev/null 2>&1; then
      echo " listo"; return 0
    fi
    echo -n "."; sleep 1
  done
  echo " TIEMPO AGOTADO"; return 1
}

verificar_plataforma() {
  if ! curl -sf "$URL_API/v2/health/ready" >/dev/null 2>&1; then
    echo "[AVISO] La plataforma no responde. Levantandola..."
    dc up -d
    esperar_api
  fi
}

# Cuenta cuantas veces respondio cada instancia sobre N solicitudes
reparto_instancias() {
  local n="${1:-20}" ruta="${2:-$URL_API/v2/models/$MODELO/infer}"
  for _ in $(seq 1 "$n"); do
    curl -s -X POST "$ruta" -H 'Content-Type: application/json' \
      -d '{"inputs":[[5.1,3.5,1.4,0.2]]}' \
    | python3 -c "import sys,json
try:
    d=json.load(sys.stdin); print(f\"{d['instancia']} v{d['version']}\")
except Exception: print('error')"
  done | sort | uniq -c | sort -rn
}
