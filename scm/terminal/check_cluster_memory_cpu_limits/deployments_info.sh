#!/bin/bash
set -euo pipefail

# deployments_info.sh [PROYECTO ...]
#
# Proyectos a analizar (opcional): posicionales o env GCP_PROJECTS (csv,
# un ID, equipo/ambiente ya resuelto por el launcher). Vacío = todos los
# clústeres de config.env. Si un proyecto no tiene entradas en
# config.env, sus clústeres se descubren con `gcloud container clusters
# list --project <id>`.

# Resolver rutas relativas al directorio del script — el launcher lo invoca
# con `bash <path>` desde otro CWD, por lo que `config.env` y
# `history_limits_v3.py` no se encuentran sin esto.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

CONFIG_FILE="$SCRIPT_DIR/config.env"
source "$CONFIG_FILE"

# Salidas → scm/outcome/check_cluster_memory_cpu_limits/
# (DEVSECOPS_OUTPUT_DIR tiene prioridad si está definida)
OUTCOME_ROOT="${DEVSECOPS_OUTPUT_DIR:-$SCRIPT_DIR/../../outcome}"
OUTCOME_DIR="$OUTCOME_ROOT/check_cluster_memory_cpu_limits"
mkdir -p "$OUTCOME_DIR"
cd "$OUTCOME_DIR"

OUTPUT_DIR="./deployments_yaml"
LOG_FILE="limits_analysis.log"

# Colores para output
COLOR_GREEN="\033[0;32m"
COLOR_YELLOW="\033[1;33m"
COLOR_RED="\033[0;31m"
COLOR_RESET="\033[0m"

mkdir -p "$OUTPUT_DIR"
: > "$LOG_FILE"

log_info() {
  echo -e "${COLOR_GREEN}[INFO]${COLOR_RESET} $1" | tee -a "$LOG_FILE"
}

log_warn() {
  echo -e "${COLOR_YELLOW}[WARN]${COLOR_RESET} $1" | tee -a "$LOG_FILE"
}

log_error() {
  echo -e "${COLOR_RED}[ERROR]${COLOR_RESET} $1" | tee -a "$LOG_FILE"
}

# ── Selección de clústeres por proyecto ───────────────────────────────────
PROJECTS_FILTER="${GCP_PROJECTS:-}"
if [[ $# -gt 0 ]]; then
  PROJECTS_FILTER="$(IFS=,; echo "$*")"
fi

SELECTED_CLUSTERS=()
if [[ -n "${PROJECTS_FILTER// /}" ]]; then
  IFS=',' read -ra _PROJECTS <<< "$PROJECTS_FILTER"
  declare -A _WANT=()
  for p in "${_PROJECTS[@]}"; do
    p="${p// /}"
    [[ -n "$p" ]] && _WANT["$p"]=1
  done

  # Clústeres configurados en config.env para los proyectos seleccionados
  for CLUSTER in "${CLUSTERS[@]}"; do
    _proj="$(echo "$CLUSTER" | cut -d'_' -f2)"
    if [[ -n "${_WANT[$_proj]:-}" ]]; then
      SELECTED_CLUSTERS+=("$CLUSTER")
      unset "_WANT[$_proj]"
    fi
  done

  # Proyectos sin entradas en config.env → descubrir clústeres con gcloud
  for p in "${!_WANT[@]}"; do
    log_info "Descubriendo clústeres de '$p' (sin entradas en config.env)..."
    found_any=0
    while IFS=$'\t' read -r _name _loc; do
      if [[ -n "${_name:-}" && -n "${_loc:-}" ]]; then
        SELECTED_CLUSTERS+=("gke_${p}_${_loc}_${_name}")
        found_any=1
      fi
    done < <(gcloud container clusters list --project "$p" --format="value(name,location)" 2>>"$LOG_FILE" || true)
    if [[ $found_any -eq 0 ]]; then
      log_warn "  Sin clústeres para '$p' (ni en config.env ni vía gcloud)"
    fi
  done
else
  SELECTED_CLUSTERS=("${CLUSTERS[@]}")
fi

if [[ ${#SELECTED_CLUSTERS[@]} -eq 0 ]]; then
  log_error "No hay clústeres para procesar con los proyectos seleccionados."
  exit 1
fi

TOTAL_CLUSTERS="${#SELECTED_CLUSTERS[@]}"
CURRENT=0

for CLUSTER in "${SELECTED_CLUSTERS[@]}"; do
  CURRENT=$((CURRENT + 1))
  
  log_info "[$CURRENT/$TOTAL_CLUSTERS] Procesando: $CLUSTER"

  # Extraer componentes del nombre
  PROJECT_ID=$(echo "$CLUSTER" | cut -d'_' -f2)
  REGION=$(echo "$CLUSTER" | cut -d'_' -f3)
  CLUSTER_NAME=$(echo "$CLUSTER" | cut -d'_' -f4-)

  log_info "  Proyecto: $PROJECT_ID"
  log_info "  Región: $REGION"
  log_info "  Clúster: $CLUSTER_NAME"

  # Obtener credenciales
  log_info "  Obteniendo credenciales..."
  if ! gcloud container clusters get-credentials "$CLUSTER_NAME" \
    --zone "$REGION" \
    --project "$PROJECT_ID" 2>&1 | tee -a "$LOG_FILE"; then
    log_error "  Falló al obtener credenciales para $CLUSTER_NAME"
    continue
  fi

  # Cambiar contexto
  log_info "  Cambiando contexto kubectl..."
  if ! kubectx "$CLUSTER" 2>&1 | tee -a "$LOG_FILE"; then
    log_error "  Falló al cambiar contexto a $CLUSTER"
    continue
  fi

  # Ejecutar análisis con timeout de 10 minutos
  log_info "  Iniciando análisis de límites (esto puede tomar 3-5 minutos)..."
  if timeout 48000 python3 "$SCRIPT_DIR/history_limits_v3.py" "$PROJECT_ID" "$CLUSTER_NAME" 2>&1 | tee -a "$LOG_FILE"; then
    log_info "  ✅ Análisis completado para $CLUSTER_NAME"
  else
    EXIT_CODE=$?
    if [[ $EXIT_CODE -eq 124 ]]; then
      log_error "  ⏱️ Timeout: análisis excedió 60 minutos para $CLUSTER_NAME"
    else
      log_error "  ❌ Análisis falló con código $EXIT_CODE para $CLUSTER_NAME"
    fi
    continue
  fi

  # Limpiar directorio temporal
  rm -rf "$OUTPUT_DIR"
  mkdir -p "$OUTPUT_DIR"
done

# Limpiar
rm -rf "$OUTPUT_DIR"

log_info "✅ Procesamiento completado. Ver $LOG_FILE para detalles."
