#!/usr/bin/env bash
# Preparacion: control de puertos, construccion de la imagen y repositorio de modelos
source "$(dirname "$0")/../lib.sh"
log_inicio "00_preparacion.txt" "PREPARACION DEL AMBIENTE"

paso "Sistema y herramientas"
run "hostnamectl 2>/dev/null | head -n 8 || uname -a"
run "docker --version"
run "docker compose version"
run "nproc; free -h | head -n 2"

paso "Control de puertos"
echo "Puertos de este caso      : $PUERTOS_CASO2"
echo "Puertos de otros trabajos : $PUERTOS_RESERVADOS"
echo "  803 / 8404    -> Taller 2 y Laboratorio 3 (WordPress HA)"
echo "  18080 / 18404 -> proyecto CacheProxy"
echo
echo "Estado actual de los puertos en escucha:"
run "ss -ltnp 2>/dev/null | grep -E ':(9080|9081|9082|9099|9181|9182|9404|803|8404|18080|18404)\\b' || echo '(ninguno de los puertos de interes esta ocupado)'"
echo
CHOQUE=0
for p in $PUERTOS_CASO2; do
  if ss -ltn 2>/dev/null | grep -qE ":$p\b"; then
    echo "[AVISO] el puerto $p ya esta ocupado por otro proceso"
    CHOQUE=1
  fi
done
[ "$CHOQUE" -eq 0 ] && echo "[OK] todos los puertos del caso estan libres"
echo
echo "Puertos publicados por contenedores en ejecucion:"
run "docker ps --format 'table {{.Names}}\t{{.Ports}}'"

paso "GPU"
if command -v nvidia-smi >/dev/null 2>&1; then
  run "nvidia-smi"
else
  echo "No se detecta nvidia-smi en este host."
  echo "La plataforma se ejecuta sobre CPU con ONNX Runtime"
  echo "(CPUExecutionProvider). El analisis de GPU del informe es conceptual,"
  echo "tal como permite el enunciado."
fi

paso "Construir la imagen del servidor de inferencia"
run "dc build"

paso "Generar el repositorio de modelos (dos versiones)"
mkdir -p "$RAIZ/modelos"
# Si Docker creo el directorio del bind mount, quedo como root y el
# generador (que corre sin privilegios) no podria escribir en el.
if [ ! -w "$RAIZ/modelos" ]; then
  run "sudo chown -R \"\$(id -u):\$(id -g)\" $RAIZ/modelos"
fi
run "dc run --rm --user \"\$(id -u):\$(id -g)\" generador"
if [ -z "$(find "$RAIZ/modelos" -name '*.onnx' -print -quit)" ]; then
  echo "[ERROR] no se generaron los modelos: el resto del caso fallara."
  exit 1
fi
run "find $RAIZ/modelos -type f -printf '%10s  %p\\n' | sort -k2"
run "cat $RAIZ/modelos/$MODELO/config.json"

log_fin
