"""Paso 2.10.3 (parcial): comprobar si producción estuvo en reposo durante una medida (se ejecuta en la VM).

Cada 2 s: conexiones TCP establecidas con el puerto de la API de producción (8000, detrás de ngrok) y CPU
de ese proceso. Si durante la medida hubo conexiones o CPU por encima del reposo, producción no estaba parada.
Solo ve tráfico que llega a ese puerto; no ve lo que ocurre dentro de otros procesos.
Uso: python bench/carga/reposo_produccion.py --etiqueta barrido --segundos 14400
"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as c


def pid_produccion() -> str:
    r = subprocess.run(["pgrep", "-f", "uvicorn main:app --host 0.0.0.0 --port 8000"], capture_output=True, text=True)
    return r.stdout.split()[0] if r.stdout.split() else ""


def ticks(pid: str) -> int:
    try:
        with open(f"/proc/{pid}/stat") as f:
            campos = f.read().rsplit(")", 1)[1].split()
        return int(campos[11]) + int(campos[12])
    except (OSError, IndexError, ValueError):
        return -1


def conexiones() -> int:
    r = subprocess.run(["ss", "-Htn", "state", "established", "( sport = :8000 )"], capture_output=True, text=True)
    return len([l for l in r.stdout.splitlines() if l.strip()])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--etiqueta", default="barrido")
    ap.add_argument("--segundos", type=int, default=3600)
    a = ap.parse_args()
    out = c.Csv(f"reposo_{a.etiqueta}", ["epoch_s", "conexiones_8000", "cpu_prod_pct", "pid_prod"], {"periodo_s": 2})
    pid = pid_produccion()
    t0, k = ticks(pid), os.sysconf("SC_CLK_TCK")
    fin = time.time() + a.segundos
    while time.time() < fin:
        time.sleep(2)
        t1 = ticks(pid)
        cpu = round(100 * (t1 - t0) / k / 2, 1) if t0 >= 0 and t1 >= 0 else ""
        out.fila(epoch_s=round(time.time(), 1), conexiones_8000=conexiones(), cpu_prod_pct=cpu, pid_prod=pid)
        t0 = t1
