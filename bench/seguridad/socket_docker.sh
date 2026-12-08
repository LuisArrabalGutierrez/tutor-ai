#!/usr/bin/env bash
# F-8: comprueba que el socket de Docker no es accesible para cuentas ajenas al grupo docker.
# Se ejecuta EN la VM (sudo sin contraseña): bash socket_docker.sh
set -u
S=/var/run/docker.sock
echo "fecha_utc=$(date -u +%FT%TZ)"
echo "modo=$(stat -c %a $S) propietario=$(stat -c %U:%G $S)"
echo "unit_SocketMode=$(systemctl cat docker.socket 2>/dev/null | grep -m1 SocketMode | cut -d= -f2)"
for u in nobody ubuntu; do
  if sudo -n -u "$u" docker ps >/dev/null 2>&1; then echo "$u=ACCEDE"; else echo "$u=DENEGADO"; fi
done
for u in $(getent group docker | cut -d: -f4 | tr , ' '); do
  if sudo -n -u "$u" docker ps >/dev/null 2>&1; then echo "$u(grupo docker)=ACCEDE"; else echo "$u(grupo docker)=DENEGADO"; fi
done
for p in $(pgrep -f "uvicorn main:app"); do echo "uvicorn_pid=$p grupos=$(grep ^Groups /proc/$p/status | cut -f2)"; done
