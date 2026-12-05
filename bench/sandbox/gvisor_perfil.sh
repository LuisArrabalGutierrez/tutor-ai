#!/usr/bin/env bash
# Perfil del sobrecoste de gVisor: tres microcargas dentro del contenedor, runc y runsc alternados.
# Salida CSV: rep,runtime,carga,ms. Uso: bash gvisor_perfil.sh [repeticiones]
set -euo pipefail
N="${1:-7}"
OUT="${OUT:-resultados/vm_gvisor_extra/gvisor_perfil.csv}"
mkdir -p "$(dirname "$OUT")"
{
  echo "# fecha_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "# entorno: vm_gvisor_extra"; echo "# commit: ${BENCH_COMMIT:-f388da12a587b578df02134ace226be622f21124+gvisor(sin confirmar)}"; echo "# docker: $(docker version --format '{{.Server.Version}}')"
  echo "# cargas: syscall=2e6 getppid; ficheros=20000 open/write/close en /tmp; procesos=300 fork+exec de /bin/true"
  echo "rep,runtime,carga,ms"
} > "$OUT"
FUENTE='
#include <unistd.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/wait.h>
static double ms(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1e3+t.tv_nsec/1e6;}
int main(int c,char**v){
 double a=ms();for(int i=0;i<2000000;i++)getppid();printf("syscall,%.1f\n",ms()-a);
 a=ms();for(int i=0;i<20000;i++){int f=open("/tmp/f",O_CREAT|O_WRONLY|O_TRUNC,0644);write(f,"x",1);close(f);}printf("ficheros,%.1f\n",ms()-a);
 a=ms();for(int i=0;i<300;i++){pid_t p=fork();if(!p){execl("/bin/true","true",(char*)0);_exit(1);}waitpid(p,0,0);}printf("procesos,%.1f\n",ms()-a);
 return 0;}'
for rep in $(seq 1 "$N"); do
  for rt in runc runsc; do
    n="bench_perfil"; docker rm -f "$n" >/dev/null 2>&1 || true
    docker run -d --rm --name "$n" --runtime "$rt" --network none --memory 256m --cpus 0.5 --pids-limit 64 --cap-drop ALL \
      --security-opt no-new-privileges --read-only --tmpfs /tmp:rw,exec,nosuid,nodev,size=64m tutor-ugr-image sleep 120 >/dev/null
    docker exec "$n" bash -c "printf '%s' '$FUENTE' > /tmp/p.c && gcc -O1 -o /tmp/p /tmp/p.c" 
    docker exec "$n" /tmp/p | while IFS=, read -r carga valor; do echo "$rep,$rt,$carga,$valor" >> "$OUT"; done
    docker rm -f "$n" >/dev/null
  done
  echo "rep $rep" >&2
done
