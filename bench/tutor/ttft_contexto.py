"""Paso 2.7.7: TTFT y tokens por segundo de Gemini según el tamaño del contexto que inyecta el RAG.

El sistema real inyecta siempre 3 fragmentos (`match_count=3`). Aquí se varía ese número a propósito, con
fragmentos reales de los apuntes, para ver cómo crece el tiempo hasta el primer token. Se llama al modelo
directamente por streaming (sin API, sin herramientas), con la misma pregunta y el mismo prompt de sistema,
una petición cada `--pausa` s. Es la sensibilidad del modelo al contexto, no la latencia de la ruta RAG completa
(esa es 2.7.4).
Uso: python bench/tutor/ttft_contexto.py [--n 30]
"""
import argparse
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as c

c.usar_backend()
import tutor  # noqa: E402
from services import search  # noqa: E402
from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

FRAGMENTOS = [0, 1, 3, 10, 30, 100]  # 3 es el valor real del sistema
PREGUNTA = "¿qué diferencia hay entre un puntero y una referencia en C++?"
SISTEMA = "Eres un tutor socrático de programación. Responde con una pista breve y una pregunta, sin dar la solución."
SEMILLAS = ["punteros y referencias", "memoria dinámica new y delete", "clases y objetos", "vectores y arrays", "herencia y polimorfismo",
            "paso de parámetros por referencia", "bucles y condicionales", "cadenas de texto", "funciones y recursión",
            "plantillas y genericidad", "excepciones", "entrada y salida con streams"]


def reunir_fragmentos(n: int) -> list:
    """n fragmentos distintos de los apuntes, pedidos a Supabase con varias consultas."""
    vistos, lista = set(), []
    for semilla in SEMILLAS:
        v = search._get_embedding_cached(semilla)
        if not v:
            continue
        r = search.supabase.rpc("match_apuntes", {"query_embedding": list(v), "match_threshold": 0.0, "match_count": 50}).execute()
        for m in r.data or []:
            t = (m.get("contenido") or "").strip()
            if t and t not in vistos:
                vistos.add(t)
                lista.append(t)
        if len(lista) >= n:
            break
    return lista[:n]


def contexto(frags: list, k: int) -> str:
    if k == 0:
        return ""
    return "INFORMACIÓN EXTRAÍDA DE LOS APUNTES UGR:\n" + "".join(f"- {t}\n" for t in frags[:k])


async def una(ctx: str) -> dict:
    mensajes = [SystemMessage(content=SISTEMA + ("\n\n" + ctx if ctx else "")), HumanMessage(content=PREGUNTA)]
    t0 = time.perf_counter()
    ttft, tokens_in, tokens_out, chars = None, 0, 0, 0
    async for trozo in tutor.llm_gemini.astream(mensajes):
        texto = tutor._extract_text_content(trozo.content)
        if texto and ttft is None:
            ttft = (time.perf_counter() - t0) * 1000
        chars += len(texto)
        um = getattr(trozo, "usage_metadata", None)
        if um:
            tokens_in, tokens_out = max(tokens_in, um.get("input_tokens", 0)), max(tokens_out, um.get("output_tokens", 0))
    total = (time.perf_counter() - t0) * 1000
    tps = (tokens_out / ((total - ttft) / 1000)) if (ttft is not None and tokens_out and total > ttft) else ""
    return {"ttft_ms": round(ttft, 1) if ttft is not None else "", "total_ms": round(total, 1), "tokens_entrada": tokens_in,
            "tokens_salida": tokens_out, "tps": round(tps, 1) if tps != "" else "", "caracteres": chars}


async def main(a) -> None:
    frags = reunir_fragmentos(max(FRAGMENTOS))
    if len(frags) < max(FRAGMENTOS):
        raise SystemExit(f"solo hay {len(frags)} fragmentos distintos, se necesitan {max(FRAGMENTOS)}")
    ya = c.hechas("tutor_ttft_contexto", "fragmentos", "rep")
    out = c.Csv("tutor_ttft_contexto", ["fragmentos", "rep", "caracteres_contexto", "ttft_ms", "total_ms", "tokens_entrada", "tokens_salida", "tps", "caracteres"],
                {"gemini": tutor.GEMINI_MODEL, "pausa_s": a.pausa, "fragmentos_reales_por_consulta": 3}, reanudar=True)
    try:
        await una(contexto(frags, 3))  # calentamiento: primera conexión al servicio, no se guarda
        # Intercalado: cada ronda recorre todos los tamaños, para que un cambio de carga del servicio no se cargue a uno solo.
        for rep in range(a.n):
            for k in FRAGMENTOS:
                if (str(k), str(rep)) in ya:
                    continue
                ctx = contexto(frags, k)
                try:
                    r = await una(ctx)
                except Exception as e:
                    print("error", k, rep, str(e)[:150], flush=True)
                    if "429" in str(e) or "quota" in str(e).lower():
                        print("cuota agotada: se para, relanzar para continuar"); return
                    continue
                out.fila(fragmentos=k, rep=rep, caracteres_contexto=len(ctx), **r)
                print(k, rep, r, flush=True)
                await asyncio.sleep(a.pausa)
    finally:
        out.cerrar()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--pausa", type=float, default=5)
    asyncio.run(main(ap.parse_args()))
