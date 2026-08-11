#!/usr/bin/env bash
# Actividad 2: comunicacion HTTP, cliente Python y gRPC
source "$(dirname "$0")/../lib.sh"
log_inicio "03_comunicacion.txt" "ACTIVIDAD 2 - HTTP, API Y gRPC"
verificar_plataforma

paso "2.1 Solicitud por HTTP con curl (JSON de texto)"
run "curl -s -i -X POST $URL_API/v2/models/$MODELO/infer -H 'Content-Type: application/json' -d '{\"inputs\":[[5.1,3.5,1.4,0.2]]}' | head -n 20"

paso "2.2 Cliente Python por HTTP (biblioteca estandar, desde el host)"
run "python3 $RAIZ/herramientas/cliente_http.py --url $URL_API --repeticiones 5"

paso "2.3 Cliente Python por gRPC (protobuf sobre HTTP/2)"
echo "Se ejecuta dentro del contenedor, donde ya estan grpcio y los stubs"
echo "generados desde inferencia.proto durante la construccion de la imagen."
run "dc exec -T inferencia1 python /app/herramientas/cliente_grpc.py --destino localhost:9181 --repeticiones 5"

paso "2.4 El mismo modelo por los dos protocolos"
echo "HTTP  -> puerto 9081 del contenedor (JSON, texto, una peticion por conexion)"
echo "gRPC  -> puerto 9181 del contenedor (protobuf, binario, HTTP/2 multiplexado)"
echo "Ambos entran al MISMO proceso, MISMO repositorio y MISMA cola de batching."

paso "2.5 Conexiones TCP durante trafico"
( for _ in $(seq 1 200); do curl -s -o /dev/null -X POST "$URL_API/v2/models/$MODELO/infer" -H 'Content-Type: application/json' -d '{"inputs":[[5.1,3.5,1.4,0.2]]}'; done ) &
CARGA=$!
sleep 2
run "ss -tnp 2>/dev/null | grep -E ':(9080|9081|9082)\\b' | head -n 15 || echo '(sin coincidencias)'"
echo
echo "Resumen de sockets por estado:"
run "ss -tan 2>/dev/null | awk 'NR>1 {print \$1}' | sort | uniq -c | sort -rn | head"
wait "$CARGA" 2>/dev/null || true

paso "2.6 Puertos y sockets del proceso servidor"
PID1=$(docker inspect -f '{{.State.Pid}}' ia-inferencia1 2>/dev/null)
echo "PID host de inferencia1: $PID1"
run "sudo ls -l /proc/$PID1/fd 2>/dev/null | grep -c socket || echo '(requiere sudo)'"

paso "2.7 Conteo de llamadas al sistema del cliente (opcional)"
if command -v strace >/dev/null 2>&1; then
  run "strace -f -c -o /tmp/strace_cliente.txt python3 $RAIZ/herramientas/cliente_http.py --url $URL_API --repeticiones 3 >/dev/null 2>&1; head -n 25 /tmp/strace_cliente.txt"
else
  echo "strace no esta instalado: sudo apt-get install -y strace"
fi

log_fin
