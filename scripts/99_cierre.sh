#!/usr/bin/env bash
# Cierre y verificacion final
source "$(dirname "$0")/../lib.sh"
log_inicio "99_cierre.txt" "CIERRE DEL CASO"

paso "Estado final de la plataforma"
run "dc ps"
run "api GET $URL_API/v2/health/ready"
run "api GET $URL_API/v2/models"

paso "Los otros trabajos del curso no fueron afectados"
run "ss -ltnp 2>/dev/null | grep -E ':(803|8404|18080|18404)\\b' || echo '(esos puertos no estan en uso en este momento; este caso nunca los ocupo)'"
run "docker ps --format 'table {{.Names}}\t{{.Ports}}'"

paso "Resumen de evidencias"
run "ls -1 $EVID"

echo
echo "Para detener la plataforma:"
echo "   cd $RAIZ && docker compose down"
echo "Para detener y borrar tambien la imagen construida:"
echo "   cd $RAIZ && docker compose down --rmi local"

log_fin
