#!/usr/bin/env bash
# Actividad 1b: publicar el modelo como servicio y observar procesos y puertos
source "$(dirname "$0")/../lib.sh"
log_inicio "02_publicacion.txt" "ACTIVIDAD 1b - EL MODELO COMO SERVICIO"

paso "Levantar la plataforma"
run "dc up -d"
esperar_api "$URL_API"

paso "Contenedores en ejecucion"
run "dc ps"
run "docker ps --filter name=ia- --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'"

paso "Procesos: cual carga realmente el modelo"
run "docker inspect -f '{{.Name}} PID_HOST={{.State.Pid}}' ia-inferencia1 ia-inferencia2 ia-proxy"
echo
echo "Procesos dentro del contenedor inferencia1:"
run "dc exec -T inferencia1 ps -eo pid,user,rss,vsz,comm --sort=-rss | head -n 8"
echo
echo "Los mismos procesos vistos desde el host WSL (un solo kernel):"
run "ps -eo pid,user,rss,comm,args | grep -E '[u]vicorn|[h]aproxy' | head -n 10"

paso "Memoria antes y despues de cargar el modelo"
run "api GET $URL_I1/v2/servidor/info"
echo "  rss_sin_modelos_mb = memoria del proceso antes de cargar los pesos"
echo "  rss_mb             = memoria actual con el modelo cargado"

paso "Puertos que abre la plataforma"
run "ss -lntp 2>/dev/null | grep -E ':(9080|9081|9082|9181|9182|9404)\\b' || echo '(revisar con docker ps)'"

paso "Consumo de recursos"
run "docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.PIDs}}'"

paso "Primera consulta al modelo publicado"
run "api GET $URL_API/v2/health/ready"
run "api GET $URL_API/v2/models"
run "api POST $URL_API/v2/models/$MODELO/infer '{\"inputs\":[[5.1,3.5,1.4,0.2],[6.7,3.1,4.4,1.4]]}'"

log_fin
