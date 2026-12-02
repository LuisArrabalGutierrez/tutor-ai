#!/usr/bin/env bash
# Barrido de la cuota de CPU por contenedor: la misma carga sobre /api/execute con el pool fijo y distinta
# cuota `--cpus`, para ver si el techo de compilaciones/min se mueve con la CPU. Se lanza desde el portátil.
#   bench/carga/barrido_cpus.sh                    (CPUS="0.25 0.5 1 2" POOL=3 NIVELES="50 100" REPS=3 por defecto)
set -uo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"; BENCH="$(dirname "$AQUI")"
SSH=(ssh -o BatchMode=yes -o User=luisarrabalgutierrez tutoria-vm)
export BENCH_ENTORNO=vm BENCH_COMMIT="${BENCH_COMMIT:-$("${SSH[@]}" 'git -C tutor-ai rev-parse HEAD')}"
URL=http://127.0.0.1:8100
RES="$BENCH/resultados/vm"; mkdir -p "$RES"
CPUS="${CPUS:-0.25 0.5 1 2}"; POOL="${POOL:-3}"; NIVELES="${NIVELES:-50 100}"; REPS="${REPS:-3}"
ETIQ="barrido_cpus_$(date +%d_%H%M)"
DESTINO="$RES/carga_cpus.csv"

"$BENCH/vm.sh" subir
"$BENCH/vm.sh" lanzar monitor "\$PY carga/monitor.py --etiqueta $ETIQ --segundos 21600"
"$BENCH/vm.sh" lanzar reposo "\$PY carga/reposo_produccion.py --etiqueta $ETIQ --segundos 21600"
# Vigilante: si la memoria disponible baja de 250 MB se para la API de pruebas para no arrastrar a producción
"$BENCH/vm.sh" lanzar vigilante 'while true; do d=$(awk "/MemAvailable/{print int(\$2/1024)}" /proc/meminfo); [ "$d" -lt 250 ] && pkill -f "[s]ervidor_mock.py" && echo "memoria $d MB: API de pruebas parada"; sleep 2; done'
"${SSH[@]}" -o ExitOnForwardFailure=yes -N -L 8100:127.0.0.1:8100 &
TUNEL=$!
parar_api() { "${SSH[@]}" "pkill -f '[s]ervidor_mock.py'; sleep 3; docker ps -aq --filter name=bench_api_ | xargs -r docker rm -f" >/dev/null 2>&1; }
limpiar() { kill $TUNEL 2>/dev/null; parar_api; "${SSH[@]}" "pkill -f '[c]arga/monitor.py'; pkill -f '[r]eposo_produccion.py'; pkill -f '[M]emAvailable'" >/dev/null 2>&1; "$BENCH/vm.sh" traer; }
trap limpiar EXIT

k6_a_csv() {  # cpus vus rep
  local bruto; bruto="$(mktemp)"
  k6 run -q -e URL=$URL -e MODO=constante -e VUS="$2" -e DURACION=180s --out csv="$bruto" "$AQUI/execute.js" > /dev/null 2>&1
  if [ ! -f "$DESTINO" ]; then
    { echo "# fecha_utc: $(date -u +%FT%TZ)"; echo "# entorno: vm"; echo "# commit: $BENCH_COMMIT"
      echo "# cliente: k6 $(k6 version | cut -d' ' -f2) en el portatil, por tunel SSH"
      echo "# pausa_entre_peticiones_s: 2.5"; echo "# monitor: monitor_$ETIQ.csv y reposo_$ETIQ.csv"
      echo "modo,pool,cpus,vus,rep,metrica,epoch_s,ms,resultado"; } > "$DESTINO"
  fi
  LC_ALL=C awk -F, -v p="$POOL" -v q="$1" -v v="$2" -v r="$3" '$1=="exec_ms"||$1=="docs_ms"{sub("resultado=","",$18); printf "constante,%s,%s,%s,%s,%s,%s,%.2f,%s\n", p,q,v,r,$1,$2,$3,$18}' "$bruto" >> "$DESTINO"
  rm -f "$bruto"
}

for cpus in $CPUS; do
  parar_api
  "$BENCH/vm.sh" lanzar "api_cpus$cpus" "BENCH_POOL=$POOL BENCH_CPUS=$cpus \$PY carga/servidor_mock.py --port 8100"
  for i in $(seq 40); do curl -s -o /dev/null "$URL/docs" && break; sleep 2; done
  sleep 20   # el pool se llena antes de medir
  for vus in $NIVELES; do for rep in $(seq $REPS); do
    echo "cpus $cpus, $vus clientes, rep $rep ($(date +%H:%M:%S))"
    k6_a_csv $cpus $vus $rep; sleep 70
  done; done
done
echo "barrido terminado"
