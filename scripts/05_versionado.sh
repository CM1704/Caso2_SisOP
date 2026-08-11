#!/usr/bin/env bash
# Actividad 4: versionado y ciclo de vida de modelos
source "$(dirname "$0")/../lib.sh"
log_inicio "05_versionado.txt" "ACTIVIDAD 4 - VERSIONADO Y CICLO DE VIDA"
verificar_plataforma

paso "4.1 Estado inicial del repositorio de modelos"
run "api GET $URL_I1/v2/models/$MODELO"
echo "Estructura en disco (equivalente al model_repository de Triton):"
run "find $RAIZ/modelos -maxdepth 3 | sort"

paso "4.2 Memoria antes de cargar la version 2"
run "curl -s $URL_I1/metrics | grep -E 'memoria_rss_bytes|modelos_cargados'"
run "docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}' | head -n 4"

paso "4.3 Cargar la version 2 en caliente, sin reiniciar el servicio"
run "api POST $URL_I1/v2/repository/models/$MODELO/versions/2/load"
run "api POST $URL_I2/v2/repository/models/$MODELO/versions/2/load"
echo "El servicio nunca dejo de responder:"
run "api GET $URL_API/v2/health/ready"

paso "4.4 Memoria con DOS versiones cargadas simultaneamente"
run "curl -s $URL_I1/metrics | grep -E 'memoria_rss_bytes|modelos_cargados'"
run "docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}' | head -n 4"
run "api GET $URL_I1/v2/models/$MODELO"

paso "4.5 Seleccion explicita de version por parte del cliente"
run "api POST $URL_API/v2/models/$MODELO/versions/1/infer '{\"inputs\":[[5.1,3.5,1.4,0.2]]}'"
run "api POST $URL_API/v2/models/$MODELO/versions/2/infer '{\"inputs\":[[5.1,3.5,1.4,0.2]]}'"
echo "Misma entrada, distinta salida: son dos artefactos distintos."

paso "4.6 Despliegue canary: 90 % a la version 1, 10 % a la version 2"
run "api POST $URL_I1/v2/repository/models/$MODELO/trafico '{\"1\":90,\"2\":10}'"
run "api POST $URL_I2/v2/repository/models/$MODELO/trafico '{\"1\":90,\"2\":10}'"
echo
echo "Reparto real sobre 100 solicitudes sin version explicita:"
reparto_instancias 100

paso "4.7 Promocion a la version 2 (100 % del trafico)"
run "api POST $URL_I1/v2/repository/models/$MODELO/trafico '{\"1\":0,\"2\":100}'"
run "api POST $URL_I2/v2/repository/models/$MODELO/trafico '{\"1\":0,\"2\":100}'"
echo "Reparto sobre 40 solicitudes:"
reparto_instancias 40

paso "4.8 Rollback inmediato a la version 1"
echo "La version 1 sigue cargada en memoria, asi que el rollback es solo un"
echo "cambio de enrutamiento: no hay que volver a leer pesos desde disco."
run "api POST $URL_I1/v2/repository/models/$MODELO/trafico '{\"1\":100,\"2\":0}'"
run "api POST $URL_I2/v2/repository/models/$MODELO/trafico '{\"1\":100,\"2\":0}'"
echo "Reparto sobre 40 solicitudes:"
reparto_instancias 40

paso "4.9 Descargar la version 2 y liberar recursos"
run "api POST $URL_I1/v2/repository/models/$MODELO/versions/2/unload"
run "api POST $URL_I2/v2/repository/models/$MODELO/versions/2/unload"
run "curl -s $URL_I1/metrics | grep -E 'memoria_rss_bytes|modelos_cargados|eventos_modelo'"
run "api GET $URL_I1/v2/models/$MODELO"

log_fin
