"""Paso 2.7.5 (F-4): qué ve el alumno en una pregunta de teoría cuando Gemini no responde.

Igual que `fallback.py`, cada caso va en su propio proceso porque la clave se lee al importar `tutor`:
  python bench/tutor/apuntes_caida.py normal        y        python bench/tutor/apuntes_caida.py gemini_caida
Mide si el tutor responde, si cita los apuntes y si avisa de que no ha podido consultarlos.
"""
import asyncio
import contextlib
import io
import os
import re
import sys

CASO = sys.argv[1] if len(sys.argv) > 1 else "normal"
if CASO == "gemini_caida":
    os.environ["GOOGLE_API_KEY"] = "clave-invalida-para-la-prueba-de-caida"

from _agente import MODELOS, PROYECTOS, c, guardar_privado  # noqa: E402
import tutor  # noqa: E402

CONSULTA = "¿qué es un puntero y para qué sirve en C++?"
# APUNTES_PROYECTO=ninguno repite la medida sin proyecto abierto (archivo aparte); por defecto, el proyecto `media` del banco original
PROYECTO = os.getenv("APUNTES_PROYECTO", "media")
NOMBRE = "tutor_apuntes_caida" if PROYECTO == "media" else f"tutor_apuntes_caida_{PROYECTO}"
N = 10
AVISO = re.compile(r"no (he podido|pude|puedo) (consultar|acceder)|apuntes .{0,40}no (est[aá]n|est[aá] disponible)", re.I)
CITA = re.compile(r"diapositiva|slide|\]\(http", re.I)


async def main() -> None:
    out = c.Csv(NOMBRE, ["caso", "rep", "ms", "respondio", "paso_a_groq", "cita_apuntes", "avisa_sin_apuntes", "caracteres"],
                MODELOS, reanudar=True)
    try:
        for rep in range(N):
            salida = io.StringIO()
            with c.Crono() as t, contextlib.redirect_stdout(salida):
                texto = await tutor.get_socratic_response_async([{"role": "user", "content": CONSULTA}], PROYECTOS[PROYECTO], "", "cpp")
            registro = salida.getvalue()
            out.fila(caso=CASO, rep=rep, ms=round(t.ms), respondio=int(bool(texto) and "ha ocurrido un error" not in texto),
                     paso_a_groq=int("Fallback a Secundario" in registro), cita_apuntes=int(bool(CITA.search(texto))),
                     avisa_sin_apuntes=int(bool(AVISO.search(texto))), caracteres=len(texto))
            guardar_privado(NOMBRE.replace("tutor_", ""), {"caso": CASO, "rep": rep, "proyecto": PROYECTO, "texto": texto})
            print(CASO, rep, round(t.ms), flush=True)
            await asyncio.sleep(8)
    finally:
        out.cerrar()
        await tutor.stop_tutor_runtime()


if __name__ == "__main__":
    asyncio.run(main())
