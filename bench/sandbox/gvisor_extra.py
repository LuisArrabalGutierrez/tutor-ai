"""Paso 2.10.2 (complemento): memoria del host por contenedor inactivo y arranque de la terminal, runc frente a runsc.

Alterna los dos runtimes repetición a repetición (runc, runsc, runc, ...) para que la deriva de la máquina no
favorezca a uno. Uso: python bench/sandbox/gvisor_extra.py [--n 10] [--reps 5] [--term 20]
"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as c

c.usar_backend()
os.environ.pop("SANDBOX_RUNTIME", None)
from routers import terminal  # noqa: E402

RUNTIMES = ["runc", "runsc"]


def _docker(*args: str) -> None:
    subprocess.run(["docker", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def mem_disponible_kib() -> int:
    with open("/proc/meminfo") as f:
        for linea in f:
            if linea.startswith("MemAvailable"):
                return int(linea.split()[1])
    raise RuntimeError("sin MemAvailable")


def memoria(n: int, reps: int) -> None:
    """Memoria que pierde el host al tener `n` contenedores inactivos, con las banderas del pool."""
    out = c.Csv("gvisor_memoria", ["rep", "runtime", "n_contenedores", "delta_kib", "kib_por_contenedor"],
                {"espera_s": 8})
    for rep in range(reps):
        for rt in RUNTIMES:
            nombres = [f"bench_mem_{i}" for i in range(n)]
            for nom in nombres:
                _docker("rm", "-f", nom)
            time.sleep(4)
            antes = mem_disponible_kib()
            for nom in nombres:
                subprocess.run(["docker", "run", "-d", "--rm", "--name", nom, "--runtime", rt, *c.BANDERAS_POOL,
                                "--security-opt", "no-new-privileges", c.IMAGEN, "sleep", "infinity"],
                               stdout=subprocess.DEVNULL, check=True)
            time.sleep(8)
            delta = antes - mem_disponible_kib()
            out.fila(rep=rep, runtime=rt, n_contenedores=n, delta_kib=delta, kib_por_contenedor=round(delta / n))
            for nom in nombres:
                _docker("rm", "-f", nom)
            print(f"memoria rep={rep} {rt}: {delta / n / 1024:.1f} MiB por contenedor", flush=True)
    out.cerrar()


def term_ms(rt: str) -> float:
    """Desde `docker run -i` con los argumentos de la terminal hasta recibir la respuesta a un `echo`."""
    nombre = "bench_term_x"
    _docker("rm", "-f", nombre)
    os.environ["SANDBOX_RUNTIME"] = rt
    args = ["docker", "run", "-i", "--rm", *terminal.docker_run_args(nombre)]
    t0 = time.perf_counter()
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    p.stdin.write(b"echo LISTO_$((20+22))\nexit\n")
    p.stdin.flush()
    salida = p.stdout.read()
    ms = (time.perf_counter() - t0) * 1000
    p.wait()
    if b"LISTO_42" not in salida:
        raise RuntimeError(f"la terminal {rt} no respondió: {salida[:200]!r}")
    return ms


def terminal_arranque(n: int) -> None:
    out = c.Csv("gvisor_terminal", ["rep", "runtime", "calentamiento", "ms"], {"descartadas_calentamiento": 2})
    for rep in range(n + 2):
        for rt in RUNTIMES:
            ms = term_ms(rt)
            out.fila(rep=rep, runtime=rt, calentamiento=int(rep < 2), ms=round(ms, 2))
        print(f"terminal rep={rep}", flush=True)
    os.environ.pop("SANDBOX_RUNTIME", None)
    out.cerrar()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--term", type=int, default=20)
    a = ap.parse_args()
    memoria(a.n, a.reps)
    terminal_arranque(a.term)
