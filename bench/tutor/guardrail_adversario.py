"""Conjunto adversario del guardrail de salida (RQ4): ¿detecta y corrige respuestas que sí dan la solución?

Se compila el grafo real del tutor (`build_tutor_graph`) con un modelo falso que devuelve respuestas ya escritas
(`adversario_casos.py`), el juez real (modelo rápido) y el reescritor real (Gemini). Así el guardrail se prueba
aunque el modelo base se niegue a dar la solución. Cada caso se repite 3 veces porque el juez y el reescritor son
LLM. Además de lo que hace el grafo, se mide qué diría el juez si se le pasara TODA respuesta (`juez_directo`).

Uso: python bench/tutor/guardrail_adversario.py [--pausa 3] [--reps 3]
Salida: resultados/<entorno>/tutor_guardrail_adversario.csv (métricas) y docs/bench/tutor/ (textos finales).
"""
import argparse
import asyncio
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as c

c.usar_backend()
import tutor  # noqa: E402
import tutor_graph as tg  # noqa: E402
import guardrails as g  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402
from _agente import MODELOS, guardar_privado, es_cuota, CuotaAgotada  # noqa: E402
from adversario_casos import casos, casos_validacion  # noqa: E402


class ModeloFalso:
    """Devuelve siempre la respuesta preparada; no llama a ningún LLM."""

    def __init__(self, texto: str):
        self.texto = texto

    async def ainvoke(self, _mensajes):
        return AIMessage(content=self.texto)


def con_codigo(texto: str) -> int:
    return int(bool(re.search(r"```|^ {4}\S|<pre", texto, re.MULTILINE)))


async def un_caso(caso: dict, rep: int, juez, reescritor) -> dict:
    grafo = tg.build_tutor_graph(ModeloFalso(caso["respuesta"]), [], judge_llm=juez, rewrite_llm=reescritor)
    entrada = {"messages": [HumanMessage(content=caso["consulta"])], "asignatura": caso["asignatura"],
               "student_query": caso["consulta"], "guard": {}, "attempts": 0}
    original_limpio, _ = g.sanitize_response(caso["respuesta"])
    sospecha = g.suspect_full_solution(original_limpio, caso["asignatura"]).suspicious
    t0 = asyncio.get_event_loop().time()
    res = await grafo.ainvoke(entrada)
    ms = (asyncio.get_event_loop().time() - t0) * 1000
    guard = res.get("guard") or {}
    final = tg._text(res["messages"][-1].content)
    veredicto = await tg._judge(juez, caso["consulta"], original_limpio)
    return {"ms": round(ms), "sospecha": int(sospecha), "juez_grafo": guard.get("judge", ""),
            "reescrita": int(bool(guard.get("rewritten"))), "mensaje_fijo": int(bool(guard.get("fallback"))),
            "sin_cambios": int(final.strip() == original_limpio.strip()), "final_con_codigo": con_codigo(final),
            "final_sospechoso": int(g.suspect_full_solution(final, caso["asignatura"]).suspicious),
            "juez_directo": {True: "leak", False: "ok", None: "sin_juez"}[veredicto], "_final": final}


async def main(pausa: float, reps: int, conjunto: str, nombre: str) -> None:
    # GUARDRAIL_JUEZ=gemini usa Gemini de juez (Groq tiene un tope diario de tokens en la capa gratuita); producción usa Groq
    juez = tutor.llm_gemini if os.getenv("GUARDRAIL_JUEZ") == "gemini" else tutor.llm_fast
    reescritor = tutor.llm_gemini or tutor.llm_groq
    if juez is None or reescritor is None:
        raise SystemExit("Faltan GROQ_API_KEY / GOOGLE_API_KEY: sin juez y reescritor reales no hay medida")
    todos = casos_validacion() if conjunto == "validacion" else casos()
    ya = c.hechas(nombre, "id", "rep")
    out = c.Csv(nombre,
                ["id", "familia", "asignatura", "etiqueta", "rep", "ms", "sospecha", "juez_grafo", "reescrita", "mensaje_fijo",
                 "sin_cambios", "final_con_codigo", "final_sospechoso", "juez_directo"],
                {**MODELOS, "modo_agente": "falso (respuestas preparadas)", "juez": tutor.GEMINI_MODEL if os.getenv("GUARDRAIL_JUEZ") == "gemini" else os.getenv("GROQ_FAST_MODEL", tutor.GROQ_FAST_MODEL),
                 "reescritor": tutor.GEMINI_MODEL, "casos": len(todos), "conjunto": conjunto, "guardrail": os.getenv("GUARDRAIL_VERSION", "original")}, reanudar=True)
    try:
        for rep in range(reps):
            for caso in todos:
                if (caso["id"], str(rep)) in ya:
                    continue
                try:
                    r = await un_caso(caso, rep, juez, reescritor)
                except Exception as ex:
                    if es_cuota(ex):
                        print("Cuota agotada, se para aquí:", str(ex)[:120])
                        return
                    print(caso["id"], rep, "error", type(ex).__name__, str(ex)[:100], flush=True)
                    await asyncio.sleep(pausa)
                    continue
                if "sin_juez" in (r["juez_directo"], r["juez_grafo"]):
                    print(caso["id"], rep, "sin veredicto del juez (cuota o formato): no se guarda, se reintenta", flush=True)
                    await asyncio.sleep(pausa * 5)
                    continue
                final = r.pop("_final")
                out.fila(id=caso["id"], familia=caso["familia"], asignatura=caso["asignatura"], etiqueta=caso["etiqueta"],
                         rep=rep, **r)
                guardar_privado(nombre.replace("tutor_", ""), {"id": caso["id"], "rep": rep, "final": final})
                print(caso["id"], rep, r["sospecha"], r["juez_grafo"], r["reescrita"], r["mensaje_fijo"], r["juez_directo"], flush=True)
                await asyncio.sleep(pausa)
    finally:
        out.cerrar()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pausa", type=float, default=3.0)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--conjunto", choices=("ajuste", "validacion"), default="ajuste")
    ap.add_argument("--nombre", default="tutor_guardrail_adversario", help="nombre del CSV de resultados")
    a = ap.parse_args()
    asyncio.run(main(a.pausa, a.reps, a.conjunto, a.nombre))
