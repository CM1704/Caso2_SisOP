#!/usr/bin/env bash
# Actividad 5: disponibilidad, balanceo y escalabilidad (nivel B)
source "$(dirname "$0")/../lib.sh"
log_inicio "06_disponibilidad.txt" "ACTIVIDAD 5 - DISPONIBILIDAD Y ESCALABILIDAD"
verificar_plataforma

paso "5.1 Balanceo entre las dos instancias"
echo "Cabecera X-Servidor-Inferencia agregada por HAProxy:"
run "for i in 1 2 3 4 5 6; do curl -s -D - -o /dev/null -X POST $URL_API/v2/models/$MODELO/infer -H 'Content-Type: application/json' -d '{\"inputs\":[[5.1,3.5,1.4,0.2]]}' | grep -i 'x-servidor-inferencia'; done"
echo
echo "Reparto real sobre 40 solicitudes:"
reparto_instancias 40

paso "5.2 Estado de los health checks en HAProxy"
run "curl -s '$URL_STATS;csv' | cut -d, -f1,2,18,19,37 | column -s, -t | head -n 12"

paso "5.3 Falla de una instancia"
echo "Se detiene inferencia2 y se comprueba que el servicio NO se cae."
run "dc stop inferencia2"
sleep 6
echo "Reparto sobre 30 solicitudes con una sola instancia viva:"
reparto_instancias 30
run "curl -s '$URL_STATS;csv' | cut -d, -f1,2,18 | column -s, -t | head -n 12"
echo
echo "El servicio siguio respondiendo. El health check saco a inferencia2 del"
echo "balanceo en pocos segundos, sin intervencion manual."

paso "5.4 Recuperacion automatica"
run "dc start inferencia2"
esperar_api "$URL_I2"
sleep 4
echo "Reparto sobre 30 solicitudes tras la recuperacion:"
reparto_instancias 30

paso "5.5 Escalamiento horizontal"
echo "Estado de recursos por instancia (limites impuestos por cgroups):"
run "docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}'"
run "docker inspect -f '{{.Name}}: NanoCpus={{.HostConfig.NanoCpus}} Memoria={{.HostConfig.Memory}}' ia-inferencia1 ia-inferencia2"
echo
cat <<'TXT'
  Nivel A (servidor independiente): un proceso, sin tolerancia a fallos.
  Nivel B (esta implementacion)   : proxy + N instancias + health checks.
                                    Escala agregando instancias y sobrevive
                                    a la caida de una de ellas.
  Nivel C (orquestado)            : Kubernetes/KServe agregaria reinicio
                                    automatico, autoscaling por metricas,
                                    traffic splitting declarativo y scale
                                    to zero. No se implementa aqui: el caso
                                    no lo exige y no habria hardware que lo
                                    justifique.
TXT

log_fin
