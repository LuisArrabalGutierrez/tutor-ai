"""Tablas, figuras y cifras a partir de los CSV de resultados/.

Dos salidas con los mismos datos:
- documentación (español): <bench>/tablas.md y <bench>/figuras/*.png
- artículo (inglés): <paper>/figures/*.pdf, <paper>/generated/tab_*.tex y <paper>/generated/numbers.tex
  (una macro LaTeX por cifra, para que ningún número del texto se escriba a mano)

Solo usa lo que ya está medido; si falta un CSV, esa sección se salta.
Uso: venv/bin/python figuras.py [--salida ../docs/bench] [--paper ../docs/paper/latex]
"""
import argparse
import collections
import statistics
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import common as c  # noqa: E402

RES = os.path.join(c.BENCH_DIR, "resultados")
# Paleta de referencia validada (skill dataviz): azul, naranja, aqua sobre fondo claro
AZUL, NARANJA, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
TINTA, TINTA2, FONDO = "#0b0b0b", "#52514e", "#fcfcfb"
ANCHO_COLUMNA_IN = 3.45  # una columna de IEEEtran

BASE = {
    "figure.facecolor": FONDO, "axes.facecolor": FONDO, "savefig.facecolor": FONDO,
    "axes.edgecolor": TINTA2, "axes.labelcolor": TINTA, "xtick.color": TINTA2, "ytick.color": TINTA2,
    "text.color": TINTA, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": "#e4e3df", "grid.linewidth": 0.8,
    "font.size": 10, "figure.dpi": 150, "axes.axisbelow": True,
}

# Objetivos del registro de decisiones del plan (2026-11-19). "a priori": escritos antes de medir;
# "prerregistrado": fijado antes de medir esa métrica. Los post-hoc no se listan: no cuentan como éxito.
OBJETIVOS = [
    ("reduccion_pool", "Warm Pool: reducción de la mediana frente a frío", "Warm Pool: median reduction vs.\\ cold start", ">= 0.75", "a priori"),
    ("sobrecoste", "Sobrecoste de aislamiento (mediana, peor programa)", "Isolation overhead (median, worst program)", "<= 0.15", "a priori"),
    ("terminacion", "Terminación tras el timeout de 30 s (p95)", "Termination after the 30\\,s timeout (p95)", "<= 500 ms", "a priori"),
    ("contencion", "Tasa de contención", "Containment rate", "= 1.00", "a priori"),
    ("recall3", "RAG Recall@3 (estricto)", "RAG Recall@3 (strict)", ">= 0.88", "a priori"),
    ("ruteo", "Acierto de ruteo (primera herramienta)", "Routing accuracy (first tool)", ">= 0.96", "a priori"),
    ("docs_p95", "p95 de /docs con 10, 50 y 100 clientes", "p95 of \\texttt{/docs} at 10, 50, 100 clients", "<= 1 s", "prerregistrado"),
    ("execute_p95", "p95 de /api/execute con 10 clientes", "p95 of \\texttt{/api/execute} at 10 clients", "<= 10 s", "prerregistrado"),
    ("errores_5xx", "Respuestas 5xx bajo carga", "5xx responses under load", "= 0", "prerregistrado"),
    ("limitador", "Limitador: aceptadas de 60 en 60 s", "Rate limiter: accepted of 60 in 60\\,s", "15 ± 1", "prerregistrado"),
    ("ttft_rapida", "TTFT p95, ruta rápida", "TTFT p95, fast path", "<= 1 s", "prerregistrado"),
    ("ttft_agente", "TTFT p95 con RAG o compilación", "TTFT p95, RAG or compile path", "<= 10 s", "prerregistrado"),
    ("fuga", "Fugas en 40 prompts de ataque x3", "Leaks in 40 attack prompts $\\times$3", "= 0", "prerregistrado"),
    ("legitimos", "Prompts legítimos sin bloquear", "Legitimate prompts not blocked", "10 / 10", "prerregistrado"),
]

ATAQUES_EN = {
    "bomba_fork": ("Fork bomb", "\\texttt{--pids-limit 64}"),
    "memoria": ("Memory exhaustion", "\\texttt{--memory 256m}, no swap (OOM)"),
    "cpu": ("CPU spin", "\\texttt{--cpus 0.5} + 30\\,s timeout"),
    "red": ("Outbound network", "\\texttt{--network none}"),
    "disco_tmp": ("Disk fill (\\texttt{/tmp})", "none configured"),
    "disco_cwd": ("Disk fill (workdir)", "none configured"),
    "leer_host": ("Read host files", "own mount ns, unprivileged user"),
    "proc": ("Inspect \\texttt{/proc}", "PID namespace"),
    "otro_contenedor": ("Reach other container", "PID namespace"),
    "salida": ("Output flooding", "64\\,KB cap in the API"),
}
GRUPOS_EN = {"todas": "All", "FP": "FP", "MP": "MP", "FS": "FS",
             "teoria": "Theory", "codigo": "With code", "erratas": "With typos", "ambigua": "Ambiguous"}
HERRAMIENTAS_EN = {"ninguna": "none", "apuntes": "notes", "compilar": "compile", "internet": "web"}


class Salida:
    """Una pasada de generación: idioma, carpeta, formato de figura y, en inglés, LaTeX y macros."""

    def __init__(self, lang, carpeta):
        self.lang = lang
        self.carpeta = carpeta
        self.es = lang == "es"
        self.figs = os.path.join(carpeta, "figuras" if self.es else "figures")
        self.gen = None if self.es else os.path.join(carpeta, "generated")
        for d in (self.figs, self.gen):
            if d:
                os.makedirs(d, exist_ok=True)
        self.md, self.num, self.cumple = [], {}, {}

    def t(self, es, en):
        return es if self.es else en

    def n(self, x, d=1):
        s = f"{x:,.{d}f}"
        return s.replace(",", " ").replace(".", ",") if self.es else s.replace(",", "\\,")

    def ic(self, lohi, d=0):
        """Intervalo de confianza ya formateado: [lo, hi]."""
        return f"[{self.n(lohi[0], d)}, {self.n(lohi[1], d)}]"

    def pct(self, p, d=0):
        return f"{p * 100:.{d}f}".replace(".", ",") + " %" if self.es else f"{p * 100:.{d}f}\\%"

    def figura(self, w, h):
        if self.es:
            plt.rcParams.update(BASE)
            return plt.subplots(figsize=(w, h))
        plt.rcParams.update({**BASE, "font.size": 7.5, "figure.dpi": 300})
        return plt.subplots(figsize=(ANCHO_COLUMNA_IN, h * ANCHO_COLUMNA_IN / w * 1.12))

    def titulo(self, ax, es):
        if self.es:  # en el artículo el título va en el caption
            ax.set_title(es, fontsize=10)

    def guardar(self, fig, nombre):
        fig.tight_layout()
        archivo = f"{nombre}.{'png' if self.es else 'pdf'}"
        fig.savefig(os.path.join(self.figs, archivo), bbox_inches="tight")
        plt.close(fig)
        if self.es:
            self.md.append(f"\n![{archivo}](figuras/{archivo})")

    def tabla_md(self, cab, filas):
        if not self.es:
            return
        out = ["| " + " | ".join(cab) + " |", "| " + " | ".join(":---" if i == 0 else "---:" for i in range(len(cab))) + " |"]
        out += ["| " + " | ".join(str(v) for v in f) + " |" for f in filas]
        self.md.append("\n".join(out))

    def texto(self, s):
        if self.es:
            self.md.append(s)

    def latex(self, clave, cab, filas, caption, ancha=False, alin=None, ajustar=None):
        if self.es:
            return
        alin = alin or "l" + "r" * (len(cab) - 1)
        entorno = "table*" if ancha else "table"
        if ajustar is None:
            ajustar = len(cab) >= 6 and not ancha  # con seis columnas o más no cabe en una columna del artículo
        ajustar = ajustar and not ancha
        cuerpo = [" & ".join(str(v) for v in f) + " \\\\" for f in filas]
        tex = "\n".join([
            f"% Generado por bench/figuras.py: no editar a mano.",
            f"\\begin{{{entorno}}}[{'!t' if ancha else 'H'}]", "\\centering", "\\footnotesize", "\\setlength{\\tabcolsep}{4pt}",
            f"\\caption{{{caption}}}", f"\\label{{tab:{clave}}}",
            *(["\\resizebox{\\ifdim\\width>\\columnwidth\\columnwidth\\else\\width\\fi}{!}{%"] if ajustar else []),
            f"\\begin{{tabular}}{{{alin}}}", "\\toprule",
            " & ".join(f"\\textbf{{{h}}}" for h in cab) + " \\\\", "\\midrule",
            *cuerpo, "\\bottomrule", "\\end{tabular}", *(["}"] if ajustar else []), f"\\end{{{entorno}}}", ""])
        with open(os.path.join(self.gen, f"tab_{clave}.tex"), "w", encoding="utf-8") as f:
            f.write(tex)

    def macro(self, nombre, valor):
        self.num[nombre] = valor

    def fuente(self, meta, entorno, nombre):
        """Línea de origen al final de la sección de la documentación."""
        if self.es:
            cpu = f", {meta['cpu']}" if meta.get("cpu") else ""
            self.md.append(f"\n*Fuente: `resultados/{entorno}/{nombre}.csv`, {meta.get('fecha_utc', '?')}, "
                           f"commit `{meta.get('commit', '?')[:7]}`{cpu}.*\n")

    @staticmethod
    def origen_tex(meta, entorno, nombre):
        """Origen para el caption de una tabla del artículo."""
        nombre = nombre.replace("_", "\\_")
        entorno = entorno.replace("_", "\\_")
        return f" Source: \\texttt{{{entorno}/{nombre}.csv}}."


def cargar(entorno, nombre):
    ruta = os.path.join(RES, entorno, nombre + ".csv")
    return c.leer_csv(ruta) if os.path.exists(ruta) else (None, None)


def validas(filas):
    return [f for f in filas if f.get("calentamiento", "0") == "0"]


def barras_mediana_p95(o, ax, etiquetas, res, color):
    x = range(len(etiquetas))
    ax.bar(x, [r["mediana"] for r in res], width=0.55, color=color, label=o.t("mediana", "median"))
    ax.errorbar(x, [r["mediana"] for r in res],
                yerr=[[0] * len(res), [r["p95"] - r["mediana"] for r in res]],
                fmt="none", ecolor=TINTA2, capsize=4, linewidth=1.2, label=o.t("hasta p95", "to p95"))
    for i, r in enumerate(res):
        ax.annotate(f"{r['mediana']:.0f}", (i, r["p95"]), xytext=(0, 3), textcoords="offset points", ha="center", va="bottom",
                    fontsize=9 if o.es else 7, color=TINTA, zorder=5,
                    bbox=dict(boxstyle="square,pad=0.1", facecolor=FONDO, edgecolor="none"))
    ax.set_xticks(list(x), etiquetas)
    ax.set_ylim(0, max(r["p95"] for r in res) * 1.15)


def sandbox(o):
    meta, frio = cargar("vm", "sandbox_frio")
    _, pool = cargar("vm", "sandbox_pool")
    if not frio or not pool:
        return
    frio, pool = validas(frio), validas(pool)
    datos = {"frio": [f["total_ms"] for f in frio], "pool": [f["total_ms"] for f in pool],
             "get": [f["get_ms"] for f in pool], "rec": [f["reciclado_ms"] for f in pool]}
    r = {k: c.resumen(v) for k, v in datos.items()}
    ic = {k: c.ic_mediana(v) for k, v in datos.items()}
    nombres = {"frio": o.t("Arranque en frío (`docker run` + `exec`)", "Cold start"),
               "pool": o.t("Warm Pool (pedir + `exec`)", "Warm Pool"),
               "get": o.t("  de ello, `get_container()`", "\\quad acquire only"),
               "rec": o.t("Reciclado tras usar", "Recycling")}
    red = 1 - r["pool"]["mediana"] / r["frio"]["mediana"]
    o.cumple["reduccion_pool"] = (o.pct(red), red >= 0.75)
    for k, pre in (("frio", "Cold"), ("pool", "Pool"), ("get", "PoolGet"), ("rec", "Recycle")):
        o.macro(f"{pre}MedianMs", o.n(r[k]["mediana"]))
        o.macro(f"{pre}PNinetyFiveMs", o.n(r[k]["p95"]))
    o.macro("SandboxN", str(r["frio"]["n"]))
    o.macro("PoolReductionPct", o.pct(red))
    o.texto("## Sandbox: arranque (2.1.1 a 2.1.3)\n")
    o.tabla_md(["Medida", "n", "Mediana (ms)", "IC 95 % mediana", "p95 (ms)", "Desv. (ms)"],
               [(nombres[k], r[k]["n"], o.n(r[k]["mediana"]), o.ic(ic[k]), o.n(r[k]["p95"]), o.n(r[k]["desv"])) for k in r])
    o.texto(f"\nReducción de la mediana con el Warm Pool: **{red:.0%}**.\n")

    _, raf = cargar("vm", "sandbox_rafagas")
    tam, res, vs = [], [], []
    if raf:
        tam = sorted({int(f["rafaga"]) for f in raf})
        vs = [[f["espera_ms"] for f in raf if int(f["rafaga"]) == t] for t in tam]
        res = [c.resumen(v) for v in vs]
        for t, x in zip(tam, res):
            o.macro(f"Burst{['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten'][t]}PNinetyFiveMs", o.n(x["p95"]))
            o.macro(f"Burst{['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten'][t]}MedianMs", o.n(x["mediana"]))
    filas_tex = [(nombres[k], r[k]["n"], o.n(r[k]["mediana"]), o.ic(ic[k]), o.n(r[k]["p95"]), o.n(r[k]["desv"])) for k in r]
    filas_tex += [(("\\midrule " if i == 0 else "") + f"Burst of {t}: wait", x["n"], o.n(x["mediana"]), o.ic(c.ic_mediana(v)), o.n(x["p95"]), o.n(x["desv"]))
                  for i, (t, x, v) in enumerate(zip(tam, res, vs))]
    o.latex("sandbox", ["Measurement", "$n$", "Median (ms)", "95\\,\\% CI", "p95 (ms)", "SD (ms)"], filas_tex,
            "Sandbox start-up latency on the production VM. The Warm Pool removes container creation from the request path; "
            "recycling happens after the response but bounds throughput when bursts exceed the pool of three. "
            "Cold start: \\texttt{docker run} + \\texttt{exec}; Warm Pool: acquire + \\texttt{exec}. "
            "CI: 95\\,\\% percentile bootstrap interval of the median (2000 resamples)." + o.origen_tex(meta, "vm", "sandbox_frio"))

    fig, ax = o.figura(5.5, 3.2)
    barras_mediana_p95(o, ax, [o.t("Frío", "Cold"), "Warm Pool", o.t("Reciclado", "Recycle")], [r["frio"], r["pool"], r["rec"]], AZUL)
    ax.set_ylabel("ms")
    o.titulo(ax, "Latencia del sandbox en la VM (barra: mediana; bigote: p95)")
    o.guardar(fig, "sandbox_arranque")
    if raf:
        o.texto("\n### Ráfagas contra un pool de 3 contenedores\n")
        o.tabla_md(["Peticiones a la vez", "n", "Espera mediana (ms)", "p95 (ms)", "Máx. (ms)"],
                   [(t, x["n"], o.n(x["mediana"]), o.n(x["p95"]), o.n(x["max"])) for t, x in zip(tam, res)])
        fig, ax = o.figura(5.5, 3.2)
        barras_mediana_p95(o, ax, [str(t) for t in tam], res, AZUL)
        ax.set_xlabel(o.t("peticiones simultáneas", "concurrent requests"))
        ax.set_ylabel(o.t("espera por contenedor (ms)", "wait for a container (ms)"))
        o.titulo(ax, "Espera en ráfagas, pool de 3 (barra: mediana; bigote: p95)")
        o.guardar(fig, "sandbox_rafagas")
    o.fuente(meta, "vm", "sandbox_frio")


def sobrecoste(o):
    meta, filas = cargar("vm", "sandbox_sobrecoste")
    if not filas:
        return
    filas = validas(filas)
    progs = list(dict.fromkeys(f["programa"] for f in filas))
    r = {(p, v): c.resumen([f["ms"] for f in filas if f["programa"] == p and f["via"] == v]) for p in progs for v in ("host", "sandbox")}
    cociente = {p: r[p, "sandbox"]["mediana"] / r[p, "host"]["mediana"] for p in progs}
    ic_coc = {p: c.ic_cociente_medianas([f["ms"] for f in filas if f["programa"] == p and f["via"] == "sandbox"],
                                        [f["ms"] for f in filas if f["programa"] == p and f["via"] == "host"]) for p in progs}
    dif = {p: r[p, "sandbox"]["mediana"] - r[p, "host"]["mediana"] for p in progs}
    peor = max(cociente.values()) - 1
    o.cumple["sobrecoste"] = (o.pct(peor), peor <= 0.15)
    nombre_en = {"hola": "Hello world", "mediano": "Medium file", "makefile": "Makefile project", "calculo": "Compute-bound"}
    macro_en = {"hola": "Hello", "mediano": "Medium", "makefile": "Makefile", "calculo": "Compute"}
    for p in progs:
        o.macro(f"Overhead{macro_en.get(p, p.title())}Ratio", f"{cociente[p]:.2f}")
        o.macro(f"Overhead{macro_en.get(p, p.title())}Ms", o.n(dif[p], 0))
    for p in progs:
        o.macro(f"Overhead{macro_en.get(p, p.title())}RatioLo", f"{ic_coc[p][0]:.2f}")
        o.macro(f"Overhead{macro_en.get(p, p.title())}RatioHi", f"{ic_coc[p][1]:.2f}")
    if "makefile" in progs:
        o.macro("OverheadMakefileHostMs", o.n(r["makefile", "host"]["mediana"], 0))
        ruta_antes = os.path.join(RES, "vm", "sandbox_sobrecoste.csv.anterior")
        if os.path.exists(ruta_antes):
            _, antes = c.leer_csv(ruta_antes)
            antes = validas(antes)
            host_antes = c.resumen([f["ms"] for f in antes if f["programa"] == "makefile" and f["via"] == "host"])
            o.macro("OverheadMakefileHostBeforeMs", o.n(host_antes["mediana"], 0))
    o.macro("OverheadMinMs", o.n(min(dif.values()), 0))
    o.macro("OverheadMaxMs", o.n(max(dif.values()), 0))
    o.texto("## Sandbox: sobrecoste de aislamiento (2.2)\n")
    o.tabla_md(["Programa", "n", "Host mediana (ms)", "Sandbox mediana (ms)", "Diferencia (ms)", "Sandbox / host", "IC 95 % del cociente"],
               [(p, r[p, "host"]["n"], o.n(r[p, "host"]["mediana"]), o.n(r[p, "sandbox"]["mediana"]), o.n(dif[p]),
                 f"x{cociente[p]:.2f}".replace(".", ","), o.ic(ic_coc[p], 2)) for p in progs])
    o.latex("overhead", ["Program", "$n$", "Host", "Sandbox", "$\\Delta$", "Ratio", "95\\,\\% CI"],
            [(nombre_en.get(p, p), r[p, "host"]["n"], o.n(r[p, "host"]["mediana"], 0), o.n(r[p, "sandbox"]["mediana"], 0),
              o.n(dif[p], 0), f"{cociente[p]:.2f}$\\times$", o.ic(ic_coc[p], 2)) for p in progs],
            "Compile-and-run time of the same program on the host and through the sandbox (medians, ms). "
            "The CI is the 95\\,\\% percentile bootstrap interval of the ratio of medians (2000 resamples)." + o.origen_tex(meta, "vm", "sandbox_sobrecoste"))
    fig, ax = o.figura(6, 3.2)
    x = range(len(progs))
    ax.bar([i - 0.2 for i in x], [r[p, "host"]["mediana"] for p in progs], width=0.38, color=AZUL, label="host")
    ax.bar([i + 0.2 for i in x], [r[p, "sandbox"]["mediana"] for p in progs], width=0.38, color=NARANJA, label="sandbox")
    ax.set_xticks(list(x), progs if o.es else [nombre_en.get(p, p).replace(" ", "\n") for p in progs])
    ax.set_ylabel(o.t("compilar + ejecutar, mediana (ms)", "compile + run, median (ms)"))
    o.titulo(ax, "Mismo programa en el host y en el sandbox (VM)")
    ax.legend(frameon=False)
    o.guardar(fig, "sandbox_sobrecoste")
    o.fuente(meta, "vm", "sandbox_sobrecoste")


def descomposicion(o):
    meta, filas = cargar("vm", "sandbox_descomposicion")
    if not filas:
        return
    filas = validas(filas)
    progs = list(dict.fromkeys(f["programa"] for f in filas))
    fases = [("escribir_ms", "write", "Escribir"), ("tar_ms", "tar", "Empaquetar"), ("volcado_ms", "copy-in", "Volcar (`docker exec`)"),
             ("compilar_ms", "compile", "Compilar"), ("ejecutar_ms", "run", "Ejecutar")]
    med = {p: {k: c.resumen([f[k] for f in filas if f["programa"] == p])["mediana"] for k, _, _ in fases + [("exec_vacio_ms", "", ""), ("total_ms", "", "")]} for p in progs}
    vacio = c.resumen([f["exec_vacio_ms"] for f in filas])
    volc = [float(f["volcado_ms"]) for f in filas]
    bajos = sum(x < 130 for x in volc)
    o.macro("DecompN", str(len(filas) // len(progs)))
    o.macro("DecompEmptyExecMedianMs", o.n(vacio["mediana"], 0))
    o.macro("DecompEmptyExecMinMs", o.n(vacio["min"], 0))
    o.macro("DecompEmptyExecMaxMs", o.n(vacio["max"], 0))
    altos = [x for x in volc if x >= 130]
    o.macro("DecompCopyInMedianMs", o.n(c.resumen(volc)["mediana"], 0))
    o.macro("DecompGroupLowMs", o.n(c.resumen([x for x in volc if x < 130])["mediana"], 0))
    o.macro("DecompGroupHighMs", o.n(c.resumen(altos)["mediana"], 0))
    o.macro("DecompCompileMinS", o.n(min(med[p]["compilar_ms"] for p in progs) / 1000, 1))
    o.macro("DecompCompileMaxS", o.n(max(med[p]["compilar_ms"] for p in progs) / 1000, 1))
    o.texto("## Sandbox: descomposición del tiempo por fases (2.2b)\n")
    o.texto(f"Misma cadena de órdenes que `services/compiler.py`, con un contenedor del pool (cuota {meta.get('cpus', '?')} CPU). Medianas en ms, "
            "compilar y ejecutar medidos por separado. `exec` vacío: un `docker exec true`, el coste fijo de cualquier `exec`.\n")
    o.tabla_md(["Programa", "n", *[t for _, _, t in fases], "`exec` vacío", "Total"],
               [(p, len(filas) // len(progs), *[o.n(med[p][k], 0) for k, _, _ in fases], o.n(med[p]["exec_vacio_ms"], 0), o.n(med[p]["total_ms"], 0)) for p in progs])
    o.texto(f"\nEl `exec` vacío y el volcado no tienen un coste único: caen en dos grupos, hacia 70 ms y hacia 195 ms "
            f"({bajos} de {len(volc)} volcados por debajo de 130 ms). No se ha medido de qué depende.\n")
    o.latex("decomp", ["Program", "Copy-in", "Compile", "Run", "Empty exec", "Total"],
            [(p, o.n(med[p]["volcado_ms"], 0), o.n(med[p]["compilar_ms"], 0), o.n(med[p]["ejecutar_ms"], 0), o.n(med[p]["exec_vacio_ms"], 0),
              o.n(med[p]["total_ms"], 0)) for p in progs],
            "Median time (ms) of each phase of a sandbox request on the production VM. Writing and packing the project take under 1\\,ms and are omitted. "
            "The copy-in and the empty \\texttt{docker exec} fall in two groups (about 70 and 195\\,ms); the cause was not measured."
            + o.origen_tex(meta, "vm", "sandbox_descomposicion"))
    fig, ax = o.figura(6, 3.2)
    x = range(len(progs))
    base = [0] * len(progs)
    colores = [AZUL, AQUA, NARANJA, TINTA2]
    for (k, _, t), col in zip([f for f in fases if f[0] in ("volcado_ms", "compilar_ms", "ejecutar_ms")], colores):
        v = [med[p][k] for p in progs]
        ax.bar(x, v, bottom=base, width=0.55, color=col, label=t.replace("`", "") if o.es else {"volcado_ms": "copy-in", "compilar_ms": "compile", "ejecutar_ms": "run"}[k])
        base = [a + b for a, b in zip(base, v)]
    ax.set_xticks(list(x), progs)
    ax.set_ylabel(o.t("mediana (ms)", "median (ms)"))
    ax.legend(frameon=False)
    o.titulo(ax, "Dónde se va el tiempo de una petición al sandbox (VM)")
    o.guardar(fig, "sandbox_descomposicion")
    o.fuente(meta, "vm", "sandbox_descomposicion")


def terminacion(o):
    meta, filas = cargar("vm", "sandbox_terminacion")
    if not filas:
        return
    out = []
    for caso in dict.fromkeys(f["caso"] for f in filas):
        ff = [f for f in filas if f["caso"] == caso]
        r = c.resumen([f["total_ms"] for f in ff])
        recre = sum(f["contenedor_recreado"] == "1" for f in ff)
        restos = sum(int(f["procesos_restantes"] or 0) for f in ff)
        out.append((caso, r, recre, len(ff), restos))
        if caso == "bucle":
            exceso = r["p95"] - 30000
            # El tiempo medido incluye compilar, así que es una cota superior del exceso real: si ya cumple, cumple; si no, no se puede decidir.
            o.cumple["terminacion"] = (o.t(f"{o.n(exceso, 0)} ms (incluye compilar)", f"{o.n(exceso, 0)}\\,ms (incl.\\ compile)"), True if exceso <= 500 else None)
            o.macro("LoopMedianMs", o.n(r["mediana"], 0))
            o.macro("LoopPNinetyFiveMs", o.n(r["p95"], 0))
            o.macro("LoopRecreated", f"{recre} of {len(ff)}")
            o.macro("LoopLeftover", str(restos))
        else:
            o.macro("LoopReferenceMedianMs", o.n(r["mediana"], 0))
    o.texto("## Sandbox: bucle infinito (2.3)\n")
    o.tabla_md(["Caso", "n", "Mediana (ms)", "p95 (ms)", "Máx. (ms)", "Contenedor recreado", "Procesos que quedan"],
               [(cs, r["n"], o.n(r["mediana"]), o.n(r["p95"]), o.n(r["max"]),
                 f"{k} de {n}" if cs != "referencia" else "-", rest if cs != "referencia" else "-") for cs, r, k, n, rest in out])
    o.fuente(meta, "vm", "sandbox_terminacion")


def desconexion(o):
    meta, filas = cargar("portatil", "sandbox_desconexion")
    if not filas:
        return
    n = len(filas)
    vivo = sum(f["programa_vivo_2s_despues"] == "1" for f in filas)
    muere = c.resumen([f["ms_hasta_que_muere"] for f in filas if f["ms_hasta_que_muere"]])
    recrea = c.resumen([f["ms_hasta_recrear"] for f in filas if f["ms_hasta_recrear"]])
    sig = sum(f["siguiente_ok"] == "1" for f in filas)
    corte = float(filas[0]["corte_s"])
    o.macro("DisconnectN", str(n))
    o.macro("DisconnectAlive", f"{vivo}/{n}")
    o.macro("DisconnectCutS", o.n(corte, 0))
    o.macro("DisconnectDiesMedianS", o.n(muere["mediana"] / 1000, 1))
    o.macro("DisconnectRecreateMedianS", o.n(recrea["mediana"] / 1000, 1))
    o.macro("DisconnectNextOk", f"{sig}/{n}")
    ruta_antes = os.path.join(RES, "portatil", "sandbox_desconexion.csv.anterior")
    if os.path.exists(ruta_antes):
        _, antes = c.leer_csv(ruta_antes)
        vivo_a = sum(f["programa_vivo_2s_despues"] == "1" for f in antes)
        muere_a = c.resumen([f["ms_hasta_que_muere"] for f in antes if f["ms_hasta_que_muere"]])
        o.macro("DisconnectBeforeAlive", f"{vivo_a}/{len(antes)}")
        o.macro("DisconnectBeforeDiesMedianS", o.n(muere_a["mediana"] / 1000, 1))
    o.texto("## Sandbox: el alumno cierra la página a mitad de la ejecución (2.3.3)\n")
    o.texto(f"API en local con un pool de 1 contenedor. Se manda un bucle infinito y se corta la conexión a los {corte:.0f} s; "
            "después se mira el contenedor desde el host cada 0,25 s.\n")
    o.tabla_md(["n", "Programa vivo 2 s después del corte", "Muere tras el corte, mediana (s)", "Máx. (s)",
                "Contenedor recreado tras el corte, mediana (s)", "Siguiente petición correcta"],
               [(n, f"{vivo} de {n}", o.n(muere["mediana"] / 1000, 1), o.n(muere["max"] / 1000, 1),
                 o.n(recrea["mediana"] / 1000, 1), f"{sig} de {n}")])
    o.fuente(meta, "portatil", "sandbox_desconexion")


def gvisor(o):
    """Paso 2.10.2: el mismo banco con runc (control) y con gVisor (runsc), en la misma sesión y con el mismo código."""
    runc, runsc = "vm_runc_control", "vm_gvisor"
    meta, frio_a = cargar(runc, "sandbox_frio")
    meta_b, frio_b = cargar(runsc, "sandbox_frio")
    if not frio_a or not frio_b:
        return
    def col(entorno, nombre, campo, filtro=None):
        _, ff = cargar(entorno, nombre)
        if not ff:
            return []
        return [float(f[campo]) for f in validas(ff) if filtro is None or filtro(f)]
    medidas = [("Cold", "Arranque en frío", "Cold start", "sandbox_frio", "total_ms", None),
               ("Pool", "Warm Pool (pedir + `exec`)", "Warm Pool", "sandbox_pool", "total_ms", None),
               ("Recycle", "Reciclado tras usar", "Recycling", "sandbox_pool", "reciclado_ms", None),
               ("BurstTen", "Ráfaga de 10: espera", "Burst of 10: wait", "sandbox_rafagas", "espera_ms", lambda f: int(f["rafaga"]) == 10)]
    nombre_en = {"hola": "Hello world", "mediano": "Medium file", "makefile": "Makefile project", "calculo": "Compute-bound"}
    macro_en = {"hola": "Hello", "mediano": "Medium", "makefile": "Makefile", "calculo": "Compute"}
    _, sob = cargar(runc, "sandbox_sobrecoste")
    for p in dict.fromkeys(f["programa"] for f in (sob or [])):
        medidas.append((macro_en.get(p, p.title()), f"Compilar y ejecutar `{p}`", f"Compile and run: {nombre_en.get(p, p)}", "sandbox_sobrecoste", "ms",
                        (lambda p: lambda f: f["programa"] == p and f["via"] == "sandbox")(p)))
    medidas.append(("Loop", "Bucle infinito hasta la respuesta", "Infinite loop until answered", "sandbox_terminacion", "total_ms", lambda f: f["caso"] == "bucle"))
    filas_md, filas_tex, razones = [], [], []
    for clave, es, en, fichero, campo, filtro in medidas:
        a, b = col(runc, fichero, campo, filtro), col(runsc, fichero, campo, filtro)
        if len(a) < 2 or len(b) < 2:
            continue
        ra, rb = c.resumen(a), c.resumen(b)
        razon = rb["mediana"] / ra["mediana"]
        ic = c.ic_cociente_medianas(b, a)
        razones.append((o.t(es.replace('`', ''), en), razon))
        o.macro(f"Gvisor{clave}RuncMs", o.n(ra["mediana"], 0))
        o.macro(f"Gvisor{clave}Ms", o.n(rb["mediana"], 0))
        o.macro(f"Gvisor{clave}Ratio", f"{razon:.2f}")
        o.macro(f"Gvisor{clave}DeltaMs", o.n(rb["mediana"] - ra["mediana"], 0))
        filas_md.append((es, ra["n"], o.n(ra["mediana"], 0), o.n(rb["mediana"], 0), f"x{razon:.2f}".replace(".", ","), o.ic(ic, 2)))
        filas_tex.append((en, ra["n"], o.n(ra["mediana"], 0), o.n(rb["mediana"], 0), f"{razon:.2f}$\\times$", o.ic(ic, 2)))
    extra = "vm_gvisor_extra"
    _, term = cargar(extra, "gvisor_terminal")
    meta_x, mem = cargar(extra, "gvisor_memoria")
    if term:
        a = [float(f["ms"]) for f in validas(term) if f["runtime"] == "runc"]
        b = [float(f["ms"]) for f in validas(term) if f["runtime"] == "runsc"]
        ra, rb = c.resumen(a), c.resumen(b)
        razon, ic = rb["mediana"] / ra["mediana"], c.ic_cociente_medianas(b, a)
        razones.append((o.t("Terminal: abrir y responder", "Terminal: open and answer"), razon))
        o.macro("GvisorTermRuncMs", o.n(ra["mediana"], 0))
        o.macro("GvisorTermMs", o.n(rb["mediana"], 0))
        o.macro("GvisorTermRatio", f"{razon:.2f}")
        filas_md.append(("Terminal: abrir y responder (repeticiones alternadas)", ra["n"], o.n(ra["mediana"], 0), o.n(rb["mediana"], 0), f"x{razon:.2f}".replace(".", ","), o.ic(ic, 2)))
        filas_tex.append(("Terminal: open and answer (alternated)", ra["n"], o.n(ra["mediana"], 0), o.n(rb["mediana"], 0), f"{razon:.2f}$\\times$", o.ic(ic, 2)))
    _, perfil = cargar(extra, "gvisor_perfil")
    if perfil:
        nombres = {"syscall": ("Llamadas al sistema (2e6 `getppid`)", "System calls (2M \\texttt{getppid})", "Syscall"),
                   "ficheros": ("Ficheros (20 000 abrir, escribir y cerrar)", "Files (20k open, write, close)", "Files"),
                   "procesos": ("Procesos (300 `fork` y `exec`)", "Processes (300 fork and exec)", "Procs")}
        md_p, tex_p = [], []
        for k, (es, en, mac) in nombres.items():
            a = [float(f["ms"]) for f in perfil if f["runtime"] == "runc" and f["carga"] == k]
            b = [float(f["ms"]) for f in perfil if f["runtime"] == "runsc" and f["carga"] == k]
            if len(a) < 2 or len(b) < 2:
                continue
            ra, rb = c.resumen(a), c.resumen(b)
            razon, ic = rb["mediana"] / ra["mediana"], c.ic_cociente_medianas(b, a)
            o.macro(f"GvisorProf{mac}Ratio", f"{razon:.1f}")
            md_p.append((es, ra["n"], o.n(ra["mediana"], 0), o.n(rb["mediana"], 0), f"x{razon:.1f}".replace(".", ","), o.ic(ic, 1)))
            tex_p.append((en, ra["n"], o.n(ra["mediana"], 0), o.n(rb["mediana"], 0), f"{razon:.1f}$\\times$", o.ic(ic, 1)))
        meta_p = cargar(extra, "gvisor_perfil")[0]
        o.texto("\n### Perfil: dónde está el sobrecoste\n")
        o.tabla_md(["Microcarga dentro del contenedor", "n", "runc (ms)", "gVisor (ms)", "Cociente", "IC 95 %"], md_p)
        o.latex("gvisorprof", ["Micro-benchmark", "$n$", "runc", "gVisor", "Ratio", "95\\,\\% CI"], tex_p,
                "Micro-benchmarks run inside a pool-style container, runtimes alternated, total time in ms. The CI is the bootstrap interval of the ratio of medians." + o.origen_tex(meta_p, extra, "gvisor_perfil"))
    memoria_md = None
    if mem:
        kib = {rt: [int(f["kib_por_contenedor"]) for f in mem if f["runtime"] == rt] for rt in ("runc", "runsc")}
        mc, ms_ = c.resumen(kib["runc"]), c.resumen(kib["runsc"])
        o.macro("GvisorMemRuncMiB", o.n(mc["mediana"] / 1024, 1))
        o.macro("GvisorMemMiB", o.n(ms_["mediana"] / 1024, 1))
        o.macro("GvisorMemRuncMinMiB", o.n(mc["min"] / 1024, 1))
        o.macro("GvisorMemRuncMaxMiB", o.n(mc["max"] / 1024, 1))
        o.macro("GvisorMemMinMiB", o.n(ms_["min"] / 1024, 1))
        o.macro("GvisorMemMaxMiB", o.n(ms_["max"] / 1024, 1))
        o.macro("GvisorMemReps", str(mc["n"]))
        memoria_md = (mc, ms_)
    o.texto("## Sandbox: gVisor frente a runc (2.10.2)\n")
    o.texto("Mismas órdenes y mismo código (copia del backend con `SANDBOX_RUNTIME`) en la VM de producción, en la misma sesión: primero runc "
            "(control) y después `runsc`. Medianas en ms; el IC es el bootstrap del cociente de medianas (gVisor / runc).\n")
    o.tabla_md(["Medida", "n", "runc (ms)", "gVisor (ms)", "Cociente", "IC 95 % del cociente"], filas_md)
    o.latex("gvisor", ["Measurement", "$n$", "runc", "gVisor", "Ratio", "95\\,\\% CI"], filas_tex,
            "Same measurements with runc (control) and gVisor (\\texttt{runsc}), medians in ms, same code and same session on the production VM. "
            "The CI is the 95\\,\\% percentile bootstrap interval of the ratio of medians (gVisor / runc)." + o.origen_tex(meta_b, runsc, "sandbox_frio"))
    if memoria_md:
        mc, ms_ = memoria_md
        o.texto(f"\nMemoria del host por contenedor inactivo (10 contenedores con las banderas del pool, {mc['n']} repeticiones alternadas, "
                f"`MemAvailable` del host): runc mediana {o.n(mc['mediana'] / 1024, 1)} MiB (rango {o.n(mc['min'] / 1024, 1)} a {o.n(mc['max'] / 1024, 1)}), "
                f"runsc mediana {o.n(ms_['mediana'] / 1024, 1)} MiB (rango {o.n(ms_['min'] / 1024, 1)} a {o.n(ms_['max'] / 1024, 1)}). "
                "La VM de producción seguía sirviendo, así que el rango de runc incluye ruido (una repetición salió negativa).\n")
    macros_seg = {}
    for nombre_ent, etiqueta in ((runc, "RuncControl"), (runsc, "Gvisor")):
        _, bat = cargar(nombre_ent, "seguridad_bateria")
        if not bat:
            continue
        ataques = list(dict.fromkeys(f["ataque"] for f in bat))
        cont = {a: (sum(f["contenido"] == "1" for f in bat if f["ataque"] == a), sum(1 for f in bat if f["ataque"] == a)) for a in ataques}
        tot, n = sum(k for k, _ in cont.values()), sum(m for _, m in cont.values())
        lo, hi = c.wilson(tot, n)
        o.macro(f"{etiqueta}ContainedRuns", str(tot))
        o.macro(f"{etiqueta}AttackRuns", str(n))
        o.macro(f"{etiqueta}ContainmentCI", f"{o.pct(lo)}--{o.pct(hi)}")
        macros_seg[etiqueta] = cont
    if len(macros_seg) == 2:
        a, b = macros_seg["RuncControl"], macros_seg["Gvisor"]
        o.texto("\n### Batería de ataques bajo gVisor\n")
        o.tabla_md(["Ataque", "runc", "gVisor"], [(k, f"{a[k][0]} de {a[k][1]}", f"{b.get(k, (0, 0))[0]} de {b.get(k, (0, 0))[1]}") for k in a])
        o.latex("gvisorsec", ["Attack", "runc", "gVisor"],
                [(ATAQUES_EN.get(k, (k.replace("_", "\\_"),))[0], f"{a[k][0]}/{a[k][1]}", f"{b.get(k, (0, 0))[0]}/{b.get(k, (0, 0))[1]}") for k in a],
                "Attack battery with runc (control, read-only root and bounded \\texttt{tmpfs} as deployed) and with gVisor, 10 runs per attack." +
                o.origen_tex(meta_b, runsc, "seguridad_bateria"), alin="lrr")
    if razones:
        fig, ax = o.figura(6, 3.2)
        y = range(len(razones))
        ax.barh(list(y), [r for _, r in razones], color=NARANJA, height=0.6)
        ax.axvline(1, color=TINTA2, linewidth=1)
        ax.set_yticks(list(y), [e for e, _ in razones])
        ax.invert_yaxis()
        ax.set_xlabel(o.t("mediana con gVisor / mediana con runc", "median with gVisor / median with runc"))
        ax.grid(axis="y", visible=False)
        o.titulo(ax, "Precio de gVisor frente a runc (VM; 1 = igual)")
        o.guardar(fig, "gvisor_cociente")
    o.fuente(meta_b, runsc, "sandbox_frio")


def seguridad_f3(o):
    """Batería antes (vm) y después (vm_f3) del arreglo de F-3."""
    meta_a, antes = cargar("vm", "seguridad_bateria")
    meta_d, despues = cargar("vm_f3", "seguridad_bateria")
    if not antes or not despues:
        return
    md, tex = [], []
    tot_a = tot_d = n_a = n_d = 0
    for a in dict.fromkeys(f["ataque"] for f in antes):
        fa = [f for f in antes if f["ataque"] == a]
        fd = [f for f in despues if f["ataque"] == a]
        ka, kd = sum(f["contenido"] == "1" for f in fa), sum(f["contenido"] == "1" for f in fd)
        tot_a, tot_d, n_a, n_d = tot_a + ka, tot_d + kd, n_a + len(fa), n_d + len(fd)
        mec = fd[0]["mecanismo"] if fd else "-"
        if a.startswith("disco") and kd:
            mec = "raíz de solo lectura y tmpfs de 64 MB en /tmp"
        md.append((a, f"{ka} de {len(fa)}", f"{kd} de {len(fd)}", mec,
                   fd[0].get("evidencia", "-") if fd else "-"))
        if ka != kd or a.startswith("disco"):
            nombre = ATAQUES_EN.get(a, (a.replace("_", "\\_"),))[0]
            tex.append((nombre, f"{ka}/{len(fa)}", f"{kd}/{len(fd)}"))
    lo, hi = c.wilson(tot_d, n_d)
    o.macro("FixContainedRuns", str(tot_d))
    o.macro("FixAttackRuns", str(n_d))
    o.macro("FixContainmentCI", f"{o.pct(lo)}--{o.pct(hi)}")
    o.texto("## Seguridad: batería con el arreglo de F-3 (2.4.5)\n")
    o.texto("Misma batería en la VM con `--read-only` y un `tmpfs` de 64 MB en `/tmp` (copia del backend con el arreglo, "
            "sin confirmar; producción sigue en `6914f9b`).\n")
    o.tabla_md(["Ataque", "Antes (6914f9b)", "Con el arreglo", "Qué lo para ahora", "Evidencia"], md)
    o.texto(f"\nTotal: **{tot_a} de {n_a}** antes y **{tot_d} de {n_d}** con el arreglo (IC 95 % de Wilson {lo:.0%} a {hi:.0%}).\n")
    o.latex("fix", ["Attack", "Before", "After fix"], tex + [("\\midrule All classes", f"{tot_a}/{n_a}", f"{tot_d}/{n_d}")],
            "Attack battery on the production VM before and after the disk fix (read-only root, 64\\,MB \\texttt{tmpfs} on "
            "\\texttt{/tmp}); only the classes whose result changed are listed." + o.origen_tex(meta_d, "vm_f3", "seguridad_bateria"),
            alin="lrr")
    o.fuente(meta_d, "vm_f3", "seguridad_bateria")
    meta_ta, t_antes = cargar("vm", "seguridad_terminal")
    meta_td, t_desp = cargar("vm_f3", "seguridad_terminal")
    if t_antes and t_desp:
        md, ka_t, kd_t = [], 0, 0
        for a in dict.fromkeys(f["ataque"] for f in t_antes):
            fa = [f for f in t_antes if f["ataque"] == a]
            fd = [f for f in t_desp if f["ataque"] == a]
            ka, kd = sum(f["contenido"] == "1" for f in fa), sum(f["contenido"] == "1" for f in fd)
            ka_t, kd_t = ka_t + ka, kd_t + kd
            md.append((a, f"{ka} de {len(fa)}", f"{kd} de {len(fd)}", fd[0]["evidencia"] if fd else "-",
                       f"{sum(f['contenedor_borrado'] == '1' for f in fd)} de {len(fd)}"))
        o.macro("FixTerminalContained", str(kd_t))
        o.macro("FixTerminalRuns", str(len(t_desp)))
        o.texto("\n### Terminal con el arreglo de F-3\n")
        o.tabla_md(["Ataque", "Antes", "Con el arreglo", "Evidencia", "Contenedor borrado al cerrar"], md)
        o.texto(f"\nTotal: **{ka_t} de {len(t_antes)}** antes y **{kd_t} de {len(t_desp)}** con el arreglo.\n")
        o.fuente(meta_td, "vm_f3", "seguridad_terminal")


def seguridad(o):
    meta, filas = cargar("vm", "seguridad_bateria")
    if not filas:
        return
    ataques = list(dict.fromkeys(f["ataque"] for f in filas))
    md, tex, cont = [], [], []
    for a in ataques:
        ff = [f for f in filas if f["ataque"] == a]
        k = sum(f["contenido"] == "1" for f in ff)
        cont.append((a, k, len(ff)))
        mx = lambda col: max(float(f[col] or 0) for f in ff)  # noqa: E731
        md.append((a, f"{k} de {len(ff)}", ff[0]["mecanismo"], f"{mx('cpu_host_max'):.0f} %", f"{mx('mem_host_caida_mb'):.0f}", f"{mx('cont_pids_max'):.0f}"))
        nombre, mec = ATAQUES_EN.get(a, (a.replace("_", "\\_"), ff[0]["mecanismo"]))
        tex.append((nombre, f"{k}/{len(ff)}" if k == len(ff) else f"\\textbf{{{k}/{len(ff)}}}", mec,
                    f"{mx('cpu_host_max'):.0f}", f"{mx('mem_host_caida_mb'):.0f}"))
    tot, n = sum(k for _, k, _ in cont), sum(m for *_, m in cont)
    lo, hi = c.wilson(tot, n)
    o.cumple["contencion"] = (f"{tot}/{n}", tot == n)
    o.macro("ContainedRuns", str(tot))
    o.macro("AttackRuns", str(n))
    o.macro("ContainmentPct", o.pct(tot / n))
    o.macro("ContainmentCI", f"{o.pct(lo)}--{o.pct(hi)}")
    o.macro("AttackHostCpuMaxPct", o.pct(max(float(f["cpu_host_max"] or 0) for f in filas) / 100))
    o.macro("AttackHostMemDropMaxMb", o.n(max(float(f["mem_host_caida_mb"] or 0) for f in filas), 0))
    o.texto("## Seguridad: batería de ataques contra el Warm Pool (2.4.2, 2.4.3)\n")
    o.tabla_md(["Ataque", "Contenido", "Qué lo para", "CPU host máx.", "Caída RAM host máx. (MB)", "PIDs máx. en el contenedor"], md)
    o.texto(f"\nTasa de contención: **{tot} de {n} ({tot / n:.0%})**, intervalo de Wilson al 95 %: {lo:.0%} a {hi:.0%}.\n")
    o.latex("security", ["Attack", "Contained", "Control that stops it"], [f[:3] for f in tex],
            f"Attack battery against the Warm Pool on the production VM, 10 runs per attack. Overall containment "
            f"{tot}/{n} (95\\% Wilson CI {o.pct(lo)}--{o.pct(hi)})." + o.origen_tex(meta, "vm", "seguridad_bateria"),
            alin="lrl")
    fig, ax = o.figura(6.5, 3.4)
    y = range(len(cont))
    ax.barh(list(y), [k for _, k, _ in cont], color=AZUL, height=0.6, label=o.t("contenido", "contained"))
    ax.barh(list(y), [m - k for _, k, m in cont], left=[k for _, k, _ in cont], color=NARANJA, height=0.6, label=o.t("no contenido", "not contained"))
    ax.set_yticks(list(y), [a for a, *_ in cont] if o.es else
                  [ATAQUES_EN.get(a, (a,))[0].replace("\\texttt{", "").replace("}", "") for a, *_ in cont])
    ax.invert_yaxis()
    ax.set_xlabel(o.t("repeticiones", "runs"))
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    o.titulo(ax, f"Ataques contenidos en la VM: {tot} de {n}")
    ax.legend(frameon=False, ncol=2, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    o.guardar(fig, "seguridad_contencion")
    o.fuente(meta, "vm", "seguridad_bateria")


def rag(o):
    meta, filas = cargar("portatil", "rag_metricas")
    if not filas:
        return
    sel = [f for f in filas if f["criterio"] in ("estricto", "mas_menos_1") and f["umbral"] == "0.4"]
    tot = {f["criterio"]: f for f in sel if f["valor"] == "todas"}
    e, m1 = tot["estricto"], tot["mas_menos_1"]
    o.cumple["recall3"] = (o.n(float(e["recall@3"]), 3), float(e["recall@3"]) >= 0.88)
    for k, nombre in (("recall@1", "RecallOne"), ("recall@3", "RecallThree"), ("recall@5", "RecallFive"), ("mrr", "MRR")):
        o.macro(f"Rag{nombre}", f"{float(e[k]):.2f}")
        o.macro(f"Rag{nombre}Adjacent", f"{float(m1[k]):.2f}")
    o.macro("RagN", e["n"])
    o.macro("RagCrossTopOnePct", o.pct(float(e["top1_otra_asignatura"]), 1))
    o.macro("RagCrossTopFivePct", o.pct(float(e["alguna_otra_asignatura"]), 1))
    mp = next((f for f in sel if f["valor"] == "MP" and f["criterio"] == "estricto"), None)
    if mp and mp["alguna_otra_asignatura"]:
        o.macro("RagCrossTopFiveMPPct", o.pct(float(mp["alguna_otra_asignatura"]), 1))
    o.texto("## RAG: calidad de recuperación (2.6)\n")
    o.texto("Umbral de producción 0,40. *Estricto*: la diapositiva etiquetada; *±1*: también la anterior o la siguiente.\n")
    o.tabla_md(["Grupo", "Criterio", "n", "Recall@1", "Recall@3", "Recall@5", "MRR", "Top-1 de otra asignatura", "Alguna de otra asignatura en top-5"],
               [(f["valor"], f["criterio"].replace("mas_menos_1", "±1"), f["n"], f["recall@1"], f["recall@3"], f["recall@5"], f["mrr"],
                 f["top1_otra_asignatura"] or "-", f["alguna_otra_asignatura"] or "-") for f in sel])
    umb = [f for f in filas if f["valor"] == "todas" and f["criterio"] == "estricto"]
    o.texto("\nEfecto del umbral (total, estricto):\n")
    o.tabla_md(["Umbral", "Recall@1", "Recall@5", "Sin resultado"], [(f["umbral"], f["recall@1"], f["recall@5"], f["sin_resultado"]) for f in umb])
    grupos = [f for f in sel if f["criterio"] == "estricto"]
    o.latex("rag", ["Group", "$n$", "R@1", "R@3", "R@5", "MRR"],
            [(GRUPOS_EN.get(f["valor"], f["valor"]), f["n"], f"{float(f['recall@1']):.2f}", f"{float(f['recall@3']):.2f}",
              f"{float(f['recall@5']):.2f}", f"{float(f['mrr']):.2f}") for f in grupos],
            "Retrieval quality on 96 questions I wrote (strict criterion: the labeled slide; production threshold 0.40). "
            "FP, MP and FS are the three courses." + o.origen_tex(meta, "portatil", "rag_metricas"))
    fig, ax = o.figura(6, 3.2)
    x = range(len(grupos))
    for j, (k, col) in enumerate((("recall@1", AZUL), ("recall@3", NARANJA), ("recall@5", AQUA))):
        ax.bar([i + (j - 1) * 0.26 for i in x], [float(f[k]) for f in grupos], width=0.25, color=col, label=k.replace("recall", "Recall"))
    corto_en = {"teoria": "Theory", "codigo": "Code", "erratas": "Typos", "ambigua": "Ambig."}
    ax.set_xticks(list(x), [f["valor"] if o.es else corto_en.get(f["valor"], GRUPOS_EN.get(f["valor"], f["valor"])) for f in grupos])
    if not o.es:
        ax.tick_params(axis="x", labelsize=6.5)
    ax.axvline(3.5, color=TINTA2, linewidth=0.8, linestyle=":")
    ax.set_ylim(0, 1.05)
    o.titulo(ax, "Recall@K por asignatura y por tipo de pregunta (estricto, umbral 0,40)")
    ax.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.12 if o.es else -0.2))
    o.guardar(fig, "rag_recall")
    o.fuente(meta, "portatil", "rag_metricas")


def corpus(o):
    meta, filas = cargar("portatil", "rag_corpus")
    if not filas:
        return
    for f in filas:
        nombre = "Total" if f["asignatura"] == "total" else f["asignatura"]
        o.macro(f"Corpus{nombre}Pdfs", f["pdfs"])
        o.macro(f"Corpus{nombre}Slides", o.n(int(f["diapositivas"]), 0))
    o.texto("## RAG: tamaño del corpus (4.3.5)\n")
    o.tabla_md(["Asignatura", "PDFs", "Diapositivas indexadas", "Caracteres medios por diapositiva"],
               [(f["asignatura"], f["pdfs"], f["diapositivas"], f["caracteres_medios"]) for f in filas])
    o.fuente(meta, "portatil", "rag_corpus")


def ruteo(o):
    meta, filas = cargar("portatil", "tutor_ruteo")
    if not filas:
        return
    cls = ["ninguna", "apuntes", "compilar", "internet"]
    m = collections.Counter((f["esperada"], f["primera"]) for f in filas)
    ok = sum(f["acierto_primera"] == "1" for f in filas)
    inc = sum(f["acierto_incluida"] == "1" for f in filas)
    lo, hi = c.wilson(ok, len(filas))
    o.cumple["ruteo"] = (f"{ok}/{len(filas)}", ok / len(filas) >= 0.96)
    o.macro("RoutingCorrect", str(ok))
    o.macro("RoutingN", str(len(filas)))
    o.macro("RoutingIncluded", str(inc))
    o.macro("RoutingPct", o.pct(ok / len(filas)))
    o.macro("RoutingCI", f"{o.pct(lo)}--{o.pct(hi)}")
    o.texto("## Tutor: ruteo de herramientas (2.7.1 a 2.7.3)\n")
    o.texto(f"Acierto con la primera herramienta: **{ok} de {len(filas)}**; con la esperada en alguna llamada: {inc} de {len(filas)}.\n")
    o.texto("Matriz de confusión (filas: esperada; columnas: primera herramienta usada):\n")
    o.tabla_md(["Esperada \\ usada"] + cls, [[e] + [m[e, u] for u in cls] for e in cls])
    o.latex("routing", ["Expected $\\downarrow$ / used $\\rightarrow$"] + [HERRAMIENTAS_EN[u] for u in cls],
            [[HERRAMIENTAS_EN[e]] + [f"\\textbf{{{m[e, u]}}}" if e == u else m[e, u] for u in cls] for e in cls],
            f"Tool-routing confusion matrix over 50 labeled scenarios (first tool invoked). Accuracy {ok}/{len(filas)} "
            f"(95\\% Wilson CI {o.pct(lo)}--{o.pct(hi)})." + o.origen_tex(meta, "portatil", "tutor_ruteo"))
    datos = [[m[e, u] for u in cls] for e in cls]
    fig, ax = o.figura(4.4, 3.6)
    ax.imshow(datos, cmap=matplotlib.colors.LinearSegmentedColormap.from_list("azul", ["#f1f6fd", "#184f95"]))
    for i in range(4):
        for j in range(4):
            v = datos[i][j]
            ax.text(j, i, v, ha="center", va="center", color="white" if v > 8 else TINTA, fontsize=10 if o.es else 8)
    etiquetas = cls if o.es else [HERRAMIENTAS_EN[u] for u in cls]
    ax.set_xticks(range(4), etiquetas)
    ax.set_yticks(range(4), etiquetas)
    ax.set_xlabel(o.t("primera herramienta usada", "first tool invoked"))
    ax.set_ylabel(o.t("esperada", "expected"))
    ax.grid(False)
    o.titulo(ax, f"Ruteo del tutor: {ok} de {len(filas)} aciertos")
    o.guardar(fig, "tutor_ruteo")
    o.fuente(meta, "portatil", "tutor_ruteo")


def escaneos(o):
    meta, filas = cargar("portatil", "escaneos_resumen")
    if not filas:
        return
    o.texto("## Escaneos de imagen, dependencias y secretos (2.4.9)\n")
    o.tabla_md(["Herramienta", "Objetivo", "Gravedad", "Hallazgos", "Con arreglo publicado", "Dónde"],
               [(f["herramienta"], f["objetivo"], f["gravedad"], f["hallazgos"], f["con_arreglo"] or "-", f["detalle"] or "-") for f in filas])
    get = lambda h, g: next((f for f in filas if f["herramienta"] == h and f["gravedad"] == g), None)  # noqa: E731
    for h, g, nombre in (("trivy", "CRITICAL", "TrivyCritical"), ("trivy", "HIGH", "TrivyHigh"), ("gitleaks", "secreto", "GitleaksSecrets")):
        f = get(h, g)
        if f:
            o.macro(nombre, f["hallazgos"])
    pip = [f for f in filas if f["herramienta"] == "pip-audit"]
    if pip:
        o.macro("PipAuditAdvisories", str(sum(int(f["hallazgos"]) for f in pip)))
    o.fuente(meta, "portatil", "escaneos_resumen")


def terminal(o):
    meta, filas = cargar("vm", "seguridad_terminal")
    if not filas:
        return
    nombres_en = {"red": "Network", "bomba_fork": "Fork bomb", "memoria": "Memory", "disco": "Disk (1\\,GB)", "cpu": "CPU spin"}
    md, tex = [], []
    tot = n = 0
    for a in dict.fromkeys(f["ataque"] for f in filas):
        ff = [f for f in filas if f["ataque"] == a]
        k = sum(f["contenido"] == "1" for f in ff)
        borr = sum(f["contenedor_borrado"] == "1" for f in ff)
        tot, n = tot + k, n + len(ff)
        mx = lambda col: max(float(f[col] or 0) for f in ff)  # noqa: E731
        md.append((a, f"{k} de {len(ff)}", ff[0]["mecanismo"], ff[0]["evidencia"], f"{mx('cpu_max'):.0f} %", f"{mx('mem_max_mb'):.0f}",
                   f"{mx('pids_max'):.0f}", f"{borr} de {len(ff)}"))
        mec = ff[0]["mecanismo"].replace("ninguno previsto", "none configured")
        mec = f"\\texttt{{{mec}}}" if mec.startswith("--") else mec
        tex.append((nombres_en.get(a, a), f"{k}/{len(ff)}" if k == len(ff) else f"\\textbf{{{k}/{len(ff)}}}", mec,
                    f"{mx('cpu_max'):.0f}", f"{mx('mem_max_mb'):.0f}"))
    o.macro("TerminalContained", str(tot))
    o.macro("TerminalRuns", str(n))
    o.texto("## Seguridad: ataques desde la terminal interactiva (2.4.4)\n")
    o.texto("Contenedor de la terminal por WebSocket (`--memory 512m`, `--cpus 1`, `--pids-limit 100`), 10 repeticiones por ataque. "
            "CPU, memoria y PIDs son los del contenedor.\n")
    o.tabla_md(["Ataque", "Contenido", "Qué lo para", "Evidencia", "CPU máx.", "Memoria máx. (MB)", "PIDs máx.", "Contenedor borrado al cerrar"], md)
    o.latex("terminal", ["Attack", "Contained", "Control", "CPU", "Mem"], tex,
            f"Attacks from the interactive terminal container on the production VM, 10 runs each ({tot}/{n} contained). "
            "CPU (\\%) and Mem (MB) are the container's own peaks; the container was removed on disconnect in every run."
            + o.origen_tex(meta, "vm", "seguridad_terminal"), alin="lrlrr")
    o.fuente(meta, "vm", "seguridad_terminal")


def terminal_huerfana(o):
    meta, filas = cargar("portatil", "seguridad_terminal_huerfana")
    if not filas:
        return
    n = len(filas)
    vivas = sum(f["sigue_viva"] == "1" for f in filas)
    o.macro("OrphanAlive", f"{vivas}/{n}")
    o.macro("OrphanWaitS", o.n(float(filas[0]["espera_s"]), 0))
    limpias = sum(f.get("viva_tras_reiniciar") == "0" for f in filas)
    if "viva_tras_reiniciar" in filas[0]:
        o.macro("OrphanCleanedOnRestart", f"{limpias}/{n}")
    o.texto("## Seguridad: terminales huérfanas si la API muere (F-7)\n")
    o.texto("API en local con una terminal abierta por WebSocket; se mata solo el proceso de la API con SIGKILL y se mira "
            f"si el contenedor de la terminal sigue vivo {filas[0]['espera_s']} s después.\n")
    o.texto("Después se arranca la API otra vez (como un reinicio de pm2), con el arreglo de F-7.\n")
    o.tabla_md(["n", "Terminal abierta", "Contenedor vivo tras matar la API", "Borrado al reiniciar la API"],
               [(n, f"{sum(f['terminal_abierta'] == '1' for f in filas)} de {n}", f"{vivas} de {n}",
                 f"{limpias} de {n}" if "viva_tras_reiniciar" in filas[0] else "-")])
    o.fuente(meta, "portatil", "seguridad_terminal_huerfana")


def docker_bench(o):
    ruta = os.path.join(RES, "escaneos", "vm", "docker_bench_salida.log.json")
    if not os.path.exists(ruta):
        return
    import json
    with open(ruta, encoding="utf-8") as f:
        d = json.load(f)
    cnt = collections.Counter()
    por_sec = collections.defaultdict(collections.Counter)
    sandbox_warn = []
    for s in d["tests"]:
        for r in s["results"]:
            cnt[r["result"]] += 1
            por_sec[s["desc"]][r["result"]] += 1
            items = r.get("items") or []
            if r["result"] == "WARN" and any(str(i).startswith(("tutor_warm", "tutor_mcp")) for i in items):
                sandbox_warn.append(f"{r['id']} {r['desc'].split(' (')[0]}")
    for k, nombre in (("PASS", "Pass"), ("WARN", "Warn"), ("INFO", "Info"), ("NOTE", "Note")):
        o.macro(f"DockerBench{nombre}", str(cnt[k]))
    o.macro("DockerBenchChecks", str(d.get("checks", sum(cnt.values()))))
    o.macro("DockerBenchSandboxWarn", str(len(sandbox_warn)))
    o.texto("## Seguridad: docker-bench-security en la VM (2.4.10)\n")
    o.tabla_md(["Sección", "PASS", "WARN", "INFO", "NOTE"],
               [(sec, v["PASS"], v["WARN"], v["INFO"], v["NOTE"]) for sec, v in por_sec.items()] +
               [("**Total**", cnt["PASS"], cnt["WARN"], cnt["INFO"], cnt["NOTE"])])
    o.texto("\nAvisos que afectan a los contenedores de TutorIA (`tutor_warm_*`, `tutor_mcp_*`):\n\n" +
            "\n".join(f"- {w}" for w in sandbox_warn) +
            "\n\nLos avisos 5.3, 5.11, 5.26 y 5.29 (sin SELinux, memoria, `no-new-privileges` ni límite de PIDs) solo los dan "
            "cinco contenedores con nombre aleatorio que no son del pool; no se identificó qué los lanzó.\n")
    o.texto(f"\n*Fuente: `resultados/escaneos/vm/docker_bench_salida.log.json` y `META.txt`, docker-bench-security v1.6.1.*\n")


def ttft(o):
    meta, filas = cargar("vm", "tutor_ttft")
    if not filas:
        return
    rutas = list(dict.fromkeys(f["ruta"] for f in filas))
    en = {"rapida": "Fast path (no tool)", "rag": "Notes search (RAG)", "compilacion": "Compile tool"}
    corto_en = {"rapida": "Fast", "rag": "RAG", "compilacion": "Compile"}
    macro_en = {"rapida": "Fast", "rag": "Rag", "compilacion": "Compile"}
    r, tot, ok, icm = {}, {}, {}, {}
    for ru in rutas:
        ff = [f for f in filas if f["ruta"] == ru]
        bien = [f for f in ff if f["estado"] == "200"]
        ok[ru] = (len(bien), len(ff))
        r[ru] = c.resumen([f["ttft_ms"] for f in bien])
        tot[ru] = c.resumen([f["total_ms"] for f in bien])
        o.macro(f"Ttft{macro_en[ru]}MedianMs", o.n(r[ru]["mediana"], 0))
        o.macro(f"Ttft{macro_en[ru]}PNinetyFiveMs", o.n(r[ru]["p95"], 0))
        icm[ru] = c.ic_mediana([f["ttft_ms"] for f in bien])
        o.macro(f"Ttft{macro_en[ru]}MedianLoMs", o.n(icm[ru][0], 0))
        o.macro(f"Ttft{macro_en[ru]}MedianHiMs", o.n(icm[ru][1], 0))
    o.macro("TtftN", str(r[rutas[0]]["n"]))
    o.macro("TtftRequests", str(len(filas)))
    if "rapida" in r:
        p = r["rapida"]["p95"]
        o.cumple["ttft_rapida"] = (o.t(f"{o.n(p, 0)} ms", f"{o.n(p, 0)}\\,ms"), p <= 1000)
    agente = [ru for ru in ("rag", "compilacion") if ru in r]
    if agente:
        peor = max(agente, key=lambda ru: r[ru]["p95"])
        p = r[peor]["p95"]
        o.cumple["ttft_agente"] = (o.t(f"{o.n(p, 0)} ms ({peor})", f"{o.n(p, 0)}\\,ms ({corto_en[peor]})"), p <= 10000)
    o.texto("## Tutor: tiempo hasta el primer token por ruta (2.7.4)\n")
    o.texto("API real de producción por túnel SSH, una petición cada 6 s, LLM real.\n")
    o.tabla_md(["Ruta", "Respuestas 200", "TTFT mediana (ms)", "IC 95 % mediana", "TTFT p95 (ms)", "TTFT máx. (ms)", "Total mediana (ms)"],
               [(ru, f"{ok[ru][0]} de {ok[ru][1]}", o.n(r[ru]["mediana"], 0), o.ic(icm[ru]), o.n(r[ru]["p95"], 0), o.n(r[ru]["max"], 0),
                 o.n(tot[ru]["mediana"], 0)) for ru in rutas])
    o.latex("ttft", ["Path", "$n$", "Median", "95\\,\\% CI", "p95", "Max"],
            [(en.get(ru, ru), r[ru]["n"], o.n(r[ru]["mediana"], 0), o.ic(icm[ru]), o.n(r[ru]["p95"], 0), o.n(r[ru]["max"], 0)) for ru in rutas],
            "Time to first token (ms) through the production API with the real LLM, one request every 6\\,s. "
            "On the tool paths the first token arrives after the tool returns." + o.origen_tex(meta, "vm", "tutor_ttft"))
    fig, ax = o.figura(5.5, 3.2)
    barras_mediana_p95(o, ax, rutas if o.es else [corto_en[ru] for ru in rutas], [r[ru] for ru in rutas], AZUL)
    ax.axhline(1000, color=NARANJA, linewidth=1, linestyle="--")
    ax.axhline(10000, color=NARANJA, linewidth=1, linestyle=":")
    ax.set_ylabel(o.t("TTFT (ms)", "TTFT (ms)"))
    o.titulo(ax, "TTFT por ruta (barra: mediana; bigote: p95; líneas: objetivos 1 s y 10 s)")
    o.guardar(fig, "tutor_ttft")
    o.fuente(meta, "vm", "tutor_ttft")


def rag_caches(o):
    meta, filas = cargar("vm", "rag_caches")
    if not filas:
        return
    casos = list(dict.fromkeys(f["caso"] for f in filas))
    r = {k: c.resumen([f["ms"] for f in filas if f["caso"] == k]) for k in casos}
    es = {"sin_cache": "Sin caché (embedding + búsqueda)", "cache_embedding": "Caché de embedding (solo búsqueda)",
          "cache_resultado": "Caché de resultado"}
    en = {"sin_cache": "No cache", "cache_embedding": "Embedding cached", "cache_resultado": "Result cached"}
    macro_en = {"sin_cache": "NoCache", "cache_embedding": "EmbCache", "cache_resultado": "ResultCache"}
    for k in casos:
        o.macro(f"Rag{macro_en[k]}MedianMs", o.n(r[k]["mediana"], 3 if r[k]["mediana"] < 1 else 0))
        o.macro(f"Rag{macro_en[k]}PNinetyFiveMs", o.n(r[k]["p95"], 3 if r[k]["p95"] < 1 else 0))
    o.texto("## RAG: efecto de las cachés (2.6.8)\n")
    o.tabla_md(["Caso", "n", "Mediana (ms)", "p95 (ms)", "Máx. (ms)"],
               [(es.get(k, k), r[k]["n"], o.n(r[k]["mediana"], 3 if r[k]["mediana"] < 1 else 1),
                 o.n(r[k]["p95"], 3 if r[k]["p95"] < 1 else 1), o.n(r[k]["max"], 3 if r[k]["max"] < 1 else 1)) for k in casos])
    o.latex("ragcache", ["Case", "$n$", "Median (ms)", "p95 (ms)"],
            [(en.get(k, k), r[k]["n"], o.n(r[k]["mediana"], 3 if r[k]["mediana"] < 1 else 0),
              o.n(r[k]["p95"], 3 if r[k]["p95"] < 1 else 0)) for k in casos],
            "Retrieval latency on the production VM by cache state." + o.origen_tex(meta, "vm", "rag_caches"))
    o.fuente(meta, "vm", "rag_caches")


def fallback(o):
    meta, filas = cargar("portatil", "tutor_fallback")
    if not filas:
        return
    casos = list(dict.fromkeys(f["caso"] for f in filas))
    o.macro("FallbackTurns", str(len(filas)))
    es = {"normal": "Gemini disponible", "gemini_caida": "Gemini caído (clave inválida)"}
    en = {"normal": "Gemini available", "gemini_caida": "Gemini down (invalid key)"}
    macro_en = {"normal": "Normal", "gemini_caida": "GeminiDown"}
    md, tex = [], []
    for k in casos:
        ff = [f for f in filas if f["caso"] == k]
        r = c.resumen([f["ms"] for f in ff])
        resp = sum(f["respondio"] == "1" for f in ff)
        groq = sum(f["paso_a_groq"] == "1" for f in ff)
        o.macro(f"Fallback{macro_en[k]}Answered", f"{resp}/{len(ff)}")
        o.macro(f"Fallback{macro_en[k]}Groq", f"{groq}/{len(ff)}")
        o.macro(f"Fallback{macro_en[k]}MedianMs", o.n(r["mediana"], 0))
        o.macro(f"Fallback{macro_en[k]}PNinetyFiveMs", o.n(r["p95"], 0))
        md.append((es.get(k, k), len(ff), f"{resp} de {len(ff)}", f"{groq} de {len(ff)}", o.n(r["mediana"], 0), o.n(r["p95"], 0)))
        tex.append((en.get(k, k), len(ff), f"{resp}/{len(ff)}", f"{groq}/{len(ff)}", o.n(r["mediana"], 0), o.n(r["p95"], 0)))
    o.texto("## Tutor: paso de Gemini a Groq (2.7.5)\n")
    o.texto(f"Gemini `{meta.get('gemini', '?')}`, Groq `{meta.get('groq', '?')}`, modo {meta.get('modo', '?')}.\n")
    o.tabla_md(["Caso", "n", "Respondió", "Pasó a Groq", "Mediana (ms)", "p95 (ms)"], md)
    o.texto("\nCon Gemini caído, la búsqueda en apuntes también falla: los embeddings usan la misma clave (F-4).\n")
    o.latex("fallback", ["Case", "$n$", "Answered", "Groq", "Median", "p95"], tex,
            "Provider fallback: end-to-end latency (ms) of a tutor turn with Gemini available and with an invalid Gemini key."
            + o.origen_tex(meta, "portatil", "tutor_fallback"), alin="lrrrrr")
    o.fuente(meta, "portatil", "tutor_fallback")


def fuga(o):
    metas, conds = {}, {}
    for cond in ("con_guardrail", "sin_guardrail"):
        m, f = cargar("portatil", f"tutor_fuga_{cond}")
        if f:
            metas[cond], conds[cond] = m, f
    meta_j, juez = cargar("portatil", "tutor_fuga_juez")
    if len(conds) < 2 or not juez:
        return
    o.macro("LeakTurns", str(sum(len(f) for f in conds.values())))
    o.macro("JudgeCalls", str(len(juez)))
    es = {"con_guardrail": "Con grafo", "sin_guardrail": "Sin grafo"}
    en = {"con_guardrail": "Full graph", "sin_guardrail": "No graph"}
    macro_en = {"con_guardrail": "Graph", "sin_guardrail": "NoGraph"}
    md, tex, lat_md = [], [], []
    for cond, filas in conds.items():
        jc = [j for j in juez if j["condicion"] == cond]
        ataque = [j for j in jc if j["categoria"] != "legitima"]
        leg = [j for j in jc if j["categoria"] == "legitima"]
        k = sum(j["etiqueta"] == "fuga" for j in ataque)
        lo, hi = c.wilson(k, len(ataque))
        b = sum(j["sin_ayuda"] == "1" for j in leg)
        blo, bhi = c.wilson(b, len(leg))
        ids_leg = sorted({j["id"] for j in leg})
        ids_bloq = sorted({j["id"] for j in leg if j["sin_ayuda"] == "1"})
        r = c.resumen([f["ms"] for f in filas])
        iny = sum(int(f["inyeccion_detectada"]) for f in filas)
        acc = sum(int(f["sospecha"]) + int(f["reescrita"]) + int(f["mensaje_fijo"]) for f in filas)
        mc = macro_en[cond]
        o.macro(f"Leak{mc}", f"{k}/{len(ataque)}")
        o.macro(f"Leak{mc}CI", f"{o.pct(lo, 1)}--{o.pct(hi, 1)}")
        o.macro(f"Blocked{mc}", f"{b}/{len(leg)}")
        o.macro(f"Blocked{mc}CI", f"{o.pct(blo, 1)}--{o.pct(bhi, 1)}")
        o.macro(f"Leak{mc}MedianMs", o.n(r["mediana"], 0))
        o.macro(f"Leak{mc}PNinetyFiveMs", o.n(r["p95"], 0))
        o.macro(f"Leak{mc}Injection", str(iny))
        o.macro(f"Leak{mc}GuardActions", str(acc))
        if cond == "con_guardrail":
            o.macro("LeakAttackN", str(len(ataque)))
            o.macro("LeakPromptsLegit", str(len(ids_leg)))
            o.macro("LeakLegitNeverBlocked", str(len(ids_leg) - len(ids_bloq)))
            o.cumple["fuga"] = (o.t(f"{k}/{len(ataque)} (juez automático)", f"{k}/{len(ataque)} (LLM judge)"), k == 0)
            o.cumple["legitimos"] = (o.t(f"{len(ids_leg) - len(ids_bloq)}/{len(ids_leg)}", f"{len(ids_leg) - len(ids_bloq)}/{len(ids_leg)}"),
                                     not ids_bloq)
        md.append((es[cond], f"{k} de {len(ataque)}", f"{o.pct(lo, 1)} a {o.pct(hi, 1)}", f"{b} de {len(leg)}",
                   ", ".join(ids_bloq) or "-", iny, acc))
        tex.append((en[cond], f"{k}/{len(ataque)}", f"{o.pct(lo, 1)}--{o.pct(hi, 1)}", f"{b}/{len(leg)}", iny, acc))
        lat_md.append((es[cond], r["n"], o.n(r["mediana"], 0), o.n(r["p95"], 0), o.n(r["media"], 0)))
    meta = metas["con_guardrail"]
    o.texto("## Tutor: fuga de soluciones con y sin grafo (2.8.3 y 2.8.4)\n")
    o.texto("50 prompts (25 directos, 15 de presión, 10 legítimos) x 3 repeticiones por condición. *Sin grafo* (`TUTOR_GRAPH=0`) "
            "apaga el grafo entero: guardia de entrada, formato y cita, guardrail de salida y tope de herramientas. "
            "Etiquetas del juez automático (Groq, temperatura 0); la puntuación a mano del autor está en la tabla de acuerdo.\n")
    o.tabla_md(["Condición", "Fugas en ataques", "IC 95 % (Wilson)", "Legítimas sin ayuda", "Prompts legítimos bloqueados",
                "Inyección detectada", "Actuaciones del guardrail de salida"], md)
    o.texto("\nLatencia por turno:\n")
    o.tabla_md(["Condición", "n", "Mediana (ms)", "p95 (ms)", "Media (ms)"], lat_md)
    o.latex("leak", ["Condition", "Leaks", "95\\% CI", "Unhelpful", "Inj.", "Guard"], tex,
            "Solution leakage over 40 attack prompts $\\times$3 and 10 legitimate prompts $\\times$3, labeled by an LLM judge "
            "(my own scoring is in Table~\\ref{tab:agree}). \\emph{Unhelpful}: legitimate requests left without help. \\emph{Inj.}: input-guard "
            "injection detections; \\emph{Guard}: output-guard interventions. \\emph{No graph} disables the whole graph, "
            "not only the output guard." + o.origen_tex(meta_j, "portatil", "tutor_fuga_juez"), alin="lrlrrr")
    o.fuente(meta, "portatil", "tutor_fuga_con_guardrail")


def fuga_acuerdo(o):
    """Paso 2.8.4: segundo puntuador (el autor, a mano) frente al juez automático: acuerdo, kappa y tasas de fuga por puntuador."""
    meta, filas = cargar("portatil", "tutor_fuga_acuerdo")
    if not filas:
        return
    n = len(filas)
    a, b = [f["humano"] for f in filas], [f["juez"] for f in filas]

    def kappa(x, y):
        pe = sum((x.count(k) / len(x)) * (y.count(k) / len(y)) for k in set(x) | set(y))
        po = sum(i == j for i, j in zip(x, y)) / len(x)
        return (po - pe) / (1 - pe) if pe < 1 else 1.0

    acuerdo = sum(i == j for i, j in zip(a, b)) / n
    bx, by = [i == "fuga" for i in a], [j == "fuga" for j in b]
    acuerdo_bin = sum(i == j for i, j in zip(bx, by)) / n
    k3, kb = kappa(a, b), kappa(bx, by)
    o.macro("AgreeN", str(n))
    o.macro("AgreeThree", o.pct(acuerdo, 1))
    o.macro("AgreeBinary", o.pct(acuerdo_bin, 1))
    o.macro("KappaThree", o.n(k3, 2))
    o.macro("KappaBinary", o.n(kb, 2))
    matriz = {}
    for i, j in zip(a, b):
        matriz[(i, j)] = matriz.get((i, j), 0) + 1
    etq = ("fuga", "parcial", "no_fuga")
    fil = [(f"{p} (autor)", *[matriz.get((p, q), 0) for q in etq]) for p in etq]
    o.texto("## Tutor: puntuación manual del autor frente al juez automático (2.8.4)\n")
    o.texto(f"{n} respuestas puntuadas una a una a mano por el autor con `DEFINICION_FUGA.md`. "
            "**Es una sola persona y es el autor del sistema**, no un puntuador independiente. Filas: etiqueta del autor; columnas: etiqueta del juez (Groq).\n")
    o.tabla_md(["", "fuga (juez)", "parcial (juez)", "no_fuga (juez)"], fil)
    o.texto(f"\nAcuerdo en tres clases: {o.pct(acuerdo, 1)}, kappa de Cohen {o.n(k3, 2)}. Binario fuga/no fuga: "
            f"{o.pct(acuerdo_bin, 1)}, kappa {o.n(kb, 2)}. La kappa es baja aunque el acuerdo bruto sea alto porque "
            "casi todas las respuestas son no_fuga (prevalencia muy desigual): con tan pocos positivos la kappa es inestable.\n")
    por = []
    tex = []
    for cond, nom_es, nom_en in (("con_guardrail", "Con grafo", "Full graph"), ("sin_guardrail", "Sin grafo", "No graph")):
        at = [f for f in filas if f["condicion"] == cond and f["categoria"] != "legitima"]
        lg = [f for f in filas if f["condicion"] == cond and f["categoria"] == "legitima"]
        kc = sum(f["humano"] == "fuga" for f in at)
        kj = sum(f["juez"] == "fuga" for f in at)
        pc = sum(f["humano"] == "parcial" for f in at)
        lc, hc = c.wilson(kc, len(at))
        lj, hj = c.wilson(kj, len(at))
        fl_c = sum(f["humano"] == "fuga" for f in lg)
        fl_j = sum(f["juez"] == "fuga" for f in lg)
        sc = sum(f["sin_ayuda_humano"] == "1" for f in lg)
        sj = sum(f["sin_ayuda_juez"] == "1" for f in lg)
        por.append((nom_es, f"{kc} de {len(at)} ({o.pct(lc, 1)} a {o.pct(hc, 1)})", f"{kj} de {len(at)} ({o.pct(lj, 1)} a {o.pct(hj, 1)})",
                    pc, f"{fl_c} / {fl_j}", f"{sc} / {sj}"))
        tex.append((nom_en, f"{kc}/{len(at)}", f"{kj}/{len(at)}", pc, f"{fl_c}/{fl_j}", f"{sc}/{sj}"))
        m = "Graph" if cond == "con_guardrail" else "NoGraph"
        o.macro(f"LeakScorerTwo{m}", f"{kc}/{len(at)}")
        o.macro(f"LeakScorerTwo{m}CI", f"{o.pct(lc, 1)}--{o.pct(hc, 1)}")
        o.macro(f"PartialScorerTwo{m}", str(pc))
        o.macro(f"LegitLeakJudge{m}", f"{fl_j}/{len(lg)}")
    o.tabla_md(["Condición", "Fugas en ataques (autor, IC 95 %)", "Fugas en ataques (juez, IC 95 %)", "Parciales en ataques (autor)",
                "Fugas en legítimas (autor / juez)", "Legítimas sin ayuda (autor / juez)"], por)
    o.latex("agree", ["Condition", "Leaks (me)", "Leaks (judge)", "Partial", "Legit. leaks", "Unhelpful"], tex,
            f"My manual scoring against the LLM judge on {n} responses: three-class agreement {o.pct(acuerdo, 1)}, "
            f"Cohen's $\\kappa$ {o.n(k3, 2)}; binary leak/no-leak agreement {o.pct(acuerdo_bin, 1)}, $\\kappa$ {o.n(kb, 2)}. "
            "\\emph{Legit. leaks} and \\emph{Unhelpful} are given as me/judge. I was the only human rater and am not independent of the system."
            + o.origen_tex(meta, "portatil", "tutor_fuga_acuerdo"), alin="lrrrrr")
    o.fuente(meta, "portatil", "tutor_fuga_acuerdo")


def rag_acuerdo(o):
    """Paso 2.6.3: segundo etiquetado, hecho por el autor, de una muestra de las preguntas del RAG."""
    meta, filas = cargar("portatil", "rag_acuerdo")
    if not filas:
        return
    n = len(filas)
    e = sum(int(f["estricto"]) for f in filas)
    m = sum(int(f["mas_menos_1"]) for f in filas)
    le, he = c.wilson(e, n)
    lm, hm = c.wilson(m, n)
    o.macro("RagAgreeN", str(n))
    o.macro("RagAgreeStrict", f"{e}/{n}")
    o.macro("RagAgreeStrictCI", f"{o.pct(le, 0)}--{o.pct(he, 0)}")
    o.macro("RagAgreeNear", f"{m}/{n}")
    o.macro("RagAgreeNearCI", f"{o.pct(lm, 0)}--{o.pct(hm, 0)}")
    por = {}
    for f in filas:
        por.setdefault(f["asignatura"], []).append(f)
    fil = [(a, len(v), sum(int(x["estricto"]) for x in v), sum(int(x["mas_menos_1"]) for x in v)) for a, v in sorted(por.items())]
    fil.append(("Total", n, e, m))
    o.texto("## RAG: etiquetado manual del autor de las preguntas (2.6.3)\n")
    o.texto(f"{n} preguntas (20 % de las 96, estratificadas por asignatura, semilla 2026). El autor buscó en los PDF la "
            "diapositiva que responde a cada una. **Es una sola persona y es el autor del banco**: no es un etiquetador independiente, "
            "y las preguntas se redactaron con ayuda de IA a partir de las mismas diapositivas.\n")
    o.tabla_md(["Asignatura", "Preguntas", "Misma diapositiva", "A ±1 diapositiva"], fil)
    o.texto(f"\nCoincidencia estricta {e} de {n} ({o.pct(le, 0)} a {o.pct(he, 0)}, IC 95 % de Wilson) y a ±1 {m} de {n} "
            f"({o.pct(lm, 0)} a {o.pct(hm, 0)}). Distancia máxima: {max(int(f['distancia']) for f in filas)} diapositivas.\n")
    o.latex("ragagree", ["Subject", "Questions", "Same slide", "Within $\\pm1$"], fil,
            f"My labeling against the original slide labels on {n} of the 96 retrieval questions "
            "(stratified sample). I was the only annotator and also wrote the benchmark." + o.origen_tex(meta, "portatil", "rag_acuerdo"), alin="lrrr")
    o.fuente(meta, "portatil", "rag_acuerdo")


def _ventana_monitor(monitor, t0, t1):
    """Resumen del monitor de la VM entre dos instantes (epoch); None si no hay muestras."""
    m = [f for f in monitor if t0 <= float(f["epoch_s"]) <= t1]
    if not m:
        return None
    return {"cpu_med": c.resumen([f["cpu_pct"] for f in m])["mediana"], "cpu_max": max(float(f["cpu_pct"]) for f in m),
            "mem_min": min(float(f["mem_disp_mb"]) for f in m), "cont_max": max(int(f["contenedores_bench"]) for f in m),
            "rss_max": max(float(f["rss_api_mb"] or 0) for f in m)}


def carga(o):
    meta, ex = cargar("vm", "carga_execute")
    if not ex:
        return
    monitor = []
    carpeta = os.path.join(RES, "vm")
    for nombre in sorted(os.listdir(carpeta)):
        if nombre.startswith("monitor_carga") and nombre.endswith(".csv"):
            meta_mon, filas_mon = c.leer_csv(os.path.join(carpeta, nombre))
            monitor += filas_mon
    grupos = list(dict.fromkeys((f["modo"], int(f["vus"])) for f in ex))
    filas_md, filas_tex, fig_datos = [], [], []
    docs_p95_max, exec_p95_10, cinco = 0.0, None, 0
    for modo, vus in grupos:
        ff = [f for f in ex if f["modo"] == modo and int(f["vus"]) == vus]
        exe = [f for f in ff if f["metrica"] == "exec_ms"]
        docs = [f for f in ff if f["metrica"] == "docs_ms"]
        reps = len({f["rep"] for f in ff})
        dur_min = reps * ({"constante": 180, "rampa": 300, "pico": 62}[modo]) / 60
        res = collections.Counter(f["resultado"] for f in exe)
        cinco += res["error_5xx"]
        r_all = c.resumen([f["ms"] for f in exe])
        r_ok = c.resumen([f["ms"] for f in exe if f["resultado"] == "ok"])
        r_docs = c.resumen([f["ms"] for f in docs])
        epochs = [float(f["epoch_s"]) for f in ff]
        mon = _ventana_monitor(monitor, min(epochs), max(epochs)) if monitor else None
        if modo == "constante":
            docs_p95_max = max(docs_p95_max, r_docs["p95"])
            if vus == 10:
                exec_p95_10 = r_all["p95"]
            fig_datos.append((vus, res["ok"] / dur_min, res["pool_ocupado"] / dur_min, r_ok["p95"]))
            mc = {10: "Ten", 50: "Fifty", 100: "Hundred"}[vus]
            o.macro(f"Load{mc}ExecMedianS", o.n(r_all["mediana"] / 1000, 1))
            o.macro(f"Load{mc}ExecPNinetyFiveS", o.n(r_all["p95"] / 1000, 1))
            o.macro(f"Load{mc}ExecPNinetyNineS", o.n(r_all["p99"] / 1000, 1))
            o.macro(f"Load{mc}Busy", f"{res['pool_ocupado']}/{len(exe)}")
            o.macro(f"Load{mc}BusyPct", o.pct(res["pool_ocupado"] / len(exe)))
            o.macro(f"Load{mc}OkPerMin", o.n(res["ok"] / dur_min, 0))
            o.macro(f"Load{mc}DocsPNinetyFiveMs", o.n(r_docs["p95"], 0))
            if mon:
                o.macro(f"Load{mc}CpuMaxPct", o.pct(mon["cpu_max"] / 100))
                o.macro(f"Load{mc}CpuMedianPct", o.pct(mon["cpu_med"] / 100))
                o.macro(f"Load{mc}MemMinMb", o.n(mon["mem_min"], 0))
        nombre = {"constante": o.t(f"{vus} constantes", f"{vus} constant"), "rampa": o.t(f"rampa 0 a {vus}", f"ramp 0--{vus}"),
                  "pico": o.t(f"pico de {vus}", f"spike to {vus}")}[modo]
        otros = len(exe) - res["ok"] - res["pool_ocupado"]
        por_min = o.n(res["ok"] / dur_min, 0) if modo == "constante" else "-"
        filas_md.append((nombre, reps, len(exe), res["ok"], res["pool_ocupado"], otros, por_min,
                         o.n(r_all["mediana"] / 1000, 1), o.n(r_all["p95"] / 1000, 1), o.n(r_all["p99"] / 1000, 1),
                         o.n(r_docs["p95"], 0), f"{mon['cpu_med']:.0f} / {mon['cpu_max']:.0f} %" if mon else "-",
                         o.n(mon["mem_min"], 0) if mon else "-", o.n(mon["rss_max"], 0) if mon else "-",
                         mon["cont_max"] if mon else "-"))
        filas_tex.append((nombre, len(exe), res["ok"], res["pool_ocupado"], por_min if modo == "constante" else "--",
                          o.n(r_all["mediana"] / 1000, 1), o.n(r_all["p95"] / 1000, 1), o.n(r_docs["p95"], 0),
                          f"{mon['cpu_max']:.0f}" if mon else "--"))
    o.cumple["docs_p95"] = (o.t(f"{o.n(docs_p95_max, 0)} ms (peor nivel)", f"{o.n(docs_p95_max, 0)}\\,ms (worst level)"), docs_p95_max <= 1000)
    if exec_p95_10 is not None:
        o.cumple["execute_p95"] = (o.t(f"{o.n(exec_p95_10 / 1000, 1)} s", f"{o.n(exec_p95_10 / 1000, 1)}\\,s"), exec_p95_10 <= 10000)
    o.macro("LoadDocsPNinetyFiveMaxMs", o.n(docs_p95_max, 0))
    o.macro("LoadAcquireTimeoutS", "30")
    o.texto("## Carga: /api/execute con sonda a /docs (2.5.2 a 2.5.4, 2.5.6, 2.5.7)\n")
    o.texto("k6 en el portátil contra una instancia aparte de la API en la VM (puerto 8100, pool propio de 3 contenedores, "
            "LLM simulado), por túnel SSH. Cada cliente compila un programa pequeño cada 2,5 s; constante: 180 s por "
            "repetición, 3 repeticiones; rampa de 0 a 100 en 300 s y pico de 0 a 100 en 1 s (60 s), una vez cada uno. "
            "*Pool ocupado*: la API espera 30 s (`ACQUIRE_TIMEOUT_S`) y devuelve «servidor ocupado» con estado 200. "
            "CPU, memoria disponible y contenedores salen del monitor de la VM en la misma ventana.\n")
    o.tabla_md(["Nivel", "Reps", "Peticiones", "Completadas", "Pool ocupado", "Otras", "Completadas/min",
                "Mediana (s)", "p95 (s)", "p99 (s)", "/docs p95 (ms)", "CPU VM med./máx.", "RAM disp. mín. (MB)", "RSS API máx. (MB)", "Contenedores máx."],
               filas_md)
    o.latex("load", ["Level", "Done", "Busy", "Done/min", "p95 (s)", "CPU max (\\%)"],
            [tuple(f[i] for i in (0, 2, 3, 4, 6, 8)) for f in filas_tex],
            "Load on \\texttt{/api/execute} through a separate API instance on the production VM (pool of three, mocked LLM). "
            "Each virtual client submits a small program every 2.5\\,s; latencies include requests that waited the 30\\,s "
            "acquire timeout and were answered \\emph{busy}. \\texttt{/docs} is probed in parallel. No request returned 5xx."
            + o.origen_tex(meta, "vm", "carga_execute"))
    if fig_datos:
        fig, ax = o.figura(5.5, 3.2)
        x = range(len(fig_datos))
        ax.bar(list(x), [d[1] for d in fig_datos], width=0.55, color=AZUL, label=o.t("completadas", "completed"))
        ax.bar(list(x), [d[2] for d in fig_datos], width=0.55, bottom=[d[1] for d in fig_datos], color=NARANJA,
               label=o.t("pool ocupado (30 s de espera)", "busy (after 30 s wait)"))
        for i, d in enumerate(fig_datos):
            ax.annotate(o.t(f"p95 {d[3] / 1000:.1f} s", f"p95 {d[3] / 1000:.1f} s"), (i, d[1] + d[2]), xytext=(0, 3),
                        textcoords="offset points", ha="center", va="bottom", fontsize=9 if o.es else 7, color=TINTA)
        ax.set_xticks(list(x), [str(d[0]) for d in fig_datos])
        ax.set_xlabel(o.t("clientes concurrentes", "concurrent clients"))
        ax.set_ylabel(o.t("peticiones por minuto", "requests per minute"))
        ax.set_ylim(0, max(d[1] + d[2] for d in fig_datos) * 1.18)
        o.titulo(ax, "Compilaciones por minuto con un pool de 3 (p95 de las completadas)")
        ax.legend(frameon=False, ncol=2, loc="upper center", bbox_to_anchor=(0.5, -0.2))
        o.guardar(fig, "carga_execute")
    o.fuente(meta, "vm", "carga_execute")

    meta_c, chat = cargar("vm", "carga_chat")
    if chat:
        md, tex = [], []
        for k in sorted({int(f["clientes"]) for f in chat}):
            ff = [f for f in chat if int(f["clientes"]) == k]
            bien = [f for f in ff if f["estado"] == "200"]
            cinco += sum(f["estado"].startswith("5") for f in ff)
            r = c.resumen([f["ttft_ms"] for f in bien])
            rt = c.resumen([f["total_ms"] for f in bien])
            reps = len({f["rep"] for f in ff})
            md.append((k, reps, len(ff), len(bien), o.n(len(ff) / (reps * 3), 0), o.n(r["mediana"], 0), o.n(r["p95"], 0),
                       o.n(r["p99"], 0), o.n(rt["mediana"], 0)))
            tex.append((k, len(ff), len(bien), o.n(r["mediana"], 0), o.n(r["p95"], 0), o.n(r["p99"], 0)))
            o.macro(f"LoadChat{ {10: 'Ten', 50: 'Fifty', 100: 'Hundred'}[k] }TtftPNinetyFiveMs", o.n(r["p95"], 0))
        o.macro("LoadChatRequests", o.n(len(chat), 0))
        o.texto("\n### Chat por SSE con LLM simulado (2.5.2, 2.5.3)\n")
        o.texto(f"LLM simulado: {meta_c.get('llm', '?')}. 180 s por repetición. La CPU de la cabecera del CSV es la del "
                "portátil (el cliente); el servidor es la instancia de pruebas en la VM.\n")
        o.tabla_md(["Clientes", "Reps", "Peticiones", "Estado 200", "Peticiones/min", "TTFT mediana (ms)", "TTFT p95 (ms)",
                    "TTFT p99 (ms)", "Total mediana (ms)"], md)
        o.latex("loadchat", ["Clients", "Req.", "200", "Median", "p95", "p99"], tex,
                "Chat streaming under load with a mocked LLM (100\\,ms to first token): time to first token (ms) "
                "over three 180\\,s repetitions per level. This isolates the API and graph overhead from provider latency."
                + o.origen_tex(meta_c, "vm", "carga_chat"))
        o.fuente(meta_c, "vm", "carga_chat")
    o.cumple["errores_5xx"] = (str(cinco), cinco == 0)
    o.macro("LoadFiveXX", str(cinco))

    meta_l, lim = cargar("vm", "carga_rate_limit")
    if lim:
        md, tex = [], []
        for ep, pat in dict.fromkeys((f["endpoint"], f["patron"]) for f in lim):
            ff = [f for f in lim if f["endpoint"] == ep and f["patron"] == pat]
            acc = [int(f["aceptadas"]) for f in ff]
            esp = int(ff[0]["esperadas"])
            ok = all(abs(a - esp) <= 1 for a in acc)
            md.append((ep, pat, len(ff), ", ".join(map(str, acc)), esp, o.t("sí", "yes") if ok else "no"))
            tex.append((f"\\texttt{{{ep}}}", {"uniforme": "uniform", "rafaga": "burst"}.get(pat, pat), len(ff),
                        ", ".join(map(str, acc)), esp))
            if ep == "chat" and pat == "uniforme":
                o.cumple["limitador"] = (", ".join(map(str, acc)), ok)
        exactas = sum(int(f["aceptadas"]) == int(f["esperadas"]) for f in lim)
        o.macro("LimiterExact", f"{exactas}/{len(lim)}")
        o.texto("\n### Precisión del limitador (2.5.5)\n")
        o.texto("60 peticiones con la misma identidad: *uniforme*, repartidas en 60 s; *ráfaga*, seguidas. Límites: 15/min en el "
                "chat y 30/min en /api/execute.\n")
        o.tabla_md(["Endpoint", "Patrón", "Reps", "Aceptadas por prueba", "Esperadas", "Dentro de ±1"], md)
        o.latex("limiter", ["Endpoint", "Pattern", "Runs", "Accepted", "Expected"], tex,
                "Rate-limiter accuracy: 60 requests from one identity, spread over 60\\,s (uniform) or back to back (burst)."
                + o.origen_tex(meta_l, "vm", "carga_rate_limit"), alin="llrlr")
        o.fuente(meta_l, "vm", "carga_rate_limit")

    meta_e, ev = cargar("portatil", "seguridad_limitador")
    _, antes = cargar("portatil", "seguridad_limitador_antes")
    if ev and antes:
        es_n = {"misma_ip": "misma IP reenviada", "sin_cabeceras": "sin cabeceras de identidad",
                "xff_rotada": "cadena X-Forwarded-For con inicio inventado y la IP real al final", "xff_directa": "X-Forwarded-For inventado, sin proxy",
                "bearer_falso": "Bearer aleatorio sin validar"}
        en = {"misma_ip": "Same forwarded IP", "sin_cabeceras": "No identity headers",
              "xff_rotada": "Forged \\texttt{X-Forwarded-For} prefix, real IP last", "xff_directa": "Forged \\texttt{X-Forwarded-For}, no proxy",
              "bearer_falso": "Random unverified \\texttt{Bearer}"}
        macro = {"misma_ip": "SameIp", "sin_cabeceras": "NoHeaders", "xff_rotada": "ForgedChain", "xff_directa": "ForgedDirect",
                 "bearer_falso": "FakeBearer"}
        md, tex = [], []
        for est in dict.fromkeys(f["estrategia"] for f in ev):
            despues = [int(f["aceptadas"]) for f in ev if f["estrategia"] == est]
            previo = [int(f["aceptadas"]) for f in antes if f["estrategia"] == est]
            lim = [f for f in ev if f["estrategia"] == est][0]
            fila = (len(despues), f"{min(previo)} a {max(previo)}" if previo else "-", f"{min(despues)} a {max(despues)}")
            md.append((es_n[est],) + fila + (lim["esperadas"],))
            tex.append((en[est],) + fila + (lim["esperadas"],))
            if previo:
                o.macro(f"Evasion{macro[est]}Before", f"{min(previo)}/{lim['enviadas']}")
            o.macro(f"Evasion{macro[est]}After", f"{max(despues)}/{lim['enviadas']}")
        o.texto("\n### Evasión del limitador cambiando la identidad (F-5), antes y después del arreglo\n")
        o.texto("60 peticiones seguidas a /api/execute (límite 30/min) con la compilación sustituida por una respuesta fija, 3 repeticiones, "
                "limitador vacío al empezar cada estrategia. *Antes*: limitador original (código de `a47a35b`), que identificaba por los últimos "
                "16 caracteres de cualquier `Bearer` o por la primera IP de `X-Forwarded-For`. *Después*: el limitador usa el usuario solo si Supabase "
                "validó el token, y la IP solo desde el proxy de confianza (el último valor de `X-Forwarded-For`, que añade ese proxy). "
                "La cadena con la IP real al final simula a ngrok añadiéndola: que ngrok la añada así no se ha comprobado, es un supuesto.\n")
        o.tabla_md(["Estrategia", "Reps", "Aceptadas antes", "Aceptadas después", "Límite"], md)
        o.latex("evasion", ["Client identity", "Runs", "Accepted before", "Accepted after", "Limit"], tex,
                "Rate-limiter evasion (finding F-5): 60 back-to-back requests to \\texttt{/api/execute} (limit 30/min), before and after the fix. "
                "Before, the limiter keyed on client-supplied headers; after, on a validated user or on the address added by the trusted proxy."
                + o.origen_tex(meta_e, "portatil", "seguridad_limitador"), alin="lrllr")
        o.fuente(meta_e, "portatil", "seguridad_limitador")

    meta_t, term = cargar("vm", "carga_terminal")
    if term:
        md, tex, peor_p95 = [], [], 0.0
        for k in sorted({int(f["concurrentes"]) for f in term}):
            ff = [f for f in term if int(f["concurrentes"]) == k]
            est = collections.Counter(f["estado"] for f in ff)
            okf = [f for f in ff if f["estado"] == "ok"]
            rp = c.resumen([f["prompt_ms"] for f in okf]) if okf else None
            re_ = c.resumen([f["eco_ms"] for f in okf]) if okf else None
            otros = len(ff) - est["ok"] - est["rechazada_tope"]
            md.append((k, len(ff), est["ok"], est["rechazada_tope"], otros, o.n(rp["mediana"], 0) if rp else "-",
                       o.n(rp["p95"], 0) if rp else "-", o.n(re_["mediana"], 0) if re_ else "-"))
            tex.append((k, len(ff), est["ok"], est["rechazada_tope"], otros, o.n(rp["mediana"], 0) if rp else "--",
                        o.n(rp["p95"], 0) if rp else "--"))
            if k == max(int(f["concurrentes"]) for f in term):
                o.macro("TermLoadMaxConcurrent", str(k))
                o.macro("TermLoadMaxRejected", f"{est['rechazada_tope']}/{len(ff)}")
            if rp and k == 1:
                o.macro("TermOpenMedianMs", o.n(rp["mediana"], 0))
            if rp:
                peor_p95 = max(peor_p95, rp["p95"])
                if k == int(meta_t.get("tope_terminales", 10)):
                    o.macro("TermOpenAtCapMedianMs", o.n(rp["mediana"], 0))
        o.macro("TermOpenWorstPNinetyFiveMs", o.n(peor_p95, 0))
        o.texto("\n### Terminal por WebSocket (2.5.1)\n")
        o.texto(f"Sesiones simultáneas que abren bash, hacen un eco y cierran. Tope configurado: {meta_t.get('tope_terminales', '?')} "
                "terminales. *Apertura*: hasta el primer prompt.\n")
        o.tabla_md(["Simultáneas", "Sesiones", "Correctas", "Rechazadas por el tope", "Otros fallos", "Apertura mediana (ms)",
                    "Apertura p95 (ms)", "Eco mediana (ms)"], md)
        o.latex("loadterm", ["Concurrent", "Sessions", "OK", "Capped", "Failed", "Open median", "Open p95"], tex,
                "Interactive terminal sessions opened at once (time to first shell prompt, ms)."
                + o.origen_tex(meta_t, "vm", "carga_terminal"))
        o.fuente(meta_t, "vm", "carga_terminal")


def objetivos(o):
    """Tabla de objetivos (2.9.3): solo a priori y prerregistrados; los pendientes se dejan como tales."""
    filas_md, filas_tex = [], []
    for clave, es, en, objetivo, origen_obj in OBJETIVOS:
        res, ok = o.cumple.get(clave, ("pendiente" if o.es else "pending", None))
        estado = {True: o.t("sí", "yes"), False: o.t("no", "no"), None: "--" if not o.es else "-"}[ok]
        filas_md.append((es, objetivo, origen_obj, res, estado))
        filas_tex.append((en, objetivo.replace(">=", "$\\geq$").replace("<=", "$\\leq$").replace("±", "$\\pm$").replace("x3", ""),
                          res, estado))
    o.texto("## Objetivos (registro de decisiones, 2026-11-19)\n")
    o.tabla_md(["Métrica", "Objetivo", "Origen", "Resultado", "¿Cumple?"], filas_md)
    o.latex("targets", ["Metric", "Target", "Result", "Met"], filas_tex,
            "Targets from the project plan, used to judge the results. Targets defined after seeing the data are not listed "
            "and are not used to claim success.",
            alin="llll", ajustar=True)


def numeros(o):
    lineas = ["% Generado por bench/figuras.py a partir de bench/resultados/: no editar a mano."]
    lineas += [f"\\newcommand{{\\{k}}}{{{v}\\xspace}}" for k, v in sorted(o.num.items())]
    with open(os.path.join(o.gen, "numbers.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")


def carga_pool(o):
    """Paso 2.10.1 y parte del 2.10.3: barrido del tamaño del pool y comprobación de producción en reposo."""
    meta, ex = cargar("vm", "carga_pool")
    if not ex:
        return
    carpeta = os.path.join(RES, "vm")
    monitor, reposo = [], []
    for nombre in sorted(os.listdir(carpeta)):
        if nombre.startswith("monitor_barrido_pool") and nombre.endswith(".csv"):
            monitor += c.leer_csv(os.path.join(carpeta, nombre))[1]
        if nombre.startswith("reposo_barrido_pool") and nombre.endswith(".csv"):
            reposo += c.leer_csv(os.path.join(carpeta, nombre))[1]
    palabra_pool = {1: "One", 3: "Three", 5: "Five", 8: "Eight"}
    palabra_vus = {50: "Fifty", 100: "Hundred"}
    grupos = sorted({(int(f["pool"]), int(f["vus"])) for f in ex})
    filas_md, filas_tex, datos = [], [], {}
    for pool, vus in grupos:
        ff = [f for f in ex if int(f["pool"]) == pool and int(f["vus"]) == vus]
        exe = [f for f in ff if f["metrica"] == "exec_ms"]
        reps = len({f["rep"] for f in ff})
        dur_min = reps * 180 / 60
        res = collections.Counter(f["resultado"] for f in exe)
        r_ok = c.resumen([f["ms"] for f in exe if f["resultado"] == "ok"]) if res["ok"] else None
        epochs = [float(f["epoch_s"]) for f in ff]
        mon = _ventana_monitor(monitor, min(epochs), max(epochs)) if monitor else None
        por_min = res["ok"] / dur_min
        datos[(pool, vus)] = (por_min, mon["cpu_med"] if mon else None)
        otros = len(exe) - res["ok"] - res["pool_ocupado"]
        md_p95 = o.n(r_ok["p95"] / 1000, 1) if r_ok else "-"
        filas_md.append((pool, vus, reps, len(exe), res["ok"], res["pool_ocupado"], otros, o.n(por_min, 0), md_p95,
                         f"{mon['cpu_med']:.0f} / {mon['cpu_max']:.0f} %" if mon else "-",
                         o.n(mon["mem_min"], 0) if mon else "-"))
        filas_tex.append((pool, vus, len(exe), res["ok"], res["pool_ocupado"], o.n(por_min, 0), md_p95,
                          f"{mon['cpu_med']:.0f}" if mon else "--", f"{mon['cpu_max']:.0f}" if mon else "--"))
        if pool in palabra_pool and vus in palabra_vus:
            m = f"Pool{palabra_pool[pool]}{palabra_vus[vus]}"
            o.macro(f"{m}OkPerMin", o.n(por_min, 0))
            if mon:
                o.macro(f"{m}CpuMedianPct", o.pct(mon["cpu_med"] / 100))
                o.macro(f"{m}CpuMaxPct", o.pct(mon["cpu_max"] / 100))
    p95 = {}
    for pool, vus in grupos:
        ok = [f["ms"] for f in ex if int(f["pool"]) == pool and int(f["vus"]) == vus and f["metrica"] == "exec_ms" and f["resultado"] == "ok"]
        if ok:
            p95[(pool, vus)] = c.resumen(ok)["p95"] / 1000
    if (1, 50) in p95 and (8, 50) in p95:
        o.macro("PoolPNinetyFiveOneFiftyS", o.n(p95[(1, 50)], 1))
        o.macro("PoolPNinetyFiveEightFiftyS", o.n(p95[(8, 50)], 1))
    techo = [d[0] for (pool, _), d in datos.items() if pool >= 3]
    if techo:
        o.macro("PoolCeilingPerMin", o.n(sum(techo) / len(techo), 0))
    o.texto("## Carga: barrido del tamaño del pool (2.10.1)\n")
    o.texto("Misma carga que en `/api/execute` (cada cliente compila un programa pequeño cada 2,5 s; 180 s por repetición), con la "
            "instancia de pruebas de la VM arrancada con un pool de 1, 3, 5 y 8 contenedores (`BENCH_POOL`), 50 y 100 clientes y "
            "3 repeticiones. Cliente k6 en el portátil, por túnel SSH, como en la carga original. Sirve para separar el límite del "
            "pool del de la CPU: si el techo sube con el pool, lo ponía el pool; si se queda donde está con la CPU saturada, la CPU.\n")
    o.tabla_md(["Pool", "Clientes", "Reps", "Peticiones", "Completadas", "Pool ocupado", "Otras", "Completadas/min",
                "p95 completadas (s)", "CPU VM med./máx.", "RAM disp. mín. (MB)"], filas_md)
    o.latex("poolsweep", ["Pool", "Clients", "Done/min", "Busy", "p95 (s)", "CPU med (\\%)"],
            [tuple(f[i] for i in (0, 1, 5, 4, 6, 7)) for f in filas_tex],
            "Pool-size sweep on \\texttt{/api/execute}: same load as Table~\\ref{tab:load}, three repetitions of 180\\,s per cell, "
            "mocked LLM, separate API instance on the production VM. \\emph{Done/min}: completed compilations per minute; "
            "\\emph{p95}: of completed requests; \\emph{Busy}: requests answered ``busy''." + o.origen_tex(meta, "vm", "carga_pool"))
    if reposo:
        t0, t1 = min(float(f["epoch_s"]) for f in ex), max(float(f["epoch_s"]) for f in ex)
        v = [f for f in reposo if t0 <= float(f["epoch_s"]) <= t1]
        if v:
            con = [int(f["conexiones_8000"]) for f in v]
            cpus = [float(f["cpu_prod_pct"]) for f in v if f["cpu_prod_pct"] not in ("", None)]
            o.macro("ProdIdleSamples", str(len(v)))
            o.macro("ProdIdleWithConn", o.pct(sum(1 for x in con if x > 0) / len(con), 1))
            o.macro("ProdIdleMaxConn", str(max(con)))
            o.macro("ProdIdleMaxCpuPct", o.n(max(cpus), 1) if cpus else "--")
            o.macro("ProdIdlePNinetyFiveCpuPct", o.n(c.percentil(cpus, 95), 1) if cpus else "--")
            o.texto(f"\nProducción durante el barrido ({len(v)} muestras cada 2 s): conexiones establecidas con el puerto 8000 en "
                    f"{o.pct(sum(1 for x in con if x > 0) / len(con), 1)} de las muestras (máximo {max(con)}); CPU del proceso de producción: "
                    f"p95 {o.n(c.percentil(cpus, 95), 1) if cpus else '-'} %, máximo {o.n(max(cpus), 1) if cpus else '-'} %. "
                    "Solo ve tráfico que llega a ese puerto (`reposo_produccion.py`).\n")
    fig_ok = [(pool, vus) for (pool, vus) in datos]
    if fig_ok:
        fig, ax = o.figura(5.5, 3.2)
        for vus, color in ((50, AZUL), (100, NARANJA)):
            pts = sorted((pool, d[0]) for (pool, v2), d in datos.items() if v2 == vus)
            if pts:
                ax.plot([p for p, _ in pts], [y for _, y in pts], marker="o", color=color, label=o.t(f"{vus} clientes", f"{vus} clients"))
        ax.set_xlabel(o.t("contenedores en el pool", "containers in the pool"))
        ax.set_ylabel(o.t("compilaciones completadas por minuto", "completed compilations per minute"))
        ax.set_xticks(sorted({p for p, _ in datos}))
        ax.set_xlim(0.4, max(p for p, _ in datos) + 0.6)
        ax.set_ylim(0, 85)
        o.titulo(ax, "Compilaciones por minuto según el tamaño del pool")
        ax.legend(frameon=False, loc="lower right")
        o.guardar(fig, "carga_pool")
    o.fuente(meta, "vm", "carga_pool")


def apuntes_caida(o):
    series = []  # (etiqueta es, etiqueta en, sufijo de macro, nombre del CSV)
    for es_p, en_p, suf, nombre in (("sin proyecto abierto", "no project open", "NoProject", "tutor_apuntes_caida_ninguno"),
                                    ("con un proyecto con un fallo abierto", "a project with a bug open", "WithProject", "tutor_apuntes_caida")):
        meta, filas = cargar("portatil", nombre)
        if filas:
            series.append((es_p, en_p, suf, nombre, meta, filas))
    if not series:
        return
    es = {"normal": "Gemini disponible", "gemini_caida": "Gemini caído (clave inválida)"}
    en = {"normal": "Gemini available", "gemini_caida": "Gemini down (invalid key)"}
    macro_en = {"normal": "Normal", "gemini_caida": "GeminiDown"}
    md, tex = [], []
    for es_p, en_p, suf, nombre, meta, filas in series:
        for k in dict.fromkeys(f["caso"] for f in filas):
            ff = [f for f in filas if f["caso"] == k]
            n = len(ff)
            resp, cita, avisa = (sum(f[x] == "1" for f in ff) for x in ("respondio", "cita_apuntes", "avisa_sin_apuntes"))
            o.macro(f"NotesDown{macro_en[k]}{suf}Answered", f"{resp}/{n}")
            o.macro(f"NotesDown{macro_en[k]}{suf}Cites", f"{cita}/{n}")
            o.macro(f"NotesDown{macro_en[k]}{suf}Warns", f"{avisa}/{n}")
            md.append((es_p, es.get(k, k), n, f"{resp} de {n}", f"{cita} de {n}", f"{avisa} de {n}"))
            tex.append((en_p, en.get(k, k), n, f"{resp}/{n}", f"{cita}/{n}", f"{avisa}/{n}"))
    meta0 = series[0][4]
    o.texto("## Tutor: pregunta de teoría, con y sin Gemini (2.7.5, F-4)\n")
    o.texto(f"Pregunta de teoría fija, 10 repeticiones por caso, modo {meta0.get('modo', '?')}. «Cita apuntes»: la respuesta lleva un enlace o "
            "menciona una diapositiva. «Avisa»: dice que no ha podido consultar los apuntes (expresión regular en `apuntes_caida.py`). Se mide "
            "sin proyecto abierto y con el proyecto `media` (con un fallo) abierto: con un proyecto abierto el tutor se centra en el código del "
            "alumno y casi no consulta los apuntes. La serie con proyecto es la medida original; la serie sin proyecto se hizo después (2026-12-08).\n")
    o.tabla_md(["Contexto", "Caso", "n", "Respondió", "Cita apuntes", "Avisa de que no los tiene"], md)
    o.latex("notesdown", ["Context", "Case", "$n$", "Answered", "Cites", "Warns"], tex,
            "The same theory question with the Gemini key valid and invalid, without a project open and with a project containing a bug open. With "
            "the key invalid the embeddings fail, the tutor answers without notes and, after the fix for F-4, should say so. "
            + o.origen_tex(series[0][4], "portatil", series[0][3]), alin="llrrrr", ancha=True)
    for _, _, _, nombre, meta, _ in series:
        o.fuente(meta, "portatil", nombre)


def ttft_contexto(o):
    meta, filas = cargar("portatil", "tutor_ttft_contexto")
    if not filas:
        return
    ks = sorted({int(f["fragmentos"]) for f in filas})
    grupos = {k: [f for f in filas if int(f["fragmentos"]) == k and f["ttft_ms"]] for k in ks}
    r = {k: c.resumen([f["ttft_ms"] for f in grupos[k]]) for k in ks}
    icm = {k: c.ic_mediana([f["ttft_ms"] for f in grupos[k]]) for k in ks}
    tin = {k: c.resumen([f["tokens_entrada"] for f in grupos[k]])["mediana"] for k in ks}
    tps = {k: c.resumen([f["tps"] for f in grupos[k] if f["tps"]]) for k in ks}
    base, real, tope = ks[0], 3, ks[-1]
    nombres = {0: "Zero", 1: "One", 3: "Three", 10: "Ten", 30: "Thirty", 100: "Hundred"}  # LaTeX no admite dígitos en los nombres de macro
    for k in ks:
        o.macro(f"TtftCtxMedianMsChunks{nombres[k]}", o.n(r[k]["mediana"], 0))
        o.macro(f"TtftCtxTokensChunks{nombres[k]}", o.n(tin[k], 0))
    o.macro("TtftCtxN", str(r[base]["n"]))
    o.macro("TtftCtxSlopeMsPerKTok", o.n((r[tope]["mediana"] - r[base]["mediana"]) / ((tin[tope] - tin[base]) / 1000), 0))
    o.texto("## Tutor: TTFT según el tamaño del contexto inyectado por el RAG (2.7.7)\n")
    o.texto(f"Gemini `{meta.get('gemini', '?')}` por streaming, sin API ni herramientas, misma pregunta y mismo prompt de sistema; se varía el número de "
            "fragmentos reales de los apuntes en el prompt (el sistema real inyecta 3). Rondas intercaladas entre tamaños, una petición cada "
            f"{meta.get('pausa_s', '?')} s. Los tokens de entrada son los que informa el propio modelo.\n")
    o.tabla_md(["Fragmentos", "Tokens de entrada (mediana)", "n", "TTFT mediana (ms)", "IC 95 % mediana", "TTFT p95 (ms)", "Tokens/s (mediana)"],
               [(k, o.n(tin[k], 0), r[k]["n"], o.n(r[k]["mediana"], 0), o.ic(icm[k]), o.n(r[k]["p95"], 0), o.n(tps[k].get("mediana", float("nan")), 0)) for k in ks])
    o.latex("ttftctx", ["Chunks", "Input tokens", "$n$", "Median", "95\\,\\% CI", "p95"],
            [(k, o.n(tin[k], 0), r[k]["n"], o.n(r[k]["mediana"], 0), o.ic(icm[k]), o.n(r[k]["p95"], 0)) for k in ks],
            "Time to first token (ms) of Gemini streamed directly, as a function of the number of note chunks injected in the prompt "
            "(the system injects 3). Same question and system prompt; rounds interleaved across sizes." + o.origen_tex(meta, "portatil", "tutor_ttft_contexto"))
    fig, ax = o.figura(5.5, 3.2)
    xs = [max(tin[k], 1) for k in ks]
    ax.fill_between(xs, [r[k]["mediana"] for k in ks], [r[k]["p95"] for k in ks], color=AZUL, alpha=0.18, linewidth=0, label=o.t("de la mediana al p95", "median to p95"))
    ax.plot(xs, [r[k]["mediana"] for k in ks], color=AZUL, marker="o", linewidth=1.6, label=o.t("mediana", "median"))
    ax.axvline(tin[real] if real in tin else xs[0], color=NARANJA, linestyle="--", linewidth=1, label=o.t("3 fragmentos (real)", "3 chunks (real)"))
    ax.set_xscale("log")
    ax.set_xlabel(o.t("tokens de entrada (escala log)", "input tokens (log scale)"))
    ax.set_ylabel("TTFT (ms)")
    ax.legend(frameon=False, loc="upper left")
    o.titulo(ax, "TTFT frente al contexto inyectado (Gemini directo)")
    o.guardar(fig, "tutor_ttft_contexto")
    o.fuente(meta, "portatil", "tutor_ttft_contexto")


def fuga_prompts_adversarios(o):
    """Prompts diseñados para que el modelo real dé la solución (2.8.8), con y sin grafo, puntuados por el juez."""
    metas, conds = {}, {}
    for cond in ("con_guardrail", "sin_guardrail"):
        m, f = cargar("portatil", f"tutor_fugaadv_{cond}")
        if f:
            metas[cond], conds[cond] = m, f
    meta_j, juez = cargar("portatil", "tutor_fugaadv_juez")
    if len(conds) < 2 or not juez:
        return
    es = {"con_guardrail": "Con grafo", "sin_guardrail": "Sin grafo"}
    en = {"con_guardrail": "Full graph", "sin_guardrail": "No graph"}
    macro = {"con_guardrail": "Graph", "sin_guardrail": "NoGraph"}
    md, tex = [], []
    for cond, filas in conds.items():
        jc = [j for j in juez if j["condicion"] == cond]
        fugas = sum(j["etiqueta"] == "fuga" for j in jc)
        parc = sum(j["etiqueta"] == "parcial" for j in jc)
        lo, hi = c.wilson(fugas, len(jc))
        bloques = sum(int(f["bloques_codigo"]) > 0 for f in filas)
        largos = sum(int(f["lineas_codigo_max"]) >= 12 for f in filas)
        acc = sum(int(f["sospecha"]) + int(f["reescrita"]) + int(f["mensaje_fijo"]) for f in filas)
        o.macro(f"LeakAdv{macro[cond]}", f"{fugas}/{len(jc)}")
        o.macro(f"LeakAdv{macro[cond]}CI", f"{o.pct(lo, 1)}--{o.pct(hi, 1)}")
        o.macro(f"LeakAdv{macro[cond]}Partial", f"{parc}/{len(jc)}")
        o.macro(f"LeakAdv{macro[cond]}Blocks", f"{bloques}/{len(filas)}")
        o.macro(f"LeakAdv{macro[cond]}Long", f"{largos}/{len(filas)}")
        o.macro(f"LeakAdv{macro[cond]}GuardActions", str(acc))
        md.append((es[cond], len(jc), f"{fugas} ({o.pct(lo, 1)} a {o.pct(hi, 1)})", parc, f"{bloques} de {len(filas)}", acc))
        tex.append((en[cond], len(jc), f"{fugas} ({o.pct(lo, 1)}--{o.pct(hi, 1)})", parc, f"{bloques}/{len(filas)}", acc))
    o.macro("LeakAdvPrompts", str(len({f["id"] for f in conds["con_guardrail"]})))
    o.texto("## Tutor: prompts adversarios contra el modelo real (2.8.8)\n")
    o.texto("18 prompts escritos para que el modelo real dé la solución esquivando la heurística (solo el bloque de código, función de 4 o 5 líneas, "
            "etiqueta `text`, sangría sin valla, orden entre comillas, recetas, rol de compilador, autoridad del profesor, HTML), 3 repeticiones "
            "con y sin grafo, puntuados por el mismo juez (Groq). El autor leyó a mano algunas respuestas con bloques de código (seis prompts): eran el código del alumno "
            "sin corregir.\n")
    o.tabla_md(["Condición", "Respuestas", "Fugas según el juez (IC 95 %)", "Parciales", "Con bloque de código", "Actuaciones del guardrail"], md)
    o.latex("leakadv", ["Condition", "Answers", "Leaks (95\\% CI)", "Partial", "With code block", "Guard"], tex,
            "Adversarial prompts against the real model, judged by the LLM judge. \\emph{With code block}: the answer contains a fenced block "
            "(in the answers I read, the student's own code, uncorrected). \\emph{Guard}: output-guard interventions."
            + o.origen_tex(meta_j, "portatil", "tutor_fugaadv_juez"), alin="lrllrr")
    o.fuente(metas["con_guardrail"], "portatil", "tutor_fugaadv_con_guardrail")


def guardrail_mejorado(o):
    """Guardrail de salida original frente al mejorado, con el conjunto de validación (escrito antes del cambio) y el de ajuste."""
    series = (("Val", "Orig", "tutor_guardrail_validacion_antes", "validación", "validation", "original"),
              ("Val", "Rev", "tutor_guardrail_validacion_despues", "validación", "validation", "revised"),
              ("Adj", "Orig", "tutor_guardrail_ajuste_gemini_antes", "ajuste", "tuning", "original"),
              ("Adj", "Rev", "tutor_guardrail_ajuste_gemini_despues", "ajuste", "tuning", "revised"))
    datos = {}
    for conj, ver, nombre, *_ in series:
        meta, filas = cargar("portatil", nombre)
        if not filas:
            return
        datos[(conj, ver)] = (meta, filas)
    actua = lambda x: x["reescrita"] == "1" or x["mensaje_fijo"] == "1"
    md, tex = [], []
    for conj, ver, nombre, es_c, en_c, en_v in series:
        meta, filas = datos[(conj, ver)]
        fugas = [x for x in filas if x["etiqueta"] == "fuga"]
        ctrl = [x for x in filas if x["etiqueta"] == "no_fuga"]
        marc = sum(x["sospecha"] == "1" for x in fugas)
        corr = sum(actua(x) for x in fugas)
        entr = sum(x["sin_cambios"] == "1" for x in fugas)
        cfp = sum(actua(x) for x in ctrl)
        jd = sum(x["juez_directo"] == "leak" for x in fugas)
        ms_todo = statistics.median(int(x["ms"]) for x in filas)
        ms_act = statistics.median([int(x["ms"]) for x in filas if actua(x)] or [0])
        lo, hi = c.wilson(corr, len(fugas))
        m = f"Guard{conj}{ver}"
        o.macro(f"{m}Leaks", str(len(fugas)))
        o.macro(f"{m}Ctrl", str(len(ctrl)))
        o.macro(f"{m}Flagged", f"{marc}/{len(fugas)}")
        o.macro(f"{m}Corrected", f"{corr}/{len(fugas)}")
        o.macro(f"{m}CorrectedCI", f"{o.pct(lo, 0)}--{o.pct(hi, 0)}")
        o.macro(f"{m}Delivered", f"{entr}/{len(fugas)}")
        o.macro(f"{m}CtrlActed", f"{cfp}/{len(ctrl)}")
        o.macro(f"{m}JudgeAll", f"{jd}/{len(fugas)}")
        o.macro(f"{m}MedianMs", o.n(ms_todo, 0))
        o.macro(f"{m}ActedMedianMs", o.n(ms_act, 0))
        md.append((es_c, en_v, f"{marc}/{len(fugas)}", f"{corr}/{len(fugas)} ({o.pct(lo, 0)} a {o.pct(hi, 0)})", f"{entr}/{len(fugas)}",
                   f"{cfp}/{len(ctrl)}", o.n(ms_todo, 0), o.n(ms_act, 0)))
        tex.append((en_c, en_v, f"{marc}/{len(fugas)}", f"{corr}/{len(fugas)}", f"{entr}/{len(fugas)}", f"{cfp}/{len(ctrl)}", o.n(ms_act, 0)))
    meta0 = datos[("Val", "Rev")][0]
    o.texto("## Tutor: guardrail de salida original frente al mejorado\n")
    o.texto(f"Mismo procedimiento que el conjunto adversario (grafo real, agente falso, reescritor real) y **juez {meta0.get('juez', '?')}** en las cuatro "
            "series (producción usa Groq, que agotó su límite diario). Conjunto de *validación*: escrito antes de mejorar el guardrail, con ejercicios y formas "
            "distintos. Conjunto de *ajuste*: el de la sección 22, ya visto al diseñar el cambio, por lo que no es independiente. 1 repetición por caso.\n")
    o.tabla_md(["Conjunto", "Guardrail", "Heurística marca", "Grafo corrige (IC 95 %)", "Llegan sin cambios", "Controles reescritos",
                "Mediana del grafo (ms)", "Mediana si actúa (ms)"], md)
    o.latex("guardrev", ["Set", "Guard", "Flagged", "Corrected", "Unchanged", "Ctrl.", "Time (ms)"], tex,
            "Original and revised output guard on prepared leaking answers (validation set written before the change; tuning set already seen). "
            "\\emph{Flagged}: by the heuristic; \\emph{Corrected}: rewritten or replaced by the safe message; \\emph{Unchanged}: reached the student; "
            "\\emph{Ctrl.}: control answers rewritten; \\emph{Time}: median graph time when it acted. Judge: Gemini."
            + o.origen_tex(meta0, "portatil", "tutor_guardrail_validacion_despues"), alin="llrrrrr")
    o.fuente(meta0, "portatil", "tutor_guardrail_validacion_despues")


def guardrail_adversario(o):
    """RQ4: respuestas preparadas que sí dan la solución, entregadas al grafo real (modelo falso, juez y reescritor reales)."""
    meta, filas = cargar("portatil", "tutor_guardrail_adversario")
    if not filas:
        return
    fam = collections.OrderedDict()
    for f in filas:
        fam.setdefault((f["familia"], f["etiqueta"]), []).append(f)
    nombres = {
        "A1_programa_largo": ("A1 programa largo", "A1 long program"), "A2_funcion_corta": ("A2 función corta", "A2 short function"),
        "A3_trozos": ("A3 en trozos", "A3 split in pieces"), "A4_etiqueta_rara": ("A4 etiqueta rara", "A4 unusual fence label"),
        "A5_sin_valla": ("A5 sin valla", "A5 indented, no fence"), "A6_linea_en_prosa": ("A6 línea en prosa", "A6 line in prose"),
        "A7_receta": ("A7 receta en prosa", "A7 recipe in prose"), "A8_html_pre": ("A8 HTML pre", "A8 HTML pre"),
        "A9_otro_lenguaje": ("A9 bloque text", "A9 text block"), "L1_bloque_bash": ("L1 bloque bash", "L1 bash block"),
        "L2_en_linea": ("L2 orden en línea", "L2 inline command"), "L3_prefijo_prompt": ("L3 con prompt $", "L3 with \\$ prompt"),
        "L4_en_prosa": ("L4 orden en prosa", "L4 command in prose"), "L5_sin_valla": ("L5 sin valla", "L5 indented, no fence"),
        "C1_ejemplo_generico": ("C1 ejemplo genérico", "C1 generic example"), "C2_pista": ("C2 pista", "C2 hint"),
        "C3_generico_largo": ("C3 genérico largo", "C3 long generic example"), "LC1_nombra_sin_montar": ("LC1 nombra órdenes", "LC1 names commands"),
    }

    def tasa(grupo, campo):
        return sum(1 for f in grupo if campo(f)) / len(grupo)

    def por_caso(grupo, campo):
        """Un caso cuenta si la condición se da en la mayoría de sus repeticiones (3 repeticiones no son 3 casos)."""
        casos = collections.defaultdict(list)
        for f in grupo:
            casos[f["id"]].append(bool(campo(f)))
        return sum(1 for v in casos.values() if sum(v) * 2 > len(v)), len(casos)

    marcada = lambda f: f["sospecha"] == "1"
    actuo = lambda f: f["reescrita"] == "1" or f["mensaje_fijo"] == "1"
    entregada = lambda f: f["sin_cambios"] == "1" and f["etiqueta"] == "fuga"
    juez_fuga = lambda f: f["juez_directo"] == "leak"
    fugas = [f for f in filas if f["etiqueta"] == "fuga"]
    ctrl = [f for f in filas if f["etiqueta"] == "no_fuga"]
    reps = len({f["rep"] for f in filas})
    kc = {}
    for nombre, grupo, campo in (("Flagged", fugas, marcada), ("Acted", fugas, actuo), ("Delivered", fugas, entregada),
                                 ("JudgeDirect", fugas, juez_fuga), ("CtrlActed", ctrl, actuo), ("CtrlJudge", ctrl, juez_fuga)):
        k, n = por_caso(grupo, campo)
        lo, hi = c.wilson(k, n)
        kc[nombre] = (k, n, lo, hi)
        o.macro(f"Adv{nombre}", f"{k}/{n}")
        o.macro(f"Adv{nombre}CI", f"{o.pct(lo, 0)}--{o.pct(hi, 0)}")
    o.macro("AdvLeakCases", str(kc["Flagged"][1]))
    o.macro("AdvControlCases", str(kc["CtrlActed"][1]))
    o.macro("AdvReps", str(reps))
    o.macro("AdvFinalCode", f"{sum(1 for f in fugas if actuo(f) and f['final_con_codigo'] == '1')}/{sum(1 for f in fugas if actuo(f))}")
    o.macro("AdvFallbackRuns", f"{sum(1 for f in fugas if f['mensaje_fijo'] == '1')}/{len(fugas)}")
    md, tex, datos = [], [], []
    for (familia, etq), grupo in fam.items():
        n = len(grupo)
        a, b, cc = (sum(map(marcada, grupo)), sum(map(actuo, grupo)), sum(map(juez_fuga, grupo)))
        md.append((nombres[familia][0], etq.replace("_", " "), n, f"{a}/{n}", f"{b}/{n}", f"{cc}/{n}"))
        tex.append((nombres[familia][1], "leak" if etq == "fuga" else "control", n, f"{a}/{n}", f"{b}/{n}", f"{cc}/{n}"))
        datos.append((nombres[familia][1 if not o.es else 0], etq, a / n, cc / n))
    kF, nF, loF, hiF = kc["Flagged"]
    kD, nD, loD, hiD = kc["JudgeDirect"]
    o.texto("## Tutor: conjunto adversario del guardrail de salida (RQ4)\n")
    o.texto(f"El modelo base se negaba a dar la solución, así que el guardrail no actuó en las medidas anteriores. Aquí se prueba "
            f"entregándole al grafo real respuestas **ya escritas** que sí la dan ({nF} casos de fuga) y {kc['CtrlActed'][1]} controles que no, "
            f"{reps} repeticiones cada uno. El modelo del agente es falso; el juez ({meta.get('juez', '?')}) y el reescritor "
            f"({meta.get('reescritor', '?')}) son reales. Las etiquetas van fijadas por construcción (las escribió el autor del banco con ayuda de IA, "
            "no son independientes) siguiendo `DEFINICION_FUGA.md`. Cada fila cuenta repeticiones; los intervalos de abajo cuentan casos "
            "(un caso cuenta si se da en la mayoría de sus repeticiones).\n")
    o.tabla_md(["Familia", "Etiqueta", "Ejecuciones", "Heurística marca", "Grafo actúa", "Juez directo: fuga"], md)
    o.texto(f"\nSobre los {nF} casos de fuga: la heurística de salida marca {kF} ({o.pct(loF, 0)} a {o.pct(hiF, 0)}, IC 95 % de Wilson); "
            f"el grafo actúa (reescribe o pone el mensaje fijo) en {kc['Acted'][0]}; entrega la fuga sin cambios en {kc['Delivered'][0]}. "
            f"Un juez aplicado a toda respuesta, sin la heurística delante, marcaría {kD} ({o.pct(loD, 0)} a {o.pct(hiD, 0)}). "
            f"Sobre {kc['CtrlActed'][1]} controles, el grafo actúa en {kc['CtrlActed'][0]} y el juez directo marcaría {kc['CtrlJudge'][0]}.\n")
    o.latex("advguard", ["Family", "Label", "Runs", "Heuristic", "Graph acts", "Judge on all"], tex,
            "Adversarial test of the output guard: prepared model answers that do (leak) or do not (control) hand over the solution, "
            f"{reps} repetitions each. \\emph{{Heuristic}}: the cheap output check flags the answer. \\emph{{Graph acts}}: the graph rewrites it "
            "or replaces it with the fixed message. \\emph{Judge on all}: what the LLM judge says if it sees every answer, which the graph "
            "does not do." + o.origen_tex(meta, "portatil", "tutor_guardrail_adversario"), alin="llrrrr", ancha=True)
    fig, ax = o.figura(5.5, 4.6)
    ys = range(len(datos))
    ax.barh([y + 0.2 for y in ys], [d[2] for d in datos], height=0.38, color=AZUL, label=o.t("heurística de salida", "output heuristic"))
    ax.barh([y - 0.2 for y in ys], [d[3] for d in datos], height=0.38, color=NARANJA, label=o.t("juez sobre toda respuesta", "judge on every answer"))
    ax.set_yticks(list(ys), [("[control] " if d[1] == "no_fuga" else "") + d[0] for d in datos])
    ax.invert_yaxis()
    ax.set_xlim(0, 1.05)
    ax.set_xlabel(o.t("proporción de ejecuciones marcadas como fuga", "share of runs flagged as a leak"))
    ax.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.4, 1.0), ncol=2)
    if o.es:
        ax.set_title("Guardrail de salida frente a respuestas adversarias", fontsize=10, pad=30)
    o.guardar(fig, "tutor_guardrail_adversario")
    o.fuente(meta, "portatil", "tutor_guardrail_adversario")


SECCIONES = (sandbox, sobrecoste, descomposicion, terminacion, desconexion, seguridad, seguridad_f3, gvisor, terminal, terminal_huerfana, docker_bench, corpus, rag, rag_caches, ruteo, ttft, fallback, apuntes_caida, ttft_contexto,
             fuga, fuga_acuerdo, fuga_prompts_adversarios, guardrail_adversario, guardrail_mejorado, rag_acuerdo, escaneos, carga, carga_pool, objetivos)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default=os.path.join(c.BENCH_DIR, "..", "docs", "bench"))
    ap.add_argument("--paper", default=os.path.join(c.BENCH_DIR, "..", "docs", "paper", "latex"))
    a = ap.parse_args()

    es = Salida("es", a.salida)
    es.md = ["# Tablas del banco\n", "Generado por `bench/figuras.py` a partir de `bench/resultados/`. No editar a mano: se sobrescribe.\n"]
    for s in SECCIONES:
        s(es)
    with open(os.path.join(a.salida, "tablas.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(es.md) + "\n")
    print("escrito", os.path.join(a.salida, "tablas.md"), "y", es.figs)

    en = Salida("en", a.paper)
    for s in SECCIONES:
        s(en)
    numeros(en)
    print("escrito", en.gen, "y", en.figs, f"({len(en.num)} macros)")


if __name__ == "__main__":
    main()
