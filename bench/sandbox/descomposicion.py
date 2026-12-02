"""Paso 2.2b: descompone el sobrecoste del sandbox en sus fases, con un contenedor del pool.

Fases (mismas órdenes que services/compiler.py): escribir el proyecto en disco, empaquetar con tar,
volcar con `docker exec -i ... tar -x`, compilar con g++ y ejecutar. Además mide un `docker exec true`
vacío, que es el coste fijo de cualquier exec. La compilación se mide en el contenedor con la cuota del pool.
Uso: python bench/sandbox/descomposicion.py [--n 30]   (BENCH_CPUS cambia la cuota, por defecto 0.5)
"""
import argparse
import asyncio
import os
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as c

c.usar_backend()
CPUS = c.fijar_cpus()
from services import compiler  # noqa: E402
from services.warm_pool import pool  # noqa: E402
from sandbox.sobrecoste import cargar  # noqa: E402

CALENTAMIENTO = 2
CAMPOS = ["programa", "rep", "calentamiento", "cpus", "escribir_ms", "tar_ms", "volcado_ms", "exec_vacio_ms",
          "compilar_ms", "ejecutar_ms", "total_ms"]


async def _exec(nombre: str, *orden: str, cwd: str = None) -> None:
    args = ["docker", "exec", *(["-w", cwd] if cwd else []), nombre, *orden]
    p = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    await p.wait()


async def main(n: int) -> None:
    out = c.Csv("sandbox_descomposicion", CAMPOS, {"descartadas_calentamiento": CALENTAMIENTO, "cpus": CPUS})
    await pool.start_pool()
    try:
        for prog in ("hola", "mediano", "makefile", "calculo"):
            archivos = cargar(prog)
            for rep in range(n + CALENTAMIENTO):
                nombre = await pool.get_container()
                try:
                    with tempfile.TemporaryDirectory(dir=compiler.LOCAL_TEMP_DIR) as d:
                        with c.Crono() as t_esc:
                            usa_mk = compiler._write_project(d, archivos)
                        script = compiler._build_script(archivos, usa_mk)
                        with c.Crono() as t_tar:
                            compiler._tar_project(d)
                        destino = f"/tmp/{uuid.uuid4()}"
                        with c.Crono() as t_vol:
                            await compiler._copy_project(d, nombre, destino)
                    with c.Crono() as t_vacio:
                        await _exec(nombre, "true")
                    # Compilar y ejecutar por separado: el script del compilador los junta en un solo exec
                    if usa_mk:
                        comp, ejec = "make > compile_log.txt 2>&1", "if [ -f ./main ]; then ./main; fi"
                    else:
                        fuentes = " ".join(f for f in archivos if f.endswith((".cpp", ".c")))
                        comp, ejec = f"g++ {fuentes} -I. -o programa.out > compile_log.txt 2>&1", "./programa.out"
                    with c.Crono() as t_comp:
                        await _exec(nombre, "bash", "-c", comp, cwd=destino)
                    with c.Crono() as t_ej:
                        await _exec(nombre, "bash", "-c", f"timeout 30 {ejec}", cwd=destino)
                finally:
                    pool.release(nombre)
                    while pool._recycling:
                        await asyncio.gather(*list(pool._recycling.values()), return_exceptions=True)
                tot = t_esc.ms + t_tar.ms + t_vol.ms + t_comp.ms + t_ej.ms
                out.fila(programa=prog, rep=rep, calentamiento=int(rep < CALENTAMIENTO), cpus=CPUS,
                         escribir_ms=round(t_esc.ms, 2), tar_ms=round(t_tar.ms, 2), volcado_ms=round(t_vol.ms, 2),
                         exec_vacio_ms=round(t_vacio.ms, 2), compilar_ms=round(t_comp.ms, 2),
                         ejecutar_ms=round(t_ej.ms, 2), total_ms=round(tot, 2))
    finally:
        await pool.stop_pool()
        out.cerrar()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    asyncio.run(main(ap.parse_args().n))
