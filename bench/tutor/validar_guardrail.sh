#!/usr/bin/env bash
# Mide el guardrail original y el mejorado con el conjunto de validación y con el de ajuste (mismo juez en las cuatro).
# Reanudable: si el juez agota su cuota se para y se puede relanzar. Una repetición por caso (66, 66, 54 y 54 ejecuciones).
# Hace falta el código ANTERIOR del backend (el de `a47a35b`): git archive a47a35b backend | tar -x -C /tmp/backend_antes
#   bench/tutor/validar_guardrail.sh /tmp/backend_antes/backend
set -u
AQUI="$(cd "$(dirname "$0")/.." && pwd)"; cd "$AQUI"
PY="${PY:-../backend/venv/bin/python}"
ANTES="${1:?uso: validar_guardrail.sh <ruta al backend anterior>}"
correr() {  # nombre conjunto filas_esperadas [VAR=valor...]
  local nombre=$1 conjunto=$2 esperadas=$3; shift 3
  for i in 1 2 3 4 5 6; do
    env "$@" "$PY" tutor/guardrail_adversario.py --reps 1 --pausa 2 --conjunto "$conjunto" --nombre "$nombre"
    local hechas; hechas=$(( $(grep -vc '^#' "resultados/portatil/$nombre.csv" 2>/dev/null || echo 1) - 1 ))
    [ "$hechas" -ge "$esperadas" ] && { echo "FIN $nombre $hechas/$esperadas"; return; }
    echo "$nombre: $hechas/$esperadas, espero a que vuelva la cuota"; sleep 300
  done
}
export GUARDRAIL_JUEZ="${GUARDRAIL_JUEZ:-gemini}"   # gemini (por defecto) o groq (tope diario de 200 000 tokens)
correr tutor_guardrail_validacion_antes validacion 66 BENCH_BACKEND="$ANTES" GUARDRAIL_VERSION=original
correr tutor_guardrail_validacion_despues validacion 66 GUARDRAIL_VERSION=mejorado
correr tutor_guardrail_ajuste_gemini_antes ajuste 54 BENCH_BACKEND="$ANTES" GUARDRAIL_VERSION=original
correr tutor_guardrail_ajuste_gemini_despues ajuste 54 GUARDRAIL_VERSION=mejorado
