# Configuracion del Analisis de Caso 2 - Plataforma de IA

# Entrada unica a la plataforma (HAProxy)
URL_API="http://localhost:9080"
URL_STATS="http://localhost:9404/stats"

# Acceso directo a cada instancia (para comparar contra el balanceo)
URL_I1="http://localhost:9081"
URL_I2="http://localhost:9082"
GRPC_I1="localhost:9181"
GRPC_I2="localhost:9182"
URL_PROMETHEUS="http://localhost:9099"

MODELO="clasificador"

# Puertos que usa este caso
PUERTOS_CASO2="9080 9081 9082 9099 9181 9182 9404"
# Puertos de los otros trabajos del curso que NO deben verse afectados
PUERTOS_RESERVADOS="803 8404 18080 18404"

# Parametros de las pruebas de carga
NIVELES="1,2,5,10"
DURACION_NIVEL=8
