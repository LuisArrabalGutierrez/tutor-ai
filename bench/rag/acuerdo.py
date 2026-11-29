"""Paso 2.6.3: segundo etiquetador de las preguntas del RAG, comparado con la etiqueta original.

Un anotador automático (Claude) buscó en los PDF la diapositiva que responde a cada pregunta de una muestra
estratificada (semilla 2026, 6 de FP, 6 de MP y 7 de FS) sin ver la diapositiva original. Sus respuestas están en
`etiquetas_claude.csv`; este script las compara con `preguntas.csv` con los criterios estricto y ±1 de `metricas.py`.
Uso: python bench/rag/acuerdo.py
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as c

AQUI = os.path.dirname(os.path.abspath(__file__))


def main() -> None:
    with open(os.path.join(AQUI, "preguntas.csv"), encoding="utf-8") as f:
        gold = {p["id"]: p for p in csv.DictReader(f)}
    with open(os.path.join(AQUI, "etiquetas_claude.csv"), encoding="utf-8") as f:
        claude = list(csv.DictReader(f))
    out = c.Csv("rag_acuerdo", ["id", "asignatura", "tipo", "pdf", "diapositiva_original", "diapositiva_claude", "distancia", "estricto", "mas_menos_1"],
                {"anotador": "claude-sonnet-5-5 (anotador automatico, no humano)", "muestra": "estratificada, semilla 2026"})
    for e in claude:
        g = gold[e["id"]]
        d = abs(int(g["diapositiva"]) - int(e["diapositiva_claude"]))
        out.fila(id=e["id"], asignatura=g["asignatura"], tipo=g["tipo"], pdf=g["tema"], diapositiva_original=g["diapositiva"],
                 diapositiva_claude=e["diapositiva_claude"], distancia=d, estricto=int(d == 0), mas_menos_1=int(d <= 1))
    out.cerrar()
    with open(out.ruta, encoding="utf-8") as f:
        print("".join(l for l in f if not l.startswith("#")))


if __name__ == "__main__":
    main()
