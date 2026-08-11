#!/usr/bin/env bash
# Seccion 4: seguridad
source "$(dirname "$0")/../lib.sh"
log_inicio "08_seguridad.txt" "SEGURIDAD"
verificar_plataforma

CLAVE="clave-demo-caso2"

paso "8.1 Aislamiento y privilegios del contenedor"
run "dc exec -T inferencia1 id"
echo "El servidor NO corre como root: es el usuario ulis (uid 10001)."
run "docker inspect -f '{{.Name}} usuario={{.Config.User}} readonly_rootfs={{.HostConfig.ReadonlyRootfs}}' ia-inferencia1"
run "docker inspect -f '{{range .Mounts}}{{.Source}} -> {{.Destination}} (rw={{.RW}}){{\"\\n\"}}{{end}}' ia-inferencia1"
echo "El repositorio de modelos esta montado en solo lectura: el servidor"
echo "sirve modelos pero no puede alterarlos."
run "dc exec -T inferencia1 sh -lc 'touch /modelos/prueba 2>&1 || echo \"escritura denegada, como se espera\"'"

paso "8.2 Limites de recursos (cgroups)"
run "docker inspect -f '{{.Name}}: NanoCpus={{.HostConfig.NanoCpus}} Memoria={{.HostConfig.Memory}} PidsLimit={{.HostConfig.PidsLimit}}' ia-inferencia1 ia-inferencia2"

paso "8.3 Segmentacion de red"
run "docker network ls | grep -i caso2 || docker network ls"
run "docker network inspect plataforma-ia-caso2_iared -f '{{range .Containers}}{{.Name}} {{.IPv4Address}}{{\"\\n\"}}{{end}}'"
echo "Los contenedores se comunican por una red bridge propia. En produccion"
echo "los puertos 9081/9082/9181/9182 NO se publicarian al host: solo el"
echo "proxy quedaria expuesto. Aqui se publican para poder observarlos."

paso "8.4 Autenticacion de la API"
echo "Se recrean las instancias exigiendo API key y con limite de 5 req/s."
run "API_KEY=$CLAVE LIMITE_RPS=5 dc up -d --force-recreate inferencia1 inferencia2"
esperar_api "$URL_I1"
sleep 2

echo
echo "Solicitud SIN clave (se espera 401):"
run "curl -s -o /dev/null -w 'HTTP %{http_code}\\n' -X POST $URL_API/v2/models/$MODELO/infer -H 'Content-Type: application/json' -d '{\"inputs\":[[5.1,3.5,1.4,0.2]]}'"

echo "Solicitud con clave INCORRECTA (se espera 401):"
run "curl -s -o /dev/null -w 'HTTP %{http_code}\\n' -X POST $URL_API/v2/models/$MODELO/infer -H 'X-API-Key: incorrecta' -H 'Content-Type: application/json' -d '{\"inputs\":[[5.1,3.5,1.4,0.2]]}'"

echo "Solicitud con clave CORRECTA (se espera 200):"
run "curl -s -o /dev/null -w 'HTTP %{http_code}\\n' -X POST $URL_API/v2/models/$MODELO/infer -H 'X-API-Key: $CLAVE' -H 'Content-Type: application/json' -d '{\"inputs\":[[5.1,3.5,1.4,0.2]]}'"

echo "El health check sigue abierto (lo necesita el proxy):"
run "curl -s -o /dev/null -w 'HTTP %{http_code}\\n' $URL_API/v2/health/ready"

paso "8.5 Limite de solicitudes (backpressure explicito)"
echo "30 solicitudes rapidas contra un limite de 5 req/s: deben aparecer 429."
run "for i in \$(seq 1 30); do curl -s -o /dev/null -w '%{http_code} ' -X POST $URL_I1/v2/models/$MODELO/infer -H 'X-API-Key: $CLAVE' -H 'Content-Type: application/json' -d '{\"inputs\":[[5.1,3.5,1.4,0.2]]}'; done; echo"
run "curl -s $URL_I1/metrics | grep rechazos_total"

paso "8.6 Restaurar la configuracion sin autenticacion (modo laboratorio)"
run "API_KEY= LIMITE_RPS=0 dc up -d --force-recreate inferencia1 inferencia2"
esperar_api "$URL_API"
run "api GET $URL_I1/v2/servidor/info"

paso "8.7 Lo que faltaria para un servicio institucional"
cat <<'TXT'
  - TLS terminado en el proxy (aqui todo viaja en claro por loopback)
  - claves por aplicacion, con rotacion y almacenadas como secretos,
    no como variables de entorno en el compose
  - control de acceso por modelo y por version, no solo por servicio
  - cuotas por consumidor, ademas del limite global de tasa
  - registro de auditoria de quien invoco que modelo y cuando
  - politica sobre los datos de entrada: las entradas y los prompts pueden
    contener informacion sensible y no deben registrarse sin control
TXT

log_fin
