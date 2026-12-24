# Azure DevOps Tools — SCM Toolbox

**48 herramientas Python** para auditoría, análisis y gestión de pipelines, políticas de ramas y pull requests en **Azure DevOps**. Incluye **Pipeline Updater Template (Tool 41)** y **Pipeline Rollback** con 3 métodos de restauración. Todas las herramientas usan la API REST de AzDO v7.2 con autenticación por PAT y ofrecen salida enriquecida en consola (Rich). **Todas generan siempre JSON + HTML en `outcome/`** (ver [Salida por defecto](#salida-por-defecto-json--html)); formatos extra vía `--output` en CLI directa.

---

## Contenido del directorio

```
devsecops-toolbox/scm/azdo/
├── tools.py                       # Launcher interactivo unificado (48 herramientas)
├── azdo_pr_master_checker.py      # Herramienta 1 — PRs hacia master + validación CD
├── azdo_pr_pipeline_analyzer.py   # Herramienta 1b — Análisis PRs multi-rama + CD + releases
├── azdo_pr_abandoner.py           # Opción 53 — Abandonar PRs por IDs (csv)
├── azdo_secret_yaml_manager.py    # Opción 54 — Secret.yaml Manager (crea/valida secret.yaml en properties)
├── azdo_branches_to_delete.py     # Opción 55 — JSON branches_to_delete (rama → commit_id)
├── azdo_release_branch_cleanup.py # Opción 59 — Retención de ramas release/release-* (keep N, borra antiguas)
├── azdo_branch_policy_checker.py  # Herramienta 2 — Auditoría de políticas de ramas
├── azdo_release_cd_health.py      # Herramienta 3 — Score de salud de Release Pipelines
├── azdo_pipeline_drift.py         # Herramienta 4 — Detección de drift en pipelines CD
├── azdo_release_deep_dive.py      # Herramienta 5 — Deep-dive por Release Definition ID
├── azdo_task_validator.py         # Herramienta 6 — Validación DevSecOps de releases
├── azdo_scan_pipeline_logs.py     # Herramienta 7 — Scanner de logs de pipelines CI
├── azdo_scan_repos_vulnerabilities.py # Herramienta 8 — Scanner de dependencias vulnerables
├── cicd_inventory.py              # Herramienta 9 — Inventario completo repos ↔ CI ↔ CD
├── azdo_repo_properties_branch_diff.py # Herramienta 19 — Diff de configuración entre ramas
├── azdo_repo_branch_diff.py           # Herramienta 20 — Informe ejecutivo de impacto de cambios
├── rollback-pipeline.py                # Herramienta 22 — Pipeline Rollback v1.2.0
├── requirements.txt               # Dependencias Python compartidas
└── outcome/                       # Carpeta autogenerada con los reportes exportados
```

---

## Requisitos previos

| Requisito | Versión mínima |
|---|---|
| Python | 3.11+ |
| pip | cualquiera |

> El launcher `tools.py` crea y gestiona automáticamente un **entorno virtual** `.venv` e instala las dependencias. No es necesario instalarlas manualmente si usas el launcher.

### Instalación manual (sin launcher)

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

### Dependencias (`requirements.txt`)

| Paquete | Versión mínima | Uso |
|---|---|---|
| `requests` | 2.31.0 | Llamadas a la API REST de AzDO |
| `rich` | 13.7.0 | Tablas y salida enriquecida en consola |
| `pandas` | 2.1.0 | Exportación a CSV y Excel |
| `openpyxl` | 3.1.2 | Escritura de archivos `.xlsx` |
| `matplotlib` | 3.8.0 | Diagramas de stages en Excel |

---

## Configuración

> **✅ Configuración Consolidada (v1.6.10)**: Todos los scripts ahora usan `scm/config.json` como única fuente de configuración.

### 1. Crear `config.json` en la raíz de scm/

```bash
# Navegar a la raíz de scm/
cd ..

# Copiar template
cp config.json.template config.json
```

Edita `scm/config.json` con tus valores reales. **Este archivo está en `.gitignore` y nunca se sube al repositorio.**

### 2. Estructura de `scm/config.json`

```json
{
  "azdo": {
    "enabled": true,
    "organization_url": "https://dev.azure.com/<TU_ORGANIZACION>",
    "organization": "<TU_ORGANIZACION>",
    "project": "<TU_PROYECTO>",
    "projects": ["<TU_PROYECTO>", "<PROYECTO_ADICIONAL>"],
    "pat": "<TU_PAT_TOKEN>",
    
    "pat_permissions": {
      "pipeline_updater": ["Release (Read & Write)"],
      "pipeline_rollback": ["Release (Read & Write)"]
    },
    
    "defaults": {
      "timezone": "America/Mazatlan",
      "threads": 8,
      "output_format": "csv",
      "debug": false
    },
    
    "tools": {
      "pr_master_checker": { "target_branch": "master", "pr_status": "all" },
      "pipeline_updater": {
        "definition_id": 9999999,
        "branch_config": "config-cadenaSuministro"
      }
    }
  }
}
```

> **`projects` (multi-proyecto):** `project` sigue siendo el default. Si `projects`
> tiene más de un proyecto, el launcher muestra un selector numerado al ejecutar
> cualquier herramienta (Enter = default, número = selección, texto libre = nombre
> no listado). Además se exporta `AZDO_PROJECTS` (CSV) a los subprocesos.
> `cicd_inventory.py` usa `azdo.projects` como default de `--project`.
> Requisito: todos los proyectos deben estar en la **misma organización** y el PAT
> debe tener acceso a ellos.

### 3. Permisos del PAT por herramienta

| Herramienta | Permisos requeridos |
|---|---|
| `azdo_pr_master_checker` | `Code (Read)` · `Release (Read)` |
| `azdo_pr_pipeline_analyzer` | `Code (Read)` · `Release (Read)` |
| `azdo_branch_policy_checker` | `Code (Read)` · `Project and Team (Read)` |
| `azdo_release_cd_health` | `Release (Read)` |
| `azdo_pipeline_drift` | `Release (Read)` |
| `azdo_task_validator` | `Release (Read, Write)` · `Build (Read)` · `Variable Groups (Read)` · `Code (Read)` |
| `scan_pipeline_logs` | `Build (Read)` |
| `scan_repos_vulnerabilities` | `Code (Read)` |
| `azdo_release_branch_cleanup` | `Code (Read & Write)` |

> Un PAT con `Code (Read)` + `Release (Read, Write)` + `Build (Read)` + `Variable Groups (Read)` + `Project and Team (Read)` cubre **todas** las herramientas.

---

## Launcher interactivo — `tools.py`

Punto de entrada unificado. Gestiona el venv, instala dependencias y lanza cualquier herramienta de forma interactiva.

```bash
python tools.py
```

### Menú principal

```
╔══════════════════════════════════════════════════╗
║        🔷  Azure DevOps Tools  🔷               ║
║   v1.0.0  |  by Harold Adrian                    ║
╚══════════════════════════════════════════════════╝
  📄 config.json:  PAT: ✅ Configurado  |  Org: https://dev.azure.com/...

  #   Grupo                  Herramienta               Descripción
  1   📬 Pull Requests        PR Master Checker         Lista PRs hacia master...
  2   🔒 Políticas de Rama    Branch Policy Checker     Audita políticas de rama...
  3   🚀 Release Pipelines    Release CD Health         Score de salud de Release...
  4   🔍 Drift Analysis       Pipeline Drift Analyzer   Detecta drift en pipelines...
  5   🚀 Release Pipelines    Release Deep Dive         Análisis profundo por ID...
  6   ✅ Validación           Task Validator            Validación DevSecOps de releases
  7   🛡️ Seguridad            Pipeline Logs Scanner     Escanea logs buscando vulnerabilidades
  8   🛡️ Seguridad            Repo Vulnerabilities      Escanea package.json en repos
  A   ⚙️  Sistema              Ejecutar Todos            Ejecuta las herramientas 1-4
  Q   ⚙️  Sistema              Salir
```

> **Nota:** el ejemplo muestra una vista abreviada; el menú real lista las **47 herramientas** agrupadas por categoría (ver [índice completo](#índice-de-herramientas)).

**Comportamiento:**
- Si `config.json` existe, los valores de PAT / org / proyecto se usan como defaults (solo presionas Enter).
- La opción **A** ejecuta las herramientas 1-4 secuencialmente (no incluye la 5 por requerir un ID específico).
- El venv se crea en `.venv/` y las dependencias se instalan una sola vez (marcador en `.venv/.installed_requirements`).

---

## Salida por defecto: JSON + HTML

**Todas las herramientas generan automáticamente, al finalizar, dos archivos en `outcome/`** sin necesidad de flags:

```
outcome/
├── <tool>_<AAAAMMDD_HHMMSS>.json   # payload: metadata + summary + data
└── <tool>_<AAAAMMDD_HHMMSS>.html   # reporte tabla tema oscuro, auto-contenido, con filtro
```

- Implementado por `azdo_default_export.py` (`write_default_reports`), usado por cada script.
- El directorio se resuelve igual que el resto del toolbox: `DEVSECOPS_OUTPUT_DIR` → `config.json` `global.output_dir` → `scm/outcome/`.
- El launcher `tools.py` **ya no pregunta por formato de exportación** (JSON+HTML siempre se generan). Los formatos extra (`csv`/`excel`) siguen disponibles solo por CLI directa con `--output` en las herramientas que los soportan.
- Las herramientas de acción (rollback, restore, backup, clone, updater, template) exportan el resumen/resultado de la operación; las de consulta exportan el dataset completo mostrado en consola.
- `write_default_reports(..., excel=True)` genera además `.xlsx` (requiere `pandas`+`openpyxl`) — usado por la opción 48.

---

## Herramientas

### Índice de herramientas

| # | Grupo | Herramienta | Script |
|---|-------|-------------|--------|
| 1 | 📬 Pull Requests | PR Master Checker | `azdo_pr_master_checker.py` |
| 1b | 📬 Pull Requests | PR Pipeline Analyzer | `azdo_pr_pipeline_analyzer.py` |
| 1c | 📬 Pull Requests | PR Abandoner | `azdo_pr_abandoner.py` |
| 2 | 🔒 Políticas | Branch Policy Checker | `azdo_branch_policy_checker.py` |
| 2b | 🔒 Políticas | Branch Lock Checker | `azdo_branch_lock_checker.py` |
| 3 | 🚀 Releases & CD | Release CD Health | `azdo_release_cd_health.py` |
| 4 | 🌪️ Drift | Pipeline Drift Analyzer | `azdo_pipeline_drift.py` |
| 5 | 🚀 Releases & CD | Release Deep Dive | `azdo_release_deep_dive.py` |
| 6 | ✅ Validación | Task Validator | `azdo_task_validator.py` |
| 7 | 🛡️ Seguridad | Pipeline Logs Scanner | `azdo_scan_pipeline_logs.py` |
| 8 | 🛡️ Seguridad | Repo Vulnerabilities Scanner | `azdo_scan_repos_vulnerabilities.py` |
| 9 | 📋 Inventario | CICD Inventory | `cicd_inventory.py` |
| 10 | 📋 Inventario | GKE Pipelines Inventory | `cicd_inventory_gke_pipelines.py` |
| 11 | 📋 Inventario | Pending Approvals | `cicd_inventory_pending_approvals.py` |
| 12 | 📋 Inventario | Branches Created | `cicd_inventory_branches_created.py` |
| 13 | 📋 Inventario | Hotfix Branches Inventory | `cicd_inventory_hotfix_branches.py` |
| 14 | 📋 Inventario | CI Detailed Inventory | `cicd_inventory_ci_detailed.py` |
| 15 | 📋 Inventario | CD Detailed Inventory | `cicd_inventory_cd_detailed.py` |
| 16 | 📊 Health Score | Pipeline Health Score | `cicd_inventory_health_score.py` |
| 17 | 📊 Health Score | Prod Deploy Credenciales Git | `cicd_inventory_prod_deploy.py` |
| 18 | 📊 Health Score | Pipeline Status | `cicd_pipeline_status.py` |
| 19 | 🎯 Calidad | Properties Branch Diff | `azdo_repo_properties_branch_diff.py` |
| 20 | 🎯 Calidad | Repo Branch Diff | `azdo_repo_branch_diff.py` |
| 22 | 🔧 Update Pipelines | Pipeline Rollback | `pipeline-cd-rollback-pipeline.py` |
| 23 | 🔧 Update Pipelines | Refresh Release | `pipeline_cd_new_re_release.py` |
| 24 | 🔧 Update Pipelines | Pipeline Restore Release | `pipeline_cd_restore_release.py` |
| 25 | 🚀 Releases & CD | Release Explorer | `azdo_release_explorer_rich.py` |
| 26 | 🚀 Releases & CD | Pipeline History | `azdo_pipeline_history.py` |
| 27 | 🔧 Update Pipelines | Pipeline CD Backup & Restore | `pipeline_cd_backup_restore.py` |
| 40 | 📊 Health Score | Health Probe Masivo Validator | `health-probe-masive/health_probe_validator.py` |
| 41 | 🔧 Update Pipelines | Pipeline Updater Template | `pipeline_updater/pipeline_updater.py` |
| 42 | 🔧 Update Pipelines | Release Updater Template | `pipeline_cd_update_release/pipeline_cd_update_release.py` |
| 43 | 🔧 Update Pipelines | Pipeline CD Clone | `pipeline_cd_clone/pipeline_cd_clone.py` |
| 44 | 🔧 Update Pipelines | SCM Inspection Remediator | `scm_inspection_remediator.py` |
| 45 | 🌪️ Drift | Release Manifest Drift | `azdo_release_manifest_drift.py` |
| 46 | 🔧 Update Pipelines | Pipeline CD Template Export/Apply | `pipeline_cd_template.py` |
| 47 | 🚀 Releases & CD | Release Deploy Check | `azdo_release_deploy_check.py` |
| 48 | 🚀 Releases & CD | Production Pre-Install Validator | `azdo_prod_preinstall_validator.py` |
| 49 | 🛡️ Seguridad | Permission & Access Auditor | `azdo_permission_audit.py` |
| 50 | 🚀 Releases & CD | Release Diagnostic & Folio | `azdo_release_diagnostic.py` |
| 51 | ✅ Validación | CD Variable Audit | `azdo_cd_variable_audit.py` |
| 52 | 🔧 Update Pipelines | SCM Validator Remediator | `scm_validator_remediator.py` |
| 54 | 🚀 Releases & CD | Secret.yaml Manager | `azdo_secret_yaml_manager.py` |
| 55 | 🔒 Políticas | Branches To Delete Resolver | `azdo_branches_to_delete.py` |
| 59 | 🔒 Políticas | Release Branch Cleanup | `azdo_release_branch_cleanup.py` |
| 56 | 🚀 Releases & CD | Release Profile Generator | `azdo_release_profile_generate.py` |
| 57 | 🚀 Releases & CD | Release Profile Check | `azdo_release_profile_check.py` |
| 58 | 🆙 Update Pipeline | CI YAML Updater (local) | `azdo_ci_yaml_update.py` |

> Las secciones siguientes documentan en detalle las herramientas principales; las que no tienen sección propia cuentan con `--help` y descripción en el menú del launcher.

---

### 1 · PR Master Checker — `azdo_pr_master_checker.py`

Cruza todos los Pull Requests hacia `master` (o la rama que definas) con los Release Pipelines CD del proyecto. Identifica si el repositorio tiene un pipeline CD asociado y si ese pipeline contiene un stage específico (por defecto `validador`).

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `-p` | — | `Compras.RMI` | Nombre del proyecto |
| `--branch` | `-b` | — | `master` | Rama destino de los PRs |
| `--status` | `-s` | — | `all` | Estado de PR: `all` / `active` / `completed` / `abandoned` |
| `--repo` | `-r` | — | — | Filtrar por nombre de repositorio (substring) |
| `--stage-name` | — | — | `validador` | Nombre del stage a buscar en el pipeline CD |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` / `excel` |
| `--timezone` | `-tz` | — | `America/Mazatlan` | Zona horaria para fechas |
| `--top` | — | — | `500` | Máximo de PRs por repositorio |
| `--threads` | — | — | `6` | Hilos paralelos |
| `--debug` | — | — | `false` | Mostrar errores HTTP detallados |

#### Ejemplos

```bash
# Básico
python azdo_pr_master_checker.py --pat <PAT>

# Solo PRs activos en un repo específico, exportar a Excel
python azdo_pr_master_checker.py --pat <PAT> --status active --repo ds-ppm --output excel

# Buscar stage "qa-gate" en lugar de "validador"
python azdo_pr_master_checker.py --pat <PAT> --stage-name qa-gate
```

#### Salida en consola

```
  Repositorio         PR   Autor       Rama origen       CD Pipeline          Stage validador
  ds-ppm-pricing      42   jlopez      feature/JIRA-123  ds-ppm-pricing-cd    ✅ Encontrado
  ds-sap-supplier      7   mgarcia     hotfix/fix-null   ds-sap-supplier-cd   ❌ No encontrado
```

---

### 1b · PR Pipeline Analyzer — `azdo_pr_pipeline_analyzer.py`

Analiza Pull Requests de múltiples ramas destino (`dev`, `QA`, `master`, `release*`), los organiza por **días de antigüedad descendente** (más viejo primero — columna **Días**) y cruza la información con pipelines CD y últimos releases. Incluye reporte de tiempos de ejecución.

#### Flujo de trabajo

1. **Descargar PRs** de las ramas seleccionadas (único o todas)
2. **Organizar por fecha** descendente y mostrar en tabla
3. **Agrupar por repositorio** y mostrar resumen
4. **Descargar pipelines CD** para los repositorios con PRs
5. **Descargar últimos releases** por cada repositorio
6. **Reporte de tiempos** de cada paso

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `-p` | — | `Cadena_de_Suministros` | Nombre del proyecto |
| `--branches` | `-b` | — | `all` | Ramas a analizar: `dev`, `QA`, `master`, `release`, o `all` |
| `--status` | `-s` | — | `active` | Estado de PRs: `active` / `completed` / `abandoned` / `all` |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` / `excel` |
| `--timezone` | `-tz` | — | `America/Mazatlan` | Zona horaria para fechas |
| `--top` | — | — | `500` | Máximo de PRs por consulta |
| `--threads` | — | — | `16` | Hilos paralelos para releases |
| `--debug` | — | — | `false` | Mostrar errores HTTP detallados |
| `--list-cds` | — | — | `false` | Listar todos los CDs disponibles y salir (diagnóstico) |

#### Ejemplos

```bash
# Analizar PRs activos de todas las ramas (default: --branches all)
python azdo_pr_pipeline_analyzer.py --pat <PAT>

# Solo master
python azdo_pr_pipeline_analyzer.py --pat <PAT> --branches master

# Solo ramas QA y master
python azdo_pr_pipeline_analyzer.py --pat <PAT> --branches QA master

# PRs completados (mergeados)
python azdo_pr_pipeline_analyzer.py --pat <PAT> --status completed

# Todos los PRs sin filtro de estado
python azdo_pr_pipeline_analyzer.py --pat <PAT> --status all

# Exportar a Excel
python azdo_pr_pipeline_analyzer.py --pat <PAT> --output excel

# Listar todos los CDs disponibles (diagnóstico)
python azdo_pr_pipeline_analyzer.py --pat <PAT> --list-cds
```

#### Salida en consola

```
🔧 Configuración:
   Org: https://dev.azure.com/Coppel-Retail
   Project: Cadena_de_Suministros
   Ramas: master
   Estado PRs: active

📥 Paso 1: Descargando PRs...
   ✅ 45 PRs activos encontrados

[Tabla de PRs ordenados por fecha]

📁 Paso 2: Resumen por Repositorio (23 repos)
┌───────────────────────────────────┬──────┬──────────┬──────────────┬──────────────┐
│ Repositorio                       │ Total│ 🟢 Activos│ ✅ Completados│ ❌ Abandonados│
├───────────────────────────────────┼──────┼──────────┼──────────────┼──────────────┤
│ wms-proc-shipconfirm              │    5 │        5 │           —  │           —  │
│ tms-front-transportationapp       │    4 │        4 │           —  │           —  │
│ iwms-tiendavirtual                │    3 │        3 │           —  │           —  │
│ legacy-frontend-uc-login          │    2 │        2 │           —  │           —  │
│ ...                               │  ... │      ... │          ... │          ... │
├───────────────────────────────────┼──────┼──────────┼──────────────┼──────────────┤
│ TOTAL                             │   45 │       45 │           —  │           —  │
└───────────────────────────────────┴──────┴──────────┴──────────────┴──────────────┘

🚀 Paso 3: Buscando pipelines CD...
   Candidatos encontrados: 120 CDs únicos (de 500 totales)
   Descargando detalles de 120 CDs... ✓ (118 cargados)
   ✅ CD encontrados: 38/42

📦 Paso 4: Descargando últimos releases...
   ✅ Releases encontrados: 35/38

[Tabla de CD y releases]

⏱️ Tiempos de Ejecución
┌──────────────────────────┬────────────┬──────────┐
│ Paso                     │ Tiempo (s) │ % Total  │
├──────────────────────────┼────────────┼──────────┤
│ 1. Descargar PRs         │     45.23s │    32.5% │
│ 2. Agrupar por repo      │      0.15s │     0.1% │
│ 3. Descargar CD pipelines│     78.45s │    56.3% │
│ 4. Descargar releases    │     15.42s │    11.1% │
├──────────────────────────┼────────────┼──────────┤
│ TOTAL                    │    139.25s │   100.0% │
└──────────────────────────┴────────────┴──────────┘
```

---

### 2b · Branch Lock Checker — `azdo_branch_lock_checker.py`

Lista todas las ramas con **lock activo** (`isLocked = true`) en todos los repositorios del proyecto. El repositorio se repite por cada rama bloqueada que contenga.

**Columnas:**

| # | Repositorio | Rama | Bloqueado por |
|---|-------------|------|----------------|
| 1 | repo-abc | master | juan.perez |
| 2 | repo-abc | develop | juan.perez |
| 3 | repo-xyz | main | maria.lopez |

**Uso:**
```bash
python azdo_branch_lock_checker.py --pat <PAT> --org https://dev.azure.com/MiOrg --project MiProyecto

# Filtrar solo un repo
python azdo_branch_lock_checker.py --pat <PAT> --repo mi-servicio

# Exportar
python azdo_branch_lock_checker.py --pat <PAT> --output json
```

**Permisos PAT:** `Code (Read)`

---

### 2 · Branch Policy Checker — `azdo_branch_policy_checker.py`

Audita las políticas de rama configuradas en **todos los repositorios** del proyecto para tres ramas críticas: `master/main`, `QA` y `develop`. Asigna un semáforo de estado por repositorio.

#### Estado por repositorio

| Estado | Condición |
|---|---|
| 🟢 `OK` | Las tres ramas tienen al menos una política activa |
| 🟡 `WARNING` | Una o dos ramas carecen de políticas |
| 🔴 `ALERT` | Ninguna rama tiene políticas configuradas |

#### Variantes de rama detectadas automáticamente

| Rama canónica | Variantes reconocidas |
|---|---|
| `master` | `master`, `main` |
| `QA` | `QA`, `qa`, `Qa`, `release`, `Release` |
| `develop` | `develop`, `development`, `dev`, `Dev` |

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `-p` | — | `Compras.RMI` | Nombre del proyecto |
| `--repo` | `-r` | — | — | Filtrar por nombre de repositorio (substring) |
| `--status-filter` | — | — | `all` | Mostrar solo repos con estado: `OK` / `WARNING` / `ALERT` / `all` |
| `--detail` | — | — | `false` | Mostrar detalle de cada política por rama |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` / `excel` |
| `--timezone` | `-tz` | — | `America/Mazatlan` | Zona horaria para fechas |
| `--debug` | — | — | `false` | Mostrar errores HTTP detallados |

#### Ejemplos

```bash
# Todos los repositorios
python azdo_branch_policy_checker.py --pat <PAT>

# Solo repositorios en ALERT, con detalle de políticas
python azdo_branch_policy_checker.py --pat <PAT> --status-filter ALERT --detail

# Exportar a Excel
python azdo_branch_policy_checker.py --pat <PAT> --output excel
```

---

### 3 · Release CD Health — `azdo_release_cd_health.py`

Analiza la salud de los **Release Pipelines CD** del proyecto. Calcula un score de 0-100 por pipeline basado en la recencia y estabilidad de los despliegues en producción. Detecta automáticamente el stage de producción por palabras clave.

#### Fórmula de score

```
Score = Recencia (0-70 pts) + Estabilidad (0-30 pts)

Recencia:
  Último deploy PROD hace ≤7 días    → 70 pts
  Último deploy PROD hace ≤30 días   → 50 pts
  Último deploy PROD hace ≤90 días   → 25 pts
  Sin deploy PROD reciente           →  0 pts

Estabilidad (últimos N releases):
  Tasa de éxito ≥ 90%  → 30 pts
  Tasa de éxito ≥ 70%  → 20 pts
  Tasa de éxito ≥ 50%  → 10 pts
  Tasa de éxito < 50%  →  0 pts
```

#### Rating por score

| Score | Rating |
|---|---|
| 80 – 100 | 🟢 Excelente |
| 60 – 79 | 🟡 Bueno |
| 40 – 59 | 🟠 Regular |
| 0 – 39 | 🔴 Crítico |

#### Keywords de producción detectadas

`prod`, `prd`, `production`, `produccion`, `productivo`, `producción`, `live`, `prd01`, `prd1`

#### Consistencia de stages

Compara los stages de cada pipeline contra la mayoría: `OK` · `PARCIAL` · `DIFERENTE` · `ÚNICO`

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `-p` | — | `Compras.RMI` | Nombre del proyecto |
| `--filter` / `--repo` | `-f` / `-r` | — | — | Filtrar pipelines por nombre/repo (substring) |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` / `excel` |
| `--sort` | — | — | `score` | Ordenar por: `score` / `name` / `date` |
| `--top` | — | — | `15` | Últimos N releases a analizar por pipeline |
| `--threads` | — | — | `8` | Hilos paralelos |
| `--timezone` | `-tz` | — | `America/Mazatlan` | Zona horaria para fechas |
| `--diagram` | — | — | `false` | Imprimir diagrama ASCII de stages en consola |
| `--debug` | — | — | `false` | Mostrar errores HTTP detallados |

#### Ejemplos

```bash
# Análisis completo
python azdo_release_cd_health.py --pat <PAT>

# Filtrar + diagrama en consola + exportar Excel con imágenes
python azdo_release_cd_health.py --pat <PAT> --filter ds-ppm --diagram --output excel

# Ordenar por fecha del último deploy
python azdo_release_cd_health.py --pat <PAT> --sort date --output json
```

#### Diagrama ASCII (consola, `--diagram`)

```
  ┌────────────┐         ┌────────────┐         ┌────────────┐
  │   DEV      │────▶   │   QA        │────▶   │   PROD     │
  └────────────┘         └────────────┘         └────────────┘
  ✅ Stage PROD: PROD  |  Último deploy: 2025-03-10 14:22
```

#### Hoja "Pipeline Diagrams" en Excel (`--output excel`)

Cuando `matplotlib` está instalado, el Excel incluye una hoja adicional con imágenes PNG del diagrama de stages por pipeline (verde = PROD desplegado, rojo = PROD sin deploy, azul = stage normal).

---

### 4 · Pipeline Drift Analyzer — `azdo_pipeline_drift.py`

Compara el estado **actual** de cada Release Pipeline CD contra el **snapshot almacenado en el último release ejecutado**. Detecta cambios que aún no han sido desplegados ("drift").

#### Dimensiones de análisis

| Dimensión | Qué compara | Fuente del snapshot |
|---|---|---|
| **B — Stage diff** | Stages añadidos / eliminados en la definición | `release.environments[].name` |
| **C — Variable drift** | Keys de variables añadidas / eliminadas (no valores) | `release.variables{}` + por stage |
| **D — Approval drift** | Cambios en gates de aprobación: conteo, mínimo, aprobadores | `release.environments[].preDeployApprovals` |
| **F — Task diff** | Tasks añadidas, eliminadas o con versión cambiada | `release.environments[].deployPhases[].workflowTasks[]` |

#### Niveles de severidad

| Severidad | Condición |
|---|---|
| 🚨 `CRITICAL` | Approval gates cambiaron en algún stage |
| 🔴 `HIGH` | Stages o tasks añadidas / eliminadas |
| 🟡 `MEDIUM` | Versión de alguna task actualizada |
| 🔵 `LOW` | Solo variables añadidas / eliminadas |
| ⚪ `NONE` | Sin drift detectado |

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `-p` | — | `Compras.RMI` | Nombre del proyecto |
| `--filter` / `--repo` | `-f` / `-r` | — | — | Filtrar pipelines por nombre/repo (substring) |
| `--severity` | `-s` | — | — | Mostrar solo pipelines con severidad `>=`: `NONE` / `LOW` / `MEDIUM` / `HIGH` / `CRITICAL` |
| `--sort` | — | — | `severity` | Ordenar por: `severity` / `name` / `gap` |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` / `excel` |
| `--threads` | — | — | `8` | Hilos paralelos |
| `--timezone` | `-tz` | — | `America/Mazatlan` | Zona horaria para fechas |
| `--debug` | — | — | `false` | Mostrar errores HTTP detallados |

#### Ejemplos

```bash
# Análisis completo de drift
python azdo_pipeline_drift.py --pat <PAT>

# Solo pipelines CRITICAL y HIGH
python azdo_pipeline_drift.py --pat <PAT> --severity HIGH

# Filtrar + exportar Excel con celdas de severidad coloreadas
python azdo_pipeline_drift.py --pat <PAT> --filter ds-ppm --output excel

# Ordenar por mayor revision gap
python azdo_pipeline_drift.py --pat <PAT> --sort gap
```

#### Salida de ejemplo (consola)

```
  #  Pipeline              Rev Gap  Stages Δ  Vars Δ  Approvals Δ  Tasks Δ   Último Release    Severity
  1  ds-ppm-pricing-cd         3    +1 -0     +2 -0   1 stage(s)   +0-1 ~2   2025-03-10 14:22  🚨 CRITICAL
  2  ds-sap-supplier-cd        1    +0 -0     +1 -0   —            +1-0 ~0   2025-03-18 09:01  🔴 HIGH
  3  ds-tms-import-cd          0    +0 -0     +0 -0   —            —         2025-03-19 11:30  ⚪ NONE
```

**Columnas:**
- `Rev Gap` — número de revisiones del pipeline sin desplegar (`revision_actual - revision_snapshot`)
- `Stages Δ` — stages `+añadidos` / `-eliminados` desde el último release
- `Vars Δ` — variables `+añadidas` / `-eliminadas` (acumulado pipeline + stages)
- `Approvals Δ` — cantidad de stages donde los gates de aprobación cambiaron
- `Tasks Δ` — tasks `+añadidas` / `-eliminadas` / `~versión_cambiada`

---

### 5 · Release Deep Dive — `azdo_release_deep_dive.py`

Análisis unificado para un único Release Definition identificado por ID. Extrae el repositorio Git vinculado desde los artefactos y ejecuta los cuatro análisis del toolbox sobre esa combinación pipeline + repo en una sola ejecución.

#### Secciones del reporte

| Sección | Descripción |
|---|---|
| **Release Definition** | Nombre, ID, stages, pre/post approvals por stage |
| **Pull Requests** | PRs activos hacia `--branch` del repo vinculado |
| **Branch Policies** | Políticas en master, QA y develop del repo vinculado |
| **CD Health** | Score 0-100: estabilidad, recencia y frecuencia de deploys |
| **Pipeline Drift** | Cambios de stages/variables vs snapshot del último release |

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--release-id` / `--id` | — | ✅ | — | ID de la Release Definition a analizar |
| `--org` | `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `-p` | — | `Compras.RMI` | Nombre del proyecto |
| `--branch` | `-b` | — | `master` | Branch destino para análisis de PRs |
| `--stage-name` | — | — | `validador` | Stage a verificar en el pipeline |
| `--top` | — | — | `15` | Últimos N releases para health/drift |
| `--timezone` | `-tz` | — | `America/Mazatlan` | Zona horaria para fechas |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` / `excel` |
| `--debug` | — | — | `false` | Mostrar errores HTTP detallados |

#### Ejemplos

```bash
# Deep-dive básico por ID
python azdo_release_deep_dive.py --release-id 42 --pat <PAT>

# Verificar stage 'qa-gate' y exportar a Excel
python azdo_release_deep_dive.py --release-id 42 --pat <PAT> --stage-name qa-gate --output excel
```

> **Cómo obtener el `--release-id`:** Ejecuta la herramienta 3 (`azdo_release_cd_health.py`) y consulta la columna **Def ID** en la tabla de resultados.

---

### 6 · Task Validator — `azdo_task_validator.py`

Herramienta DevSecOps para validación de releases en Azure DevOps. Implementa controles de seguridad y verificación de integridad durante el proceso de release.

#### Funciones de validación

| # | Función | Descripción |
|---|---------|-------------|
| 1 | **Validación de Imágenes** | Verifica existencia de imágenes Docker en Harbor/Artifact Registry |
| 2 | **Búsqueda de Rollback** | Encuentra releases anteriores por TAG para rollback |
| 3 | **Validación de Credenciales** | Compara fechas de vigencia de credenciales GIT |
| 4 | **Comparación ConfigMap** | Compara configuración K8s vs repositorio Git |

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | — | — | Desde env | URL de la organización |
| `--project` | — | — | Desde env | Nombre del proyecto |
| `--release-id` | — | — | Desde env | ID del release actual |
| `--image-actual` | — | — | — | Imagen actualmente desplegada |
| `--image-nueva` | — | — | — | Nueva imagen a desplegar |
| `--gcp-project` | — | — | — | Proyecto GCP para autenticación |
| `--group-id` | — | — | — | ID del Variable Group de credenciales |
| `--artifact-name` | — | — | — | Nombre del servicio/artefacto |
| `--namespace` | — | — | — | Namespace de Kubernetes |
| `--all` | — | — | — | Ejecuta todas las validaciones |
| `--validate-images` | — | — | — | Solo validación de imágenes |
| `--find-rollback` | — | — | — | Solo búsqueda de rollback |
| `--validate-credentials` | — | — | — | Solo validación de credenciales |
| `--compare-configmap` | — | — | — | Solo comparación de ConfigMap |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` |
| `--debug` | — | — | `false` | Modo debug con logs detallados |

#### Variables de Azure DevOps establecidas

| Variable | Descripción |
|----------|-------------|
| `TAG_ACTUAL` | TAG extraído de la imagen actual |
| `RELEASE_ID_RB` | ID del release de rollback encontrado |
| `MatchedCommitIdJob` | Commit ID que coincide con el ConfigMap |
| `ShouldRollbackJob` | `true` o `false` según si se encontró coincidencia |

#### Ejemplos

```bash
# Ejecutar todas las validaciones
python azdo_task_validator.py --all --pat <PAT> --org mi-org --project mi-proyecto --release-id 123

# Solo validar imágenes
python azdo_task_validator.py --validate-images --image-actual us-docker.pkg.dev/.../img:v1.0 --image-nueva us-docker.pkg.dev/.../img:v1.1

# Solo buscar release rollback
python azdo_task_validator.py --find-rollback --release-id 123 --tag v1.0.0
```

#### Requisitos adicionales

- `gcloud` CLI (para validación de imágenes en Artifact Registry)
- `crane` (para validación de imágenes en Harbor)
- `kubectl` (para obtener ConfigMaps de Kubernetes)

> **Basado en:** `azdo-task-validador-optimized.sh` — Port de bash a Python con mejoras de UI y exportación.

---

### 7 · Pipeline Logs Scanner — `azdo_scan_pipeline_logs.py`

Escanea los logs de todos los pipelines CI del proyecto buscando términos específicos relacionados con vulnerabilidades de dependencias. Útil para detectar si alguna build ha reportado paquetes vulnerables.

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | desde config.json | Organización de Azure DevOps |
| `--project` | `-p` | — | desde config.json | Proyecto a escanear |
| `--search-terms` | — | — | `axios@1.14.1,axios@0.30.4,plain-crypto-js` | Términos a buscar (separados por coma) |
| `--context-terms` | — | — | `vulnerab,npm audit,critical,high` | Términos de contexto |
| `--top-runs` | — | — | `50` | Últimas N ejecuciones por pipeline |
| `--threads` | — | — | `10` | Hilos paralelos |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` |
| `--debug` | — | — | `false` | Modo debug |
| `--help-config` | — | — | — | Mostrar ejemplo de config.json |

#### Ejemplos

```bash
# Básico con PAT
python azdo_scan_pipeline_logs.py --pat <PAT> --org Coppel-Retail --project MiProyecto

# Términos personalizados + exportar CSV
python azdo_scan_pipeline_logs.py --pat <PAT> --search-terms "lodash@4.17.20,moment" --output csv

# Más ejecuciones por pipeline
python azdo_scan_pipeline_logs.py --pat <PAT> --top-runs 100 --threads 15

# Desde el launcher (opción 7)
python tools.py
```

#### Configuración en config.json

```json
"scan_pipeline_logs": {
    "top_runs": 50,
    "threads": 10,
    "search_terms": ["axios@1.14.1", "axios@0.30.4", "plain-crypto-js"],
    "context_terms": ["vulnerab", "npm audit", "critical", "high"]
}
```

#### Salida

Tabla con columnas: `organization`, `project`, `pipeline_name`, `pipeline_id`, `run_id`, `run_name`, `source_branch`, `status`, `result`, `log_id`, `line_number`, `match_term`, `context_detected`, `matched_line`, `web_url`

---

### 8 · Repo Vulnerabilities Scanner — `azdo_scan_repos_vulnerabilities.py`

Escanea todos los repositorios del proyecto buscando archivos `package.json` en las ramas críticas y detecta dependencias vulnerables específicas.

#### Argumentos CLI

| Argumento | Corto | Requerido | Default | Descripción |
|---|---|---|---|---|
| `--pat` | — | ✅ | — | Personal Access Token |
| `--org` | `-g` | — | desde config.json | Organización de Azure DevOps |
| `--project` | `-p` | — | desde config.json | Proyecto a escanear |
| `--branches` | — | — | `develop,QA,master,main` | Ramas a revisar (separadas por coma) |
| `--targets` | — | — | `axios:1.14.1\|0.30.4,plain-crypto-js` | Dependencias a buscar |
| `--repo` | `-r` | — | — | Filtrar por nombre de repositorio |
| `--output` | `-o` | — | — | Exportar: `json` / `csv` |
| `--debug` | — | — | `false` | Modo debug |
| `--help-config` | — | — | — | Mostrar ejemplo de config.json |

#### Formato de targets

- `paquete:version1|version2` — Detecta versiones específicas
- `paquete` — Detecta cualquier versión del paquete

#### Ejemplos

```bash
# Básico con PAT
python azdo_scan_repos_vulnerabilities.py --pat <PAT> --org Coppel-Retail --project MiProyecto

# Targets personalizados
python azdo_scan_repos_vulnerabilities.py --pat <PAT> --targets "lodash:4.17.20|4.17.19,moment"

# Filtrar por repo y exportar
python azdo_scan_repos_vulnerabilities.py --pat <PAT> --repo ds-ppm --output csv

# Solo ramas específicas
python azdo_scan_repos_vulnerabilities.py --pat <PAT> --branches "master,main"

# Desde el launcher (opción 8)
python tools.py
```

#### Configuración en config.json

```json
"scan_repos_vulnerabilities": {
    "branches": ["develop", "QA", "master", "main"],
    "targets": {
        "axios": ["1.14.1", "0.30.4"],
        "plain-crypto-js": null
    }
}
```

> **Nota:** Si `targets[paquete]` es `null`, detecta cualquier versión del paquete.

#### Salida

Tabla con columnas: `organization`, `project`, `repository`, `branch`, `package_json_path`, `dependency`, `version_found`, `normalized_version`, `dependency_section`, `repository_url`

---

### 9 · SCM Inspection Remediator — opción 44

Descubre las violaciones del stage **SCM Inspection** de un pipeline CD y genera
un template `pipe_cd_inspection_fix_<definitionId>_<ts>.yaml` en `outcome/` con las
correcciones (secrets sin marcar, paridad de variables entre stages, valores vacíos,
variables a nivel pipeline, **override de variables**). El template se aplica con el
Pipeline Updater (opción 41), en modo solo-template, dry-run o aplicación real.

**Reglas con corrección automática**: `RULE_1_SECRET` (marcar `isSecret`),
`RULE_5_OVERRIDE` (update con `allowOverride: false` — bloquea "settable at
release time" conservando valor e `isSecret`), `STAGE_VARIABLES` (paridad /
contenido / nivel pipeline). Cualquier otra regla del inspector (p. ej.
`SECURITY_SCAN` → mover script inline a archivo) se lista como **pendiente
manual** en vez de descartarse en silencio.

> **Consolidación a scope release** (`simplify_scope_rules`, desde v1.0.2):
> si varias reglas `add`/`update` en scope *environment* comparten el mismo
> valor y flag `isSecret`, se colapsan en **una sola regla scope release**
> (equivale funcionalmente y es más eficiente: la variable a nivel release
> aplica a todos los stages). Se conserva env-scope cuando los valores
> difieren por stage (son per-ambiente legítimos) o cuando la copia env
> existente tiene atributos que el fix debe cambiar (valor/`isSecret`/
> `allowOverride`) — una var release no sobreescribe los flags de la copia
> env. Si la var ya existe a nivel release con **otro** valor, la regla
> colapsada queda `update` ("unifica a nivel release"); con el **mismo**
> valor las reglas env son redundantes y se reportan como cubiertas. Las
> reglas `remove` **nunca** se consolidan (un remove release no borra las
> copias env). Tampoco se consolidan las variables cuyo scope environment
> fue pedido explícitamente (`env:<stg>` en la captura o
> `--set VAR=env:stg:valor`) — la elección del usuario prevalece. Aplica
> igual a los dos targets: `update.variables` del
> template de definición y `update.global_vars` del template de release.
> Cubre paridad, contenido, `--set`, `--tbd` y valores capturados en el
> ciclo interactivo (un solo valor para varios stages → scope release).

Ambos templates (`pipe_cd_*` y `release_*`) llevan al inicio un **comentario `#`
simplificado** con todos los cambios, y el mismo resumen en `metadata.comment` —
campo que los engines envían en el PUT → queda en el **historial de revisiones
de Azure DevOps** (definición o release). `metadata.description` solo describe
el objetivo del template:

```yaml
# 3 cambio(s): +requests.cpu@Develop=200m, ~ksa@Production=******** 🔒, -tuSecret@release
metadata:
  description: "Corrige violaciones del stage SCM Inspection del pipeline CD: ..."
  comment: "3 cambio(s): +requests.cpu@Develop=200m, ~ksa@Production=******** 🔒, -tuSecret@release"
```

Convención: `+` add, `~` update, `-` remove; `@<stage>` scope environment o
`@release` scope release; valores sensibles enmascarados (`mask_value`).

> **`allowOverride` ("Settable at release time")**: todas las reglas
> `add`/`update` generadas llevan `allowOverride: false` — las variables del
> pipeline CD no deben quedar setteables al crear un release. Además, desde
> v1.8.29 el **default del Pipeline Updater** para variables nuevas es
> `allowOverride: false` (antes `true`); un `update` preserva el flag salvo
> que la regla lo especifique. En el release el engine (opción 42) lo aplica
> al snapshot. Reglas `remove` no lo llevan.

#### Flujo interactivo

1. Se solicita el **Definition ID del pipeline CD** (la definición de release que
   contiene el stage `SCM Inspection`) y opcionalmente un **Release ID**
   (Enter = último run del stage; un ID específico inspecciona ese release y lo
   deja como destino por defecto en las opciones `4`–`6`).
2. Se descubre el último release con ese stage, se descargan los logs de sus tareas
   y se parsean las violaciones (`##[warning]` / `##[error]`).
3. Las violaciones se convierten en **ajustes candidatos** (`add` / `update` /
   `remove` sobre variables de la definición del release). La comprobación de
   existencia de cada variable consulta **la definición y la instancia del
   release** — el inspector evalúa el snapshot del release, por lo que una
   variable puede existir solo ahí (p. ej. agregada tras crear el release o
   ya eliminada de la definición). En ese caso el ajuste se genera igual con
   la nota *"existe solo en el release — se elimina/actualiza ahí"*: el engine
   de release (opción 42) la aplica al snapshot y en la definición es no-op.
   Solo queda "manual" si la variable no existe en ninguna de las dos.
4. Las variables sin valor fuente pasan por el ciclo de valores pendientes
   (Enter = `TBD`, texto = valor con el scope del pendiente, `g`/`release:<v>`
   = scope **release** — una sola regla, `env:<stg>`/`env` = scope
   **environment** en el/los stage(s) — coma para varios, `e` = eliminar,
   `i` = ignorar).
5. Se muestra el **Resumen FINAL de cambios** y el menú de confirmación.

#### Menú de confirmación

```
[Enter] Generar template | [c] Corregir valores pendientes
| [e] Editar ajustes uno a uno | [v] Editar variable puntual
| [r] Recargar ajustes | [0] Salir
```

| Opción | Alcance |
|---|---|
| `Enter` | Genera el template en `outcome/` y pasa a la selección de aplicación (solo-template / dry-run / aplicar) |
| `[c]` | Recorre solo las variables **pendientes** (sin valor fuente): Enter conserva, texto reemplaza, `s` regresa a manual |
| `[e]` | Recorre **todos** los ajustes candidatos uno por uno |
| `[v]` | Edición puntual: `nombre` o `nombre@stage` (ej. `cluster_name@Production`) |
| `[r]` | **Recargar ajustes** — ver detalle abajo |
| `[0]` | Sale sin generar template |

Dentro del editor (`e`/`v`), cada ajuste acepta: `Enter` = conservar, texto =
reemplazar valor (en un `remove` revierte a `update`), `e` = eliminar la variable,
`i` = descartar el ajuste, `k` = toggle `isSecret` (marcar 🔒 / desmarcar 🔓;
no aplica a `remove`), `g`/`release` = **mover a scope release** y
`env:<stg>`/`env` = **mover a scope environment** (coma = una regla por stage;
el stage se valida contra los environments de la definición).

#### Opción `[r]` — Recargar ajustes candidatos

Reconstruye los ajustes candidatos **desde las violaciones descubiertas en el
release del Definition ID del pipeline CD** que se está remediando. Es decir,
vuelve al estado "recién generado" como si la sesión acabara de iniciar con ese
mismo Definition ID.

- **Descarta**: las ediciones manuales hechas con `[e]` o `[v]` (ajustes
  descartados, valores cambiados a mano, removes convertidos, toggles `k`).
- **Conserva**: los valores capturados en el ciclo de pendientes (`TBD` o
  valores escritos por el usuario) y las variables marcadas para eliminar — esas
  decisiones se re-aplican al reconstruir.
- Uso típico: recuperar un ajuste descartado por error o deshacer una edición
  incorrecta sin salir de la herramienta.

> **Nota**: `[r]` no vuelve a consultar Azure DevOps; reutiliza las violaciones
> ya descubiertas del release actual del pipeline CD. Para re-descubrir (otro
> release o un Definition ID distinto) se debe salir (`[0]`) y ejecutar de nuevo.

#### Destino de la aplicación

Tras generar el template se elige **dónde** aplicar los ajustes (el menú es un
bucle: tras cada ejecución vuelve a aparecer hasta salir con `0` o `1`):

```
[1] Solo template (definición — aplicar luego con opción 41)
[2] Definición: dry-run
[3] Definición: aplicar
[4] Release: dry-run (default #<último descubierto>)
[5] Release: aplicar (default #<último descubierto>)
[6] Ambos: definición + release
[0] Salir
```

- **Definición** (`1`–`3`): aplica el template `pipe_cd_*.yaml` a la release
  **definition** del pipeline CD via Pipeline Updater (opción 41), que incluye
  sus propios snapshots/rollback.
- **Release** (`4`–`6`): genera un template `release_inspection_fix_<relId>_*
  .yaml` (formato de la opción 42: `update.global_vars` + `update.env_vars`
  con `stage`) y lo aplica con el **engine existente de Update Release**
  (`pipeline_cd_update_release` — opción 42): GET → tabla de cambios →
  backup en `outcome/backups/` → PUT. Soporta `add`/`update`/`remove`/
  `isSecret` por variable (campos nuevos del engine). El default es el
  release descubierto en el análisis; también acepta escribir un **release
  ID específico**.
- Con `[6]` la definición se aplica primero; si falla, el release se omite.

> **Nota**: son dos engines con dos formatos de template distintos —
> definición → `pipe_cd_inspection_fix_*.yaml` (opción 41), release →
> `release_inspection_fix_*.yaml` (opción 42).

#### Redeploy del stage inspeccionado

Tras una aplicación **real** al release (opciones `5` o `6`), se ofrece
re-correr el deploy del stage inspeccionado (p. ej. `SCM Inspection`) en ese
release — `PATCH releases/{id}/environments/{envId}` con
`status: inProgress` — para que la inspección vuelva a correr con las
variables ya remediadas. En CLI se activa con `--redeploy`.

> **Cuándo usar cada destino**: la definición corrige futuros releases; el
> release actualiza el snapshot de variables de una instancia ya creada
> (útil para re-correr el stage SCM Inspection sobre el mismo release).

#### Modo CLI

```bash
python -m scm.azdo.scm_inspection_remediator \
  --definition-id <id> \
  [--stage "SCM Inspection"] [--release-id <id>] \
  [--set NAME=VALUE ...] [--remove NAME ...] [--tbd] \
  [--target definition|release|both] [--redeploy] \
  [--apply | --dry-run]
```

Sin `--apply` ni `--dry-run` el modo no interactivo solo genera el template.
`--target` (default `definition`) selecciona el destino de `--apply`/`--dry-run`;
con `release`/`both` el release destino es `--release-id` o, si no se indica,
el último release descubierto del stage.

---

### 10 · Release Manifest Drift — opción 45

`azdo_release_manifest_drift.py` — Auditoría de consistencia entre la
**definición** del pipeline CD, el **snapshot** del último release con deploy
efectivo en el stage (default `Production`) y los **logs** de las tasks de
manifiesto K8s. El objetivo es detectar **drift por manipulación directa del
cluster** (cambios hechos por fuera del pipeline).

#### Flujo por pipeline

1. Lista release definitions (`release/definitions`, paginado) y filtra por
   `all` | ID | lista `id1,id2` | substring de nombre (mezclables).
2. Descarga la definición (`definitions/{id}?$expand=environments`) y ubica
   el stage por nombre (`--stage-name`, default `production`; match exacto →
   sufijo `duction` — cubre `Production`/`Producción` — → token `prod` →
   substring).
3. Busca el **último deploy efectivo** del stage vía **Deployments API**
   (`release/deployments?definitionEnvironmentId=…&queryOrder=descending`,
   saltando `deploymentStatus=notDeployed`) — distinto a "último release",
   un release puede existir sin haber desplegado en prod. Las entradas se
   deduplican por `release.id` (la API devuelve una por *attempt*), así el
   "release anterior" de `--prev-release` es siempre un release distinto.
4. Del release toma el `deployStep` de mayor `attempt` en el stage y descarga
   el log (`tasks/{id}/logs`) de las tasks que matchean `--task-patterns`
   (default `get.?file.?k8.?manifest|show.?manifest|kubectl.*apply`) **más
   las tasks apply-typed detectadas por sus inputs** — `Kubernetes@1`/
   `Kubectl@1` con `command: apply|create|replace|patch` o scripts inline
   con `kubectl apply`, aunque su displayName no lo diga (p.ej. "Deploy
   manifests").
5. **Diff definición vs snapshot**: tasks añadidas/eliminadas, versión de
   task, **inputs** de tasks y variables del environment. Inputs ausentes
   equivalen a defaults falsy (`false`, vacío, `0`) para evitar ruido de
   diffs espurios al re-guardar la definición.
6. **Análisis del manifiesto**: parsea el YAML mostrado por *show manifest*
   (`kind`/`metadata.name` por documento) y los verdicts de *kubectl apply*
   (`created`/`configured`/`unchanged`/`deleted`/`replaced` + warnings).
   Soporta el formato de kubectl < 1.18 (`kind "name" configured`) y el
   moderno (`kind/name configured`), más sufijos `(server dry run)`.
7. **Comparación 3 — cluster vivo** (`--live-diff`, opt-in): consulta el
   estado **real** de GKE con `kubectl get <kind> <name> -o yaml` por cada
   objeto del manifiesto (y los aplicados fuera del manifiesto), usando
   kubeconfig aislado + `ensure_gke_cluster_credentials` de `scm/utils.py`.
   El cluster se resuelve por pipeline así: `--live-cluster`/
   `--live-location`/`--live-project` > pistas en los propios logs del
   release (`get-credentials`, contextos `gke_<p>_<l>_<c>`) >
   `gcp.kubernetes`/`gcp.project_id` de `config.json` > `gcloud` si el
   proyecto tiene un solo cluster. Detecta el **drift post-deploy** que los
   logs históricos no pueden ver.

#### Señales de drift detectadas

| Severidad | Regla | Significado |
|---|---|---|
| HIGH | `NOT_MANAGED_BY_APPLY` | El recurso existe sin anotación `last-applied-configuration` → creado fuera de `kubectl apply` |
| HIGH | `EXTERNAL_MODIFICATION` | `--prev-release`: manifiesto **idéntico** al release efectivo anterior pero el apply tuvo que `configured` → el objeto vivo fue editado a mano |
| MEDIUM | `NOT_APPLIED` | Objeto del manifiesto sin línea en la salida del apply |
| MEDIUM | `DEF_RELEASE_DRIFT` | La definición difiere del snapshot (tasks/inputs/vars) |
| MEDIUM | `APPLY_ERROR` | Líneas de error del apply |
| MEDIUM | `APPLY_NO_VERDICTS` | El log de apply no produjo verdicts reconocibles (formato no soportado o salida silenciosa) |
| LOW | `APPLIED_NOT_IN_MANIFEST` | El apply procesó un recurso no visto en *show manifest* |
| LOW | `OLD_APPLY_WARNING` | kubectl antiguo emitió el warning genérico de recurso no creado con `--save-config` (no indica cuál) |
| INFO | `UNRENDERED_NAME` | Objeto del manifiesto con placeholders sin renderizar (`#{var}#`, `$(var)`, `{{var}}`) — el show manifest mostró el template pre-sustitución |
| INFO | `EMPTY_LOG` | Log de una task apply vacío o no descargable |
| INFO | `CREATED` / `CONFIGURED` / `EXPECTED_CONFIG` | Contexto (creado, reconfigurado sin previo, cambio explicado por el manifiesto) |
| HIGH | `LIVE_MISSING` | `--live-diff`: objeto del manifiesto que **no existe** en el cluster vivo — eliminado post-deploy |
| HIGH | `LIVE_NOT_MANAGED` | `--live-diff`: el objeto vivo carece de `last-applied-configuration` — creado/reescrito fuera de `kubectl apply` |
| MEDIUM | `LIVE_SPEC_DIFFERS` | `--live-diff`: campos declarados por el manifiesto difieren del estado vivo (edición manual, `kubectl edit/patch`, consola) |
| LOW | `LIVE_REPLICAS_DIFF` | `--live-diff`: solo `spec.replicas` difiere — ¿HPA o escalado manual? |
| LOW | `LIVE_EXTRA_GONE` | `--live-diff`: objeto aplicado por el pipeline (fuera del manifiesto) que ya no existe en el cluster |
| LOW | `LIVE_CHECK_ERROR` | `--live-diff`: objeto no verificable (timeout, permiso, tipo no servido por el cluster) |
| INFO | `LIVE_UNAVAILABLE` | `--live-diff` sin resultados (sin kubectl/gcloud, cluster no resuelto, get-credentials falló) |

`--prev-release` repite el flujo sobre el **segundo** deploy efectivo y
compara manifiestos documento a documento (YAML canonical): habilita la
señal `EXTERNAL_MODIFICATION`, la más precisa para detectar manipulación.

#### Uso

```bash
# Launcher: opción 45 (grupo Drift & Cambios)
python tools.py

# CLI
python azdo_release_manifest_drift.py --definition-ids all
python azdo_release_manifest_drift.py --definition-ids 3670
python azdo_release_manifest_drift.py --definition-ids 3670,3701 --prev-release
python azdo_release_manifest_drift.py --definition-ids "wms" \
    --task-patterns "k8.?manifest|kubectl.*apply" \
    --stage-name production --output both --threads 6

# Drift vs el estado vivo del cluster (kubectl + gcloud requeridos)
python azdo_release_manifest_drift.py --definition-ids 3670 --live-diff
python azdo_release_manifest_drift.py --definition-ids 3670 --live-diff \
    --live-cluster gke-prod --live-location us-central1-a \
    --live-project my-gcp-project
```

Credenciales: `--pat/--org/--project` o `azdo.*` en `scm/config.json`
(PAT con scope **Release: Read**). Por pipeline se imprime una **tabla
objeto × verdict × severidad** (manifiesto vs apply — análisis principal)
más los findings sin objeto; los pipelines sin stage o sin deploy efectivo
se colapsan en un conteo (`--show-skipped` para verlos uno a uno).
`--output json|csv|html|both|all` exporta a `outcome/` (`all` incluye un
**reporte HTML autocontenido** con resumen, detalle por pipeline y tabla de
objetos). Con `--live-diff` la tabla gana la columna **Live** (✓ coincide /
~ difiere / ✗ ausente / ? sin verificar) y cada pipeline muestra la
**Comparación 3** con el target resuelto y el campo-a-campo del drift.
Exit `2` si alguna severidad ≥ HIGH.

### 11 · Pipeline CD Backup & Restore — rollback por revisión — opción 27

`pipeline_cd_backup_restore.py` además de backup/restore desde archivos
locales permite **rollback de la definición de un release pipeline a una
revisión histórica** usando el historial de revisiones de AzDO:

```bash
# Listar las últimas 5 revisiones de una definición
python pipeline_cd_backup_restore.py --mode list-revisions --pipeline-id 905 \
    --org X --project Y --pat Z

# Rollback: lista las últimas 5 y pide selección interactiva
python pipeline_cd_backup_restore.py --mode rollback --pipeline-id 905 \
    --org X --project Y --pat Z

# Rollback directo a una revisión (sin prompt con --yes, simular con --dry-run)
python pipeline_cd_backup_restore.py --mode rollback --pipeline-id 905 \
    --to-revision 42 --org X --project Y --pat Z --yes
python pipeline_cd_backup_restore.py --mode rollback --pipeline-id 905 \
    --to-revision 42 --dry-run --org X --project Y --pat Z
```

Flujo del rollback (`--mode rollback` o submenú interactivo opción **8**):

1. `GET /definitions/{id}/revisions` — tabla con las últimas N revisiones
   (`--top-revisions`, default **5**): número, fecha, autor, tipo de cambio y
   comentario. La revisión actual se marca `(actual)`.
2. Selección de la revisión destino (prompt con `--to-revision` omitido).
3. Diff revisión histórica ↔ definición actual (`diff_definitions`).
4. Confirmación explícita (`--yes` la omite; `--dry-run` termina aquí).
5. **Backup automático del estado actual** en `outcome/backups/definitions/`
   antes de modificar — si el backup falla, el rollback se aborta.
6. `PUT /definitions/{id}` con el contenido de la revisión histórica, pero con
   `id`/`revision`/`name`/`path` **actuales** (concurrency check) y comentario
   `[Rollback] …`. Los valores `isSecret` vienen `null` desde la API → AzDO
   conserva el secreto existente en el destino.

> **No confundir**: esto restaura la *definición* del pipeline (config, stages,
> tasks, variables). Para re-desplegar un release anterior usar la opción 23
> (Refresh Release); para rollback desde backup local la opción 22.

### 12 · Pipeline CD Template Export/Apply — preserve del destino — opción 46

`pipeline_cd_template.py` extrae un pipeline CD como template YAML y puede
aplicarlo sobre otro `definitionId`. El apply hace **reemplazo total** (PUT),
por lo que por defecto el destino conserva los valores que no deben venir del
origen:

```bash
# Aplicar preservando artifacts+triggers del destino (default)
python pipeline_cd_template.py --template pipe_cd_full_905_x.yaml --target-id 910

# Preservar también variables o campos concretos
python pipeline_cd_template.py --template t.yaml --target-id 910 \
    --preserve "artifacts,triggers,var.sourcesArtifacts,env.Production.variables"

# Sobrescribir TODO con la template (sin preserve)
python pipeline_cd_template.py --template t.yaml --target-id 910 --preserve none
```

Flujo del apply: GET destino → **backup JSON+YAML** del destino original en
`outcome/backups/template/` → relee el YAML → `preserve` copia del destino las
rutas indicadas → resuelve `[[target.*]]` → PUT. Rutas preserve: cualquier
campo top-level (`artifacts`, `triggers`, `releaseNameFormat`,
`variableGroups`, `variables`…), `var.<NOMBRE>` (variable release),
`env.<STAGE>.<campo>` (campo de un stage que exista en la template).
También stages completos: `env.<STAGE>` toma el environment entero del
destino (reemplaza el del mismo nombre en la template o lo agrega al final;
conserva el `id` del destino y quita `releaseId`/`badgeUrl`/`queue`), y
`env.*` preserva **todos** los stages del destino — útil para mantener
stages como `SCM Inspection`, `Develop`, `QA`, `Validator`, `Staging`,
`Production` intactos mientras la template actualiza el resto:

```bash
python pipeline_cd_template.py --template t.yaml --target-id 910 \
    --preserve "artifacts,triggers,env.SCM Inspection,env.Develop,env.QA,env.Validator,env.Staging,env.Production"
# o todos los stages del destino:
python pipeline_cd_template.py --template t.yaml --target-id 910 \
    --preserve "artifacts,triggers,env.*"
```

#### Estrategia merge (default) vs replace

El apply usa **`--strategy merge`** por defecto — solo agrega lo que el
destino no tiene, sin plancharlo:

| Caso | Comportamiento merge |
|---|---|
| Stage solo en template | Se **agrega** |
| Stage en ambos | Se conserva el del destino; `--overwrite-stages ask` (default) pregunta por stage, `all`/`none`/CSV deciden sin preguntar. Al sobrescribir se conserva el `id` del env destino y sus **variables** (salvo `--update-vars`, que hace overlay) |
| Stage solo en destino | Se **conserva intacto** (merge nunca borra) |
| Variables release/env | Nuevas de la template se agregan; existentes conservan valor del destino salvo `--update-vars` |

```bash
# Merge interactivo: pregunta por cada stage compartido
python pipeline_cd_template.py --template t.yaml --target-id 910

# Merge no-interactivo: conservar todos los stages compartidos
python pipeline_cd_template.py --template t.yaml --target-id 910 \
    --overwrite-stages none --yes

# Sobrescribir solo SCM Inspection y QA; actualizar sus variables también
python pipeline_cd_template.py --template t.yaml --target-id 910 \
    --overwrite-stages "SCM Inspection,QA" --update-vars --yes
```

`--strategy replace` vuelve al reemplazo total anterior. Las decisiones
`ask` se cachean — se pregunta una vez en el dry-run de preview y se
reutilizan en el PUT real.

#### Comentario y descripción del PUT

El PUT envía dos campos relacionados con el historial de la definición:

| Campo | Origen |
|---|---|
| `comment` (comentario de revisión, visible en el historial AzDO) | **Resumen de todo lo actualizado**: encabezado (`--comment` → `metadata.comment`/`description` de la template → autogenerado) + líneas del summary: diff de stages/variables, target, estrategia, stages conservados/nuevos/sobrescritos, variables, preserve aplicado, alias remapeados, placeholders sin resolver. Se construye al final del apply, cuando todos los cambios ya se calcularon. |
| `description` (descripción de la definición) | `--description` → **la del destino** (default) → la de la template solo si el destino no tiene |

La `description` de la template es la del **pipeline origen** — antes se
aplicaba tal cual al destino y quedaban textos ajenos como
`commitPropertiesRollback`. Ahora el destino conserva su propia descripción
y el comentario de revisión documenta el apply. En modo interactivo se
pregunta el comentario del PUT (vacío = el de la template o autogenerado).

#### Archivos generados por apply (siempre, incluso dry-run)

En `outcome/backups/template/`:

| Prefijo | Contenido |
|---|---|
| `ORIGEN_<srcId>-to-<dstId>_<nombre>_<ts>.yaml` | Template usada como origen |
| `BACKUP_DESTINO_<srcId>-to-<dstId>_<nombre>_<ts>.yaml` + `.json` | Estado previo del destino |
| `UPDATER_<srcId>-to-<dstId>_<nombre>_<ts>.yaml` | Payload final aplicado (post-merge + preserve + placeholders) con metadata `targetId`, `strategy`, `dryRun` |
| `EVIDENCIA_pipe_cd_template_<srcId>-to-<dstId>_<ts>.html` (en `outcome/reports/`) | **Reporte de evidencia**: toda la salida de consola (prompts y respuestas del modo interactivo incluidos), metadatos del run (org/proyecto/modo/parámetros), archivos generados y resultado (aplicado/dry-run/cancelado/error). Se escribe siempre al terminar — extract o apply, éxito o error. |

Todos los nombres llevan el segmento `<srcId>-to-<dstId>` (definitionId del
origen y del destino, ej. `3687-to-1899`) para trazabilidad. El srcId se
resuelve desde `--source-id`, `metadata.source.definition_id` de la template
o el dígito del nombre `pipe_cd_(full|updater)_<id>_*.yaml`; si no se puede
determinar queda `src` (`src-to-1899`). La evidencia omite el segmento cuando
no hay ids.

---

Todas las herramientas soportan el flag `--output` con tres formatos:

| Formato | Descripción |
|---|---|
| `json` | Archivo JSON con metadata + array de resultados |
| `csv` | Archivo CSV plano |
| `excel` | Archivo `.xlsx` con columnas coloreadas por estado/severidad |

Los archivos se guardan en `outcome/` con timestamp en el nombre:

```
outcome/
├── pr_master_report_20250320_142233.json
├── branch_policy_report_20250320_142233.xlsx
├── release_cd_health_20250320_142233.xlsx   ← incluye hoja "Pipeline Diagrams"
└── pipeline_drift_20250320_142233.xlsx      ← celdas de severidad coloreadas
```

### 13 · Release Deploy Check — opción 47 — `azdo_release_deploy_check.py`

Comparativo **release a instalar vs rollback** para un Pipeline CD. Complementa
la opción 26 (Pipeline History): en vez de revisar la evolución de la
definición, trabaja sobre los **releases** del pipeline y valida que el release
que se va a instalar sea coherente con su rollback antes del despliegue.

#### Flujo

1. Lista los últimos releases del pipeline (columna `PROD` marca los
   environments con nombre prod/prd/production; columna `COMMIT` = commit
   del artifact source repository) y pregunta:
   - **¿Cuál release se va a INSTALAR?** (número de lista, `Release-N` o id)
   - **¿Cuál es el release de ROLLBACK?** (no permite repetir el anterior)
2. Por cada release consulta sus **2 artifacts**: el del **BUILD** (CI:
   `build_id` = `version.id`, `No. compilación` = `version.name`) y el
   **SOURCE** (tipo Git = el artifact source repository:
   `definitionReference.repository` = repo real del componente y
   `version.id` = **commit de los fuentes**). El `sourceVersion` del
   artifact Build es el commit del repo del CI (`pipelines-projects`),
   que se muestra como referencia `Commit Artifact (CI)` cuando difiere.
   El **componente** = repo del source artifact (fallback: `artifact.name`
   limpio / prefijo).
3. Consulta el **build** (`_apis/build/builds/{id}`, api `7.2-preview.1`
   con fallback `7.1`) — es el que vincula todo: su sección
   **Repositories** (`build.sourceRepositories`) trae cada checkout por
   alias (`self` = repo del YAML CI, `sources` = repo fuente del
   componente, `archetype`, `properties`) con su `sourceVersion`. Del
   build se toman el **commit del repositorio sources** (comparado con
   el commit del source artifact del release → `Commit sources (build):
   ✔/✘`) y el **commit del repositorio properties** (commit de la
   compilación → `Commit Properties`). Si el build no expone
   `sourceRepositories`, el repo se resuelve por changes/prefijo. **Si el build no
   expone `sourceRepositories`**, el repo fuente se resuelve buscando el
   commit del release en `_apis/build/builds/{id}/changes` (cada change
   `location` trae `.../repositories/{repoId}/commits/{sha}` →
   `git/repositories/{repoId}`); y como último recurso, por la
   **convención de nombre** `_{repo}-{stack}-CI`: el repo es el prefijo
   `-` más largo de `artifact.name` limpio presente en los repos del
   proyecto (`oms-com-order-springboot-java17-…` → `oms-com-order`).
   `Nombre del componente` = repo fuente resuelto, con anotación
   `(CI: <artifact.name limpio>)` si difiere. El folder de properties se
   intenta con el nombre del repo y luego con cada prefijo del nombre.
4. Resuelve el **PR a partir del COMMIT** del repositorio fuente (el
   commit del source artifact Git): scan de PRs completados en ese repo
   cuyo **`lastMergeCommit`** (commit definitivo que aterrizó en la
   rama destino) coincida con el commit del release.
   `lastMergeSourceCommit`/`lastMergeTargetCommit` NO se comparan — un
   PR "parecido" puede compartirlos sin ser el que produjo el commit
   del release. El `sourceBranch` del build tampoco se usa — es el PR
   que disparó el CI en `pipelines-projects`. Muestra el **commit
   definitivo** contrastado con el commit del release
   (`Commit definitivo del PR: <sha> ✔/✘`) y el **link copiable**
   (`URL Pull Request: …/_git/{repo}/pullrequest/{id}`). Scan ampliado a
   200 PRs completados.
5. Lee la variable **`RELASE_ID`** (o `RELEASE_ID`) del release a instalar y
   la compara contra el release de rollback (por id numérico, con/sin ceros a
   la izquierda, o por nombre `Release-N`) → se muestra **en verde** si
   coincide, en rojo si no.
6. **Commit Properties** (folder del repo fuente en el repo de
   propiedades): para el release a instalar toma el **último** commit
   del folder `/{repo fuente}`; para el **rollback** lista los commits
   del folder y toma el que coincide con la **fecha de ejecución** del
   release (último commit en o antes de `createdOn`). Si el build expone
   el `sourceVersion` del repo properties (commit de la compilación), se
   contrasta con el del folder (✔/✘). El repo de propiedades se
   identifica desde el build; si no, autodetecta el repo cuyo nombre
   contenga `properties` (o `--properties-repo`).
7. Los releases con **más de 30 días** (`STALE_DAYS`) se muestran en
   color tenue en la tabla de selección (ya no son válidos).
8. Imprime el comparativo en el formato de evidencia (componente,
   organización, release, pipeline, URL `_releaseProgress`, compilación,
   commits, ruta del repo y `Excepto a`) + resumen de validaciones.

#### Argumentos CLI

| Arg | Default | Descripción |
|---|---|---|
| `--pat` | — | PAT (scopes: Release read + Code read + Build read) |
| `--org` | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `Cadena_de_Suministros` | Proyecto |
| `--definition-id` | — | **Obligatorio.** Id del pipeline CD |
| `--properties-repo` | autodetectar | Nombre del repo de propiedades |
| `--branch` | `master` | Rama para el commit del folder en properties |
| `--top` | `50` | Máx. releases a listar |
| `--debug` | off | Imprime respuestas HTTP con error |

#### Ejemplo

```bash
python azdo_release_deploy_check.py --pat "$PAT" --definition-id 1234
```

```
Nombre del componente: wms-sys-originalorder
Nombre Organización: Cadena de Suministros
Nombre del Release: Release-382
Pipeline de CD: wms-sys-originalorder-springboot-java17-GKE-WMS-CD
https://dev.azure.com/.../_releaseProgress?releaseId=61949&_a=release-pipeline-progress
No. compilación: 20261015.7
Commit Release: 9dad7445
Commit Properties: a16b06c8218bcf87cdbce61390578bbdda1480d1
Ruta del Repositorio en Azure: https://dev.azure.com/.../_git/wms-sys-originalorder
Excepto a: N/A
Variable RELASE_ID: 61344 ✔ coincide con el rollback
PR asociado: #4210 feat: ... ✔ commit coincide
```

### 14 · Production Pre-Install Validator — opción 48 — `azdo_prod_preinstall_validator.py`

Previene instalaciones fallidas al stage **Production**: identifica los
**Pull Requests a master ya aplicados** cuyo release tiene el pipeline CD
**en progreso o no instalado** en Production, y los pre-valida.

#### Flujo

1. Lista las definiciones CD (paralelo) y filtra las que tienen
   **artifact tipo Git en rama master** (`--master-branch`). Solo cuenta
   el artifact Git del **componente fuente** — un artifact Git de
   `properties` (alias/nombre con "properties") en master NO hace
   candidato al CD, y la rama se normaliza (`refs/heads/master` ≡
   `master`). Así un CD cuyo componente está en `develop` queda fuera
   aunque su repo de properties apunte a master.
2. Por CD toma los últimos `--top-releases` releases y aplica los
   **criterios de candidato** (`release_is_candidate`, idénticos en el
   listado y en el análisis):
   - **Trigger refs/heads/master**: la rama del artifact Git fuente del
     release (con el que se creó el release) es master.
   - **Production sin ejecutar**: el stage Production no tiene status
     terminal (succeeded/failed/canceled/rejected) ni deploySteps
     corridos — aún no se ha intentado instalar.
3. De cada release pendiente extrae: **Build artifact** (build id,
   número y rama `refs/pull/N/merge` → **PR a master**), **artifact Git**
   (repo componente + commit), variables (`RELEASE_ID` y
   `commitPropertiesRollback`).
4. Extrae los **logs de todas las tareas del stage Validator** (solo si
   existe / fue ejecutado) y evalúa las violaciones con la **misma
   lógica de la opción 44** (reglas `##[sev] [SEVERITY] RULE_*` con
   environment/variable/reason) más los **issues genéricos** de tarea
   (`##[warning] variable not found: …`).
5. Calcula el **health score del CD** (fórmula de la opción 3: recencia
   0-70 + estabilidad deploy 0-20 + estabilidad definición 0-10, rating
   🔴🟢🔵🟡🟠) y el **snapshot de stages** del release (estilo Deep Dive
   de la opción 5).
6. **Rollback**: resuelve el release apuntado por `RELEASE_ID` y extrae
   su build id, commit del artifact Git y commit de properties.

#### Tabla resultante

| Columna | Contenido |
|---|---|
| CD PIPELINE | nombre del pipeline CD |
| RELEASE | nombre + id del release pendiente |
| PR → MASTER | id y título del PR (desde `refs/pull/N/merge` del build; fallback por `lastMergeCommit` == commit Git) |
| REPO | repo componente |
| BUILD ID | build id + número de compilación |
| COMMIT GIT | commit del artifact type Git |
| SCORE | score health del CD (opción 3) |
| COMMIT PROPS | `commitPropertiesRollback` (o desde logs del Validator) |
| ROLLBACK | release + build id + commit Git + commit props del rollback |
| VALIDATOR | conteo de violaciones por severidad |
| PROD | status e intentos de Production |

Y dos tablas de detalle (sin fichas/paneles):

- **Detalle por release** — una fila por release con: snapshot de stages
  (Deep Dive compacto, `icono+status` por stage), Production
  (status+intentos), PR a master, build, commit Git, commit props,
  rollback completo (release + build id + commit Git + commit props) y
  estado del Validator.
- **Hallazgos del stage Validator** — una fila por hallazgo: release,
  severidad, regla (opción 44), stage/ambiente, variable, razón y detalle.

**Exportación por defecto**: `prod_preinstall_validator_<ts>.json` +
`.html` + `.xlsx` en `outcome/` — siempre, sin flags (filas planas con
todas las columnas: build, commits, score, rollback, stages, violaciones).

#### Argumentos CLI

| Arg | Default | Descripción |
|---|---|---|
| `--pat` | — | PAT (scopes: Release read + Code read + Build read) |
| `--org` | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | `Cadena_de_Suministros` | Proyecto |
| `--master-branch` | `master` | Rama del artifact Git del CD |
| `--prod-stage` | `Production` | Nombre del stage de producción |
| `--validator-stage` | `Validator` | Nombre del stage validador |
| `--top-releases` | `10` | Releases recientes a revisar por CD |
| `--threads` | `20` | Hilos para detalles de definiciones |
| `--debug` | off | Imprime errores HTTP |

#### Ejemplo

```bash
python azdo_prod_preinstall_validator.py --pat "$PAT"
```

---

### 15 · Permission & Access Auditor — opción 49 — `azdo_permission_audit.py`

**Objetivo:** auditoría de **solo lectura** de permisos efectivos a nivel
organización/proyecto/usuario sobre los recursos securizables — responde
"¿por qué un usuario que cambió de rol sigue pudiendo editar pipelines CD?"
explicando el **origen** de cada permiso (grupo heredante o ACE directa).

#### Recursos auditados

| Recurso | Namespace | Alcance |
|---|---|---|
| CD Release Pipelines | `ReleaseManagement` | proyecto + cada pipeline |
| CI Build Pipelines | `Build` | proyecto + cada pipeline |
| Repositorios Git | `Git Repositories` | proyecto + cada repo |
| Nivel Proyecto | `Project` | permisos del proyecto |

#### Cómo funciona

1. **Contexto**: `projectId` → scope descriptor del proyecto → usuarios y
   grupos del proyecto (Graph API paginado).
2. **Membresías** (paralelo con `--threads`): grupos transitivos por usuario
   (`direction=up`) y miembros por grupo (`direction=down`) — cadena de
   herencia completa (incluye usuarios "fantasma" no listados en el
   proyecto pero con acceso residual vía grupos o ACEs).
3. **ACLs**: `accesscontrollists/{ns}` con `token=raíz&recurse=true&
   includeExtendedInfo=true` → ACEs efectivas e heredadas por token.
4. **Identidades**: `subjectdescriptors` traduce identityDescriptor (ACE)
   → sujeto (usuario/grupo); se resuelven nombres vía Graph.
5. **Matriz efectiva** usuario×recurso: directo ∪ heredado de sus grupos,
   deny precede, cada bit con origen (`directa` | `grupo:<nombre>`).

#### Salidas

- **Vista por USUARIO**: usuario, email, grupos, recursos con acceso por
  tipo (CD/CI/REPO/PROYECTO), permisos clave, flag de esperado.
- **Vista por RECURSO**: cada pipeline/repo — qué usuarios pueden tocarlo,
  permiso máximo, vía de acceso y alertas de no-esperados.
- **`--user <email>`**: cadena de herencia + tabla recurso×permiso×origen.
- **`--compare a,b`**: diff de permisos efectivos entre dos usuarios con
  el origen que explica la diferencia.
- **`--expected-users`**: archivo o lista de emails — marca `⚠ NO ESPERADO`.
- JSON + HTML + Excel siempre en `outcome/` (rutas al final).

#### Argumentos

| Flag | Default | Descripción |
|---|---|---|
| `--user` | — | Deep dive de un usuario (email/nombre/descriptor) |
| `--compare` | — | `'a@x.com,b@x.com'` — diff entre dos usuarios |
| `--expected-users` | — | Archivo o lista CSV de emails permitidos |
| `--namespaces` | `release,build,git,project` | Acotar namespaces |
| `--definition-id` / `--repo` | — | Acotar a un pipeline/repo |
| `--threads` | `10` | Hilos para membresías/resolución |
| `--debug` | off | Errores HTTP |

#### Scopes de PAT (solo lectura)

Graph (read) · Security (read) · Identity (read) · Release (read) ·
Build (read) · Code (read).

Documentación completa en `docs/permision_azdo/`.

#### Ejemplo

```bash
# auditoría masiva (ambas vistas)
python azdo_permission_audit.py --pat "$PAT"

# por qué sigue editando este usuario
python azdo_permission_audit.py --pat "$PAT" --user exrol@dominio.com

# quién puede tocar el CD 1403
python azdo_permission_audit.py --pat "$PAT" --definition-id 1403

# comparar dos usuarios
python azdo_permission_audit.py --pat "$PAT" --compare "a@x.com,b@x.com"
```

---

### 16 · Release Diagnostic & Folio — opción 50 — `azdo_release_diagnostic.py`

**Objetivo:** a partir de **un `--release-id`** diagnosticar la coherencia
install↔rollback y generar el **folio Service Desk** copiable.

#### Qué hace

1. **Artifacts**: Build artifact (`build_id`, `build_number`, rama
   `refs/pull/N/merge`) + **Git source** (repo componente, commit, branch).
2. **Build ↔ PR**: `lastMergeCommit` del PR == commit del git source
   (fallback: scan de PRs completados por targetRefName).
3. **Log del stage Validator** (todas las tareas del último intento):
   **imagen a instalar / en producción** (`image actual|nueva`,
   `IMAGE_ACTUAL/NUEVA`, hosts de registry), **excepto-a**, detección de
   `kubectl apply` → instrucción *apply→delete*, y
   `commitPropertiesRollback` impreso en log.
4. **Variables**: `commitPropertiesRollback` y `RELEASE_ID`/`RELASE_ID`.
5. **Properties repo**: último commit del folder `/<componente>` (nombre
   del git source) en el repo properties → vs `commitPropertiesRollback`.
6. **Rollback**: repite todo sobre el release apuntado por `RELEASE_ID`.
7. **Comparativo lado a lado**: checks + veredicto `TODO EN ORDEN` /
   `REVISAR N`.
8. **Folio**: bloque literal (componente, URLs `_releaseProgress`,
   commits, build, properties, folio `N/A`, excepto, rollback o nota
   release-0, instrucción kubectl) + `.txt` en `outcome/` + exports
   JSON/HTML/Excel.

#### Argumentos

| Flag | Default | Descripción |
|---|---|---|
| `--release-id` | requerido | Release a diagnosticar |
| `--validator-stage` | `Validator` | Stage validador |
| `--properties-repo` | autodetect | Hint del repo de properties |
| `--branch` | `master` | Rama del repo properties |
| `--debug` | off | Errores HTTP |

Documentación en `docs/features/feat_diagnostic_release/`.

#### Ejemplo

```bash
python azdo_release_diagnostic.py --pat "$PAT" --release-id 62650
```

Exit code: `0` si TODO EN ORDEN, `1` si hay ítems a revisar.

---

### 17 · CD Variable Audit — opción 51 — `azdo_cd_variable_audit.py`

**Objetivo:** auditar el uso de variables en pipelines CD y validar la
tokenización del manifiesto contra el último release efectivo.

#### Qué hace

**Fase 1 — estática (por release definition):**

- **DEFINIDAS**: `definition.variables` (scope `release`),
  `environments[].variables` (scope `environment:<stage>`) y variables de
  `variableGroups` linkeados global y por stage (scope `group:<nombre>`;
  1 llamada a `/_apis/distributedtask/variablegroups`; secretas → `None`).
- **USADAS**: referencias `$(x)`, `#{x}#` y `variables['x']` en
  `deployPhases[].workflowTasks[].inputs` (todos los campos, recursivo),
  `deploymentInput.tasks[].inputs`, `condition` de tasks y **valores de
  otras variables** (referencias anidadas).
- **Clasificación**: `used` / `unused` (candidatas a `action: remove` con
  el template `pipe_cd_remove_variable.yaml`) / `group_unused` (sección
  aparte: expuestas por un group linkeado) / `unresolved` (referenciadas
  sin definición — quedan literales en runtime; excluye built-ins
  `Release.*`, `System.*`, `Agent.*`, `Build.*`, `Pipeline.*`…).
- Detecta tasks de **Replace Tokens** en la definición (por taskId,
  nombre de la task o displayName).

**Fase 2 — último release efectivo del stage (default `production`):**

- `release.variables`: valores realmente encolados → columna `in_release`.
- Logs de tasks que matchean `--task-patterns` (default
  `replacetoken|tokeniz|k8.?manifest|show.?manifest`):
  - tokens `#{x}#` / `$(x)` / `{{x}}` **sin renderizar** → `UNRENDERED_TOKENS`;
  - `variable not found: X` de replacetokens → `VAR_NOT_FOUND`.

#### Argumentos

| Flag | Default | Descripción |
|---|---|---|
| `--definition-ids` | `all` | ID(s), substring de nombre o `all` |
| `--stage-name` | `production` | Stage cuyos logs se auditan |
| `--all-stages` | off | Logs de **todos** los environments del último release |
| `--task-patterns` | `replacetoken\|tokeniz\|k8.?manifest\|show.?manifest` | Regex de tasks a auditar |
| `--no-logs` | off | Solo análisis estático (sin descargar logs) |
| `--threads` | `4` | Pipelines en paralelo |
| `--severity` | `NONE` | Filtro de severidad en el resumen |
| `--show-skipped` | off | Paneles de pipelines con error |
| `--output` | — | `json`/`csv`/`html`/`excel`/`both`/`all` extra en `outcome/` |

Salida por defecto en `outcome/`: JSON + HTML (vía `azdo_default_export`),
**`.xlsx` resumen** (mismo layout de filas del JSON) y **`.csv` detalle**
por variable/refs/tokens (columnas `DEFINITION_ID…STATE,NOTES`).

#### Ejemplo

```bash
python azdo_cd_variable_audit.py --definition-ids 3670
python azdo_cd_variable_audit.py --definition-ids "wms" --all-stages --no-logs
```

Exit code: `0` sin hallazgos ≥ MEDIUM, `2` si hay MEDIUM/HIGH/CRITICAL.

Tests: `scm/tests/unit/test_azdo_cd_variable_audit.py` (50).

---

### 18 · SCM Validator Remediator — opción 52

Descubre los **fallos del stage `Validador`** (alias `Validator`) de un pipeline
CD leyendo los logs del último deploy del stage. Si el último attempt está limpio,
**retrocede a intentos fallidos anteriores** del mismo release para capturar el
error real. Reutiliza todo el andamiaje del SCM Inspection Remediator (opción 44):
descubrimiento, captura de valores pendientes, edición de reglas, generación de
templates y `--redeploy`.

A diferencia de la opción 44, el stage Validador **no emite marcadores `[REGLA]`**:
el parser reconoce tres fuentes de error — `##[error]`/`##[warning]` (agente),
`##vso[task.logissue type=error;]` (emitido por `dist/main` del validador) y
líneas planas `ERROR:`/`fatal:`/`Error from server` — y las clasifica por firma:

| Firma | Regla | Remedio |
|---|---|---|
| `Input required: secureFile` | `VAL_SECUREFILE` | `update.tasks` → `inputs.secureFile` (def + release). El GUID se resuelve de: `--secure-file` (guid\|nombre), variable `SECURE_FILE_NAME`, el input ya configurado en la otra cara (definición↔release) o sugerencia por `artifact.nameSpace` |
| `VALIDADOR_REPO_URL`/`PAT_REPO no configurado` | `VAL_REPO_URL`/`VAL_PAT_REPO` | `update.variable_groups` → vincula el VG que provee las vars (prefiere `credenciales_validador`, id 904) |
| `Variable(s) requerida(s) vacía(s)/faltante(s): X` | `VAL_MISSING_VAR` | variable con valor capturado, o vincula el VG que la provee; si ya la provee un VG vinculado → manual (revisar el grupo) |
| `fatal:` git / `Fallo al clonar` | `VAL_REPO_CLONE` | manual (PAT_REPO/URL del VG). `fatal: destination path ... already exists` es **benigno** y se ignora |
| `deployments.apps "x" not found` | `VAL_DEPLOY` | manual (artifact.name/nameSpace o imagen no desplegada) |
| `Imagen NO existe en Harbor/AR/GCR` | `VAL_IMAGE` | manual |
| `No se encontró Release rollback` | `VAL_ROLLBACK` | manual |
| `Credenciales GIT vencidas` | `VAL_GIT_CREDS` | manual (rotar VG `Git` o recrear release rollback) |
| `Error from server`, `##[error]` genérico | `VAL_K8S`/`VAL_GENERIC` | manual |

**Soporte nuevo de engines** (creado para este remediator): `update.variable_groups`
con `action: add|remove` + `scope: release|environment` — **solo en opción 41**
(edita `definition.variableGroups` / `environments[].variableGroups`). En la
opción 42 **no aplica**: la API no permite agregar/quitar variable groups en un
release ya creado (snapshot de grupos al crear la instancia; VS403015/16/23),
por eso el template `release_validator_fix_*` no los emite — la remediación de
VGs requiere aplicar la definición y **crear un release nuevo**. El engine 42
reporta cualquier regla `variable_groups` recibida como error sin incluirla en
el PUT (así no tira los demás cambios válidos del mismo template).

**Templates generados** (en `outcome/`):

- `pipe_cd_validator_fix_<defId>_<ts>.yaml` — `update.variables` + `update.tasks`
  + `update.variable_groups` (opción 41).
- `release_validator_fix_<relId>_<ts>.yaml` — `update.global_vars` / `env_vars`
  (scoped por `search.stages`) + `update.tasks` (opción 42).

#### Uso

```bash
python scm_validator_remediator.py --interactive
python scm_validator_remediator.py --definition-id 3147 --dry-run
python scm_validator_remediator.py --definition-id 3147 --apply --target both \
    --release-id 64546 --redeploy
python scm_validator_remediator.py --definition-id 3147 \
    --secure-file "ar-sa-csc(CSC)-prod-001.json"   # nombre o GUID
python scm_validator_remediator.py --definition-id 3147 --vg 904   # vincula VG
python scm_validator_remediator.py --definition-id 3147 --set REGION=us-central1
```

Notas:

- El release guarda las tasks del stage en `deployPhasesSnapshot[].workflowTasks`
  (su `workflowTasks` propio suele venir vacío) — la inspección de tasks del
  release lee ambas fuentes.
- `--target release|both --apply` aplica el template sobre el snapshot del release
  (opción 42) y con `--redeploy` dispara el deploy del stage en ese release.
- Caso borde válido: si el error fue en un attempt viejo pero el snapshot actual
  ya está corregido (p. ej. `secureFile` ya configurado en def y release), la
  regla se omite y el hallazgo queda solo como línea informativa en "manuales".

Tests: `scm/tests/unit/test_scm_validator_remediator.py` (32).

---

### 19 · PR Abandoner — opción 1c

`azdo_pr_abandoner.py` abandona Pull Requests masivamente por IDs separados por coma.

> **Nota**: Azure DevOps no permite *eliminar* Pull Requests — la operación
> disponible es **abandonar** (`status=abandoned`). Un PR abandonado puede
> reactivarse después (PATCH `status=active`); los completados no.

#### Flujo

1. Parsea `--pr-ids` (csv, deduplica, valida enteros).
2. Resuelve cada PR con `GET {project}/_apis/git/pullrequests/{id}` (endpoint
   cross-repo — devuelve el `repository.id` dueño).
3. PRs `active` → `PATCH …/repositories/{repoId}/pullrequests/{id}` con
   `{"status": "abandoned"}`. `completed`/`abandoned` → skipped. IDs
   inexistentes → not-found.
4. Tabla Rich por PR + resumen (abandonados / dry-run / skipped / errores /
   no existen) + export JSON/HTML a `outcome/`.

#### Argumentos

| Argumento | Requerido | Default | Descripción |
|---|---|---|---|
| `--pat` | ✅ | — | Personal Access Token |
| `--org` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | — | `Cadena_de_Suministros` | Nombre del proyecto |
| `--pr-ids` | ✅ | — | IDs separados por coma (ej: `543879,529371`) |
| `--dry-run` | — | `false` | Solo muestra qué se abandonaría |
| `--yes` | — | `false` | No pedir confirmación antes de abandonar |

#### Uso

```bash
python azdo_pr_abandoner.py --pat <PAT> --pr-ids 543879,529371
python azdo_pr_abandoner.py --pat <PAT> --pr-ids 543879 --dry-run
```

Permisos PAT: `Code (Read & Write)`. Tests: `scm/tests/unit/test_pr_abandoner.py` (11).

---

### 20 · Secret.yaml Manager — opción 54

`azdo_secret_yaml_manager.py` gestiona el `secret.yaml` (Secret de Kubernetes)
de cada componente en el **repo de properties**, a partir de las variables
secretas del pipeline CD.

#### Menú

1. **Crear/actualizar** `/{componente}/secret.yaml` en las ramas
   `develop`/`QA`/`master` — recolecta las variables `isSecret:true` del CD
   (scope release + stage) **más las no-secretas cuyo nombre contiene
   `PASS`/`PASSWORD`/`PWD`/`TOKEN`/`API`/`KEY`/`USER`/`GSA`/`KSA`**,
   muestra preview y pide
   confirmación; backup del archivo previo en
   `outcome/secret_yaml_backup_*.yaml`.
2. **Validar variables** — matriz variable × rama (OK/FALTA).
3. **Validar tasks** — detecta si alguna task del CD ya lee `secret.ya?ml`.
4. **Reporte de cobertura** — **lista automáticamente todos los pipelines
   CD del proyecto** (no pide definitionIds; `--definition-ids` acota si se
   pasa) y muestra % por dimensión (repos / pipelines / archivos /
   vars-en-yaml / vars-con-valor). Todas las tablas incluyen la columna
   **REPOSITORIO** (nombre del repo Git del artifact = folder en properties).

#### Formato generado

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: <componente>
  namespace: <artifact.namespace>   # variable del CD; si no existe se pregunta
type: Opaque
stringData:
  API_KEY: ''
data:                              # vars con PASS / PASSWORD / TOKEN
  DB_PASS: ''
  AUTH_TOKEN: ''
```

- El **componente** se resuelve del artifact `type: Git` de la definición
  (`definitionReference.definition.name` → `repository.name` → `definition.id`
  vía lista de repos → `alias` sin `_`); el repo de properties se excluye.
- **Nunca** sobreescribe llaves existentes (en `stringData` ni en `data:`).
- AzDO no expone valores de variables secretas → esas llaves se crean
  vacías (`''`) para diligenciar manualmente. Las vars **no-secretas**
  matcheadas por nombre traen su **valor real**: plano en `stringData:` y
  **base64** en `data:` (requisito de K8s).

#### Argumentos

| Argumento | Requerido | Default | Descripción |
|---|---|---|---|
| `--pat` | — | `azdo.pat` de `scm/config.json` | Personal Access Token |
| `--org` | — | `azdo.organization_url` de config | URL de la organización |
| `--project` | — | `azdo.project` de config | Proyecto AzDO |
| `--action` | — | `menu` | `create`/`validate-vars`/`validate-tasks`/`report` |
| `--definition-ids` | — | se pregunta (en `report` lista **todos** los CDs del proyecto) | Ids separados por coma |
| `--branches` | — | `develop,QA` | Ramas destino de properties |
| `--namespace` | — | — | `metadata.namespace` si el CD no trae `artifact.namespace` |
| `--yes` | — | `false` | Aplicar sin confirmación |

#### Export

Cada ejecución guarda **JSON + HTML + Excel** en `outcome/` vía
`ExportManager` (mismo patrón que las demás opciones):
`azdo_secret_yaml_<accion>_<ts>.{json,html,xlsx}` con metadata, stats y
tabla filtrable.

Permisos PAT: `Code (Read & Write)` + `Release (Read)`. Tests: `scm/tests/unit/test_azdo_secret_yaml_manager.py` (34).

---

### 21 · Branches To Delete Resolver — opción 55

`azdo_branches_to_delete.py` genera el JSON con estructura
`branches_to_delete` a partir del nombre del repositorio y la lista de ramas.
Cada rama se resuelve a su `commit_id` (`objectId`) — la entrada típica para
borrar ramas con la **Update Refs API** de AzDO (`POST …/refs` con
`newObjectId = 0000…`).

#### Flujo

1. `GET _apis/git/repositories` → resuelve el nombre del repo (`--repo`
   exacto o substring único, case-insensitive).
2. `GET …/repositories/{id}/refs?filter=heads/` → **una sola llamada por
   repo** → mapa `rama → {name real, commit_id}`.
3. Filtra por la lista pedida (match case-insensitive, el `name` en el JSON
   sale con el case real de la API); las no encontradas se reportan como
   advertencia.
4. Escribe `outcome/branches_to_delete_<ts>.json` (o `--out <ruta>`) e
   imprime el JSON por stdout (omitible con `--quiet`).

#### Salida

```json
{
    "organization": "Coppel-Retail",
    "project": "Cadena_de_Suministros",
    "repositories": [
        {
            "name": "ps-om-com-orful-fulfillmentrequest-outbox",
            "branches_to_delete": [
                {"name": "feature/x", "commit_id": "8a16…"},
                {"name": "task/y",    "commit_id": "74ba…"}
            ]
        }
    ]
}
```

#### Argumentos

| Argumento | Requerido | Default | Descripción |
|---|---|---|---|
| `--pat` | — | `azdo.pat` en config.json | PAT con permiso `Code (Read)` |
| `--org` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` | — | `Cadena_de_Suministros` | Nombre del proyecto |
| `--repo` / `-r` | — | se pregunta | Repositorio (exacto o substring único) |
| `--branches` / `-b` | — | se pregunta | Ramas separadas por coma |
| `--input` / `-i` | — | — | JSON multi-repo: `[{"name":"r","branches":[…]}]` o `{"repositories":[…]}`; también acepta re-input de un output previo |
| `--out` / `-o` | — | `outcome/` | Ruta del JSON de salida |
| `--strict` | — | `false` | Exit 1 si alguna rama no se encontró |
| `--quiet` | — | `false` | No imprimir el JSON por stdout |

#### Uso

```bash
# Un repo + lista de ramas
python azdo_branches_to_delete.py --repo ps-om-com-x --branches "feature/a,task/b"

# Multi-repo desde archivo
python azdo_branches_to_delete.py --input plan.json

# Interactivo (pregunta repo y ramas)
python azdo_branches_to_delete.py
```

Permisos PAT: `Code (Read)`. Tests: `scm/tests/unit/test_azdo_branches_to_delete.py` (17).

---

### 22 · Release Profile Generator — opción 56

`azdo_release_profile_generate.py` genera un **`profile_<app>.yaml`** (perfil
DevSecOps) analizando un **Release ID "golden"** — un release que hoy despliega
bien se convierte en la referencia del perfil. El YAML resultante es el insumo
de la opción 57 (validador de perfil). Formato completo:
[`docs/checking_nota/profile_api_template.yaml`](../../docs/checking_nota/profile_api_template.yaml).

#### Qué infiere del release

| Bloque | De dónde |
|---|---|
| `profile.id`/`title` | tokens distintivos del nombre del pipeline (runtime/team/cloud + sufijo `-CD`) |
| `match[]` | regex del nombre, vars distintivas (`gke*`/`ksa*`/`artifact.*`/secureFile), stage `Validator`\|`Validador`, artifact `properties_git`, `RELEASE_ID` |
| `require_stages` | stages funcionales = environments − infra (`SCM Inspection`, `Validator`/`Validador`, `*Rollback`, `Dispacher-*`) |
| `checks[]` | vars release (`not_empty`/`none_true` override), vars env (en todos → `same_across_stages` o `not_empty_all`; patrón secreto → `is_secret_all`), Validator (exists/ran/errors/imágenes), tasks (`present_in_all`, `max` inline, `empty` cmds externos, `input_equals_var`, `ordered_before`), artifacts+PR, properties repo, `inspection_rules`/`no_violations`, comparativo y folio |
| `fix{}` | `set_variable` / `parity_variable` / `mark_secret` / `block_override` / `redeploy_stage` / `manual` |
| `metadata.inference_warnings` | vars vacías en el origen o presentes solo en algunos stages — decisión humana |

#### Flujo

```bash
python azdo_release_profile_generate.py --release-id 65385
python azdo_release_profile_generate.py --release-id 65385 \
    --profile-id oms-api --out scm/azdo/profiles/oms-api.yaml
python azdo_release_profile_generate.py --interactive   # pide Release ID
```

Salida: `outcome/profile_<slug>_<ts>.yaml` (o `--out`) + resumen en consola
(checks por sección, fixes, warnings). Revisar y refinar antes de mover a
`scm/azdo/profiles/` (ver [`profiles/README.md`](profiles/README.md)).

Tests: `scm/tests/unit/test_azdo_release_profile_generate.py` (22).

---

### 23 · Release Profile Check — opción 57

`azdo_release_profile_check.py` valida un **Release ID** contra un perfil
YAML (`scm/azdo/profiles/<id>.yaml` — el generado por la opción 56): detecta
qué perfil aplica, pide confirmarlo, evalúa los `checks[]` y reporta si el
release cumple al 100% el perfil o qué debe organizarse.

#### Flujo

```
Release ID → contexto (reusa diagnose_release de la opción 50: validator,
             properties repo, PR, artifacts + tasks/env del snapshot)
    → score_profiles (reglas match del YAML rankean candidatos)
    → menú de perfiles (top-3 + ruta propia; --profile omite el menú)
    → require_stages (si no aplica → exit 3, no falla todo)
    → evaluate checks → score % + tabla por severidad con fix por falla
    → opcional --fix-template → yaml de reglas (formato opción 42)
```

#### Fuentes de check (`source`) y operadores

| source | Datos | Operadores |
|---|---|---|
| `release_variable` | vars del snapshot release (con `isSecret`/`allowOverride`) | `not_empty(_all)`, `equals`, `equals_value` (`$(release_id)`/`$(VAR)`), `none_true` (flag), `regex_match`, `one_of`, `exists` |
| `definition_variable` | vars de la definición (GET lazy) | igual que release_variable |
| `env_variable` | vars por stage; `stages: functional` excluye SCM Inspection/Validator/Validador/Rollback/Dispacher | `not_empty_all`, `same_across_stages`, `is_secret_all` (`name`/`names`/`name_regex`), `exists` |
| `stage` | presencia de stages | `exists`, `exists_any` |
| `validator_log` | `validator_ran/errors`, `install/prod_image`, `excepto`, `kubectl_apply` | `equals`, `empty`, `not_empty`, `all_present`, `exists` |
| `artifact` | kinds `build`/`git`/`properties_git`/`source_git` | `exists`, `not_exists` |
| `properties_repo` | `props_branch/evaluable/match/repo_name/folder_commit` | `equals`, `exists`, `not_empty` |
| `pr` | `pr_matches`, `pr`, `pr_commit`, `pr_url` | `equals`, `exists`, `not_empty` |
| `stage_tasks` | tasks del snapshot por stage: nombre, inputs, largo script inline, comandos externos, orden | `present_in_all`, `max`, `empty` (external_commands), `input_equals_var`, `ordered_before` |
| `inspection_rules` | violaciones del último run del stage SCM Inspection (parse_log del remediator, lazy) | `no_violations` por `rules[]` + `stages` |
| `comparativo` | paridad de tasks install↔rollback por nombre | `equals` |
| `folio` | campos requeridos presentes en el diagnóstico | `all_present` |

Cada check lleva `rule:` opcional para alinearlo con la regla del inspector
(`RULE_1_SECRET`, `STAGE_VARIABLES`, `SECURITY_SCAN`…) — trazabilidad con lo
que el stage reporta en AzDO.

#### Exit codes (apto para gate CI)

| Código | Significado |
|---|---|
| `0` | 100% de los checks evaluados |
| `1` | fallas solo MEDIUM/LOW |
| `2` | fallas HIGH o score < `--threshold` |
| `3` | perfil no aplicable (require_stages incumplidas) |

`warn`/`skip` no penalizan el score; `--strict` los convierte en fail.

#### Uso

```bash
python azdo_release_profile_check.py --release-id 65385
python azdo_release_profile_check.py --release-id 65385 \
    --profile springboot-java21-oms-gcp      # sin menú (CI)
python azdo_release_profile_check.py --list-profiles
python azdo_release_profile_check.py --release-id 65385 \
    --fix-template --dry-run               # yaml de reglas → opción 42
python azdo_release_profile_check.py --release-id 65385 \
    --strict --threshold 90
python azdo_release_profile_check.py --release-id 65385 \
    --profile oms-api --set props_branch=develop --inputs ovr.yaml
```

#### Herencia (`extends:`) e inputs (`$(input.*)`)

```yaml
profile:
  id: springboot-java21-oms-gcp
  extends: springboot-generic-gcp          # id del dir o ruta al yaml

inputs:
  props_branch: master                     # default — $(input.props_branch)

checks:
  - id: GEN-PROP-001                       # mismo id → sobreescribe el
    assert: {operator: equals, value: develop}   # check del base
```

- **`extends`** hereda `match`/`require_stages`/`inputs`/`checks` del base
  (recursivo, con detección de ciclos). Un check del hijo con el mismo `id`
  reemplaza al del base conservando su posición; ids nuevos se añaden.
- **`inputs`** parametriza el perfil: `$(input.<nombre>)` se resuelve en
  cualquier `args`/`assert`/`fix`. Override por CLI con `--set k=v`
  (repetible) o `--inputs <yaml>`.
- Semilla incluida: [`profiles/springboot-generic-gcp.yaml`](profiles/springboot-generic-gcp.yaml)
  (12 checks comunes de API Spring Boot en GKE).

#### Gate en CI/CD

```yaml
# azure-pipelines gate — bloquea si el release incumple el perfil
- script: python scm/azdo/azdo_release_profile_check.py
    --release-id $(RELEASE_ID) --profile oms-api
    --strict --threshold 90
  displayName: 'Release profile gate'
```

Export: `outcome/release_profile_check_<ts>.{json,html}` vía
`azdo_default_export`. `--fix-template` traduce `set_variable`,
`parity_variable`, `mark_secret`, `block_override` y `remove_variable` de las
fallas a reglas del remediator (`release_inspection_fix_<relId>_<ts>.yaml`).

Tests: `scm/tests/unit/test_azdo_release_profile_check.py` (46).

### 24 · CI YAML Updater (local) — opción 58

`azdo_ci_yaml_update.py` edita en lote los `.yml` de pipelines CI ya clonados en
el repo local de definiciones (sin API). **Solicita la ubicación del repo** si
no se pasa `--repo-root` (sugerencia: `../cds_pipelines-projects`; las rutas
relativas se resuelven desde el cwd y luego como sibling del toolbox) y recorre
uno a uno los paths de `--files` separados por coma — relativos al repo,
absolutos, o solo el **nombre del pipeline** (busca `**/<nombre>.yml`, con o
sin sufijo `-CI`, match único). Aplica dos transformaciones:

1. **Remueve todo lo que está entre `parameters:` y su hijo `component:`** —
   los bloques condicionales `${{ if ... }}:` / `${{ else }}:` de
   `scArtifactRegistry` (simples y anidados), comentarios y líneas en blanco.
   Solo actúa sobre bloques `parameters:` que tienen `component:` como hijo
   directo; el resto queda intacto.
2. **Reasigna `harborProject`** a `'cadena_de_suministros'` (`--harbor-from`
   csv o `*` para cualquier valor —default—, `--harbor-to`) preservando
   indentación y comentarios de línea.

```bash
# interactivo: pide repo y archivos
python azdo_ci_yaml_update.py

# simulación con args (default — diff por archivo, no escribe)
python azdo_ci_yaml_update.py --files "AWS/WMS/a.yml,GCP/x/b.yml" \
    --repo-root ../cds_pipelines-projects

# aplicar + flags de control
python azdo_ci_yaml_update.py --files "..." --apply \
    --no-params-cleanup --no-harbor --full-diff
```

Preserva BOM y fin de línea (CRLF/LF) por archivo. `--apply` escribe en sitio;
el diff/commit quedan en tu repo local (`git diff` como respaldo).

Al final genera un **summary** en `outcome/ci_yaml_update_<ts>.md` (tabla por
archivo: líneas removidas y harbor actualizados, no-encontrados, errores) e
imprime en consola el **comentario de commit sugerido** listo para copiar —
subject `chore(ci-yaml): ...` + body con la lista de archivos y sus stats.

Tests: `scm/tests/unit/test_azdo_ci_yaml_update.py` (24).

---

### 25 · Release Branch Cleanup — opción 59

`azdo_release_branch_cleanup.py` aplica una política de retención sobre las
ramas `release/release-*` de cada repositorio del proyecto: las lista de
**mayor a menor** (orden natural/semver — `1.0.10` > `1.0.9`), conserva las N
más nuevas (`--keep`, default 2) y elimina las más antiguas vía **Update Refs
API** (`POST …/refs` con `newObjectId = 0000…`, un batch por repo).

```
release/release-1.0.7  ┐ conservadas (--keep 2)
release/release-1.0.6  ┘
release/release-1.0.5  ┐ eliminadas
release/release-1.0.0  ┘
```

#### Flujo

1. `GET _apis/git/repositories` → scope `--repos`: `all` (default) o nombres
   separados por coma (exacto case-insensitive o substring único).
2. `GET …/repositories/{id}/refs?filter=heads/<pattern>` → una llamada por
   repo, en paralelo (`--workers`, default 16).
3. Ranking descendente por orden natural; las primeras `keep` se conservan;
   `isLocked` y el `defaultBranch` fuera del keep se **omiten** y el resto
   queda marcado para borrar.
4. **Dry-run por defecto** — muestra la tabla keep/delete sin tocar nada.
   `--apply` pide confirmación (`--yes` la omite) y borra en un solo POST por
   repo con `oldObjectId` = commit actual.
5. `--emit-json` genera los JSON `branches_to_delete` **más** el reporte:
   - `branches_to_delete_<ts>.json` — formato puro de la **opción 55**
     (`{organization, project, repositories:[{name, branches_to_delete:
     [{name, commit_id}]}]}`), entrada directa del procesador de borrado
     / Update Refs API. `--out` fija el nombre base. Si los repos superan
     `--chunk-size` (default **100**, 0 = un solo archivo) se divide en
     `branches_to_delete_<ts>_part<N>.json` — máx. N repos por parte, cada
     una un input válido para el procesador.
   - `release_branch_cleanup_summary_<ts>.json` (o `<stem>_summary.json`
     junto a `--out`) — reporte completo: `{organization, project, pattern,
     keep, summary:{repos_scanned, repos_with_pattern, repos_in_payload,
     branches_found, branches_kept, branches_skipped, branches_to_delete},
     repositories:[{name, branches_found, branches_detail:[{rank, name,
     action, commit_id}], branches_to_delete:[...]}]}`.
   Además imprime el `summary` en consola junto al panel de resumen.
   (El detalle va en `branches_detail`, nunca `branches`, para no romper
   el parser de la opción 55.)
6. Reporte Rich + export `outcome/release_branch_cleanup_<ts>.{json,html}`.

En el launcher (`tools.py`, opción 59) hay submenú: **[1]** dry-run,
**[2]** borrado real, **[3]** generar los JSON (branches_to_delete formato
opción 55, particionado en archivos de N repos — pregunta el tamaño,
default 100 — + reporte completo con summary), **[4]** CLI.

#### Argumentos

| Argumento | Requerido | Default | Descripción |
|---|---|---|---|
| `--pat` | — | `azdo.pat` en config.json | PAT con permiso `Code (Read & Write)` |
| `--org` / `-g` | — | `https://dev.azure.com/Coppel-Retail` | URL de la organización |
| `--project` / `-p` | — | `Cadena_de_Suministros` | Nombre del proyecto |
| `--repos` / `-r` | — | `all` (se pregunta) | `all`/`todos`/`*` o nombres csv |
| `--pattern` | — | `release/release-` | Prefijo de ramas a evaluar |
| `--keep` / `-k` | — | `2` | Ramas más nuevas a conservar |
| `--workers` / `-w` | — | `16` | Workers del escaneo paralelo |
| `--apply` | — | `false` | Ejecuta el borrado real |
| `--yes` / `-y` | — | `false` | Omite la confirmación del borrado |
| `--emit-json` | — | `false` | Emite los JSON `branches_to_delete` (formato opción 55) + reporte completo del escaneo, sin borrar |
| `--out` / `-o` | — | `outcome/` | Ruta base del JSON `branches_to_delete` (el summary va como `<stem>_summary.json`) |
| `--chunk-size` | — | `100` | Repos por archivo `branches_to_delete`; si se supera genera `_part1/_part2/...` (0 = un solo archivo) |
| `--quiet` | — | `false` | No imprimir la tabla detallada ni el JSON |

#### Uso

```bash
# Dry-run sobre todos los repos del proyecto
python azdo_release_branch_cleanup.py

# Dry-run solo en dos repos (nombres separados por coma)
python azdo_release_branch_cleanup.py --repos "ps-om-com-x,wms-front"

# Borrado real conservando 3 ramas (pide confirmación)
python azdo_release_branch_cleanup.py --keep 3 --apply

# Sin confirmación (CI / scripts)
python azdo_release_branch_cleanup.py --apply --yes

# Generar los JSON: branches_to_delete (input opción 55 / Update Refs API,
# particionado en archivos de 100 repos) + reporte completo con summary
python azdo_release_branch_cleanup.py --emit-json

# Partición custom: archivos de 50 repos; 0 = un solo archivo
python azdo_release_branch_cleanup.py --emit-json --chunk-size 50
```

Permisos PAT: `Code (Read & Write)` (`Code (Read)` basta para dry-run y
`--emit-json`). Tests: `scm/tests/unit/test_azdo_release_branch_cleanup.py` (30).

Exit code: `0` ok (dry-run o borrado sin errores), `1` algún borrado falló,
`2` error de config/args.

---

## API REST de Azure DevOps

| Recurso | Versión API |
|---|---|
| Repositorios / PRs / Políticas | `7.1` |
| Release Definitions | `7.2-preview.4` |
| Releases (instancias) | `7.2-preview.8` |

**URL base:** `https://vsrm.dev.azure.com/{org}/{project}/_apis/release/...`  
*(Las herramientas de release reemplazan `dev.azure.com` → `vsrm.dev.azure.com` automáticamente)*

---

## Resolución de problemas

| Síntoma | Causa probable | Solución |
|---|---|---|
| `401 Unauthorized` | PAT inválido o expirado | Regenera el PAT en AzDO → User Settings → Personal Access Tokens |
| `403 Forbidden` | PAT sin permisos suficientes | Revisa la tabla de permisos por herramienta |
| `Sin release definitions` | Proyecto incorrecto | Verifica `--org` y `--project` |
| `Sin releases ejecutados` | Pipeline nuevo sin historial | Es esperado; se reporta como `"Sin releases ejecutados"` |
| `Tasks: snapshot no disponible` | Release muy antiguo sin `workflowTasks` en el snapshot | Solo aplica a la dimensión F del Drift Analyzer; las demás dimensiones funcionan normalmente |
| `pip install pandas openpyxl` en consola | Dependencias no instaladas | Ejecuta `pip install -r requirements.txt` o usa `tools.py` |

---

## Generación de distribución

El script `make_dist.ps1` (ubicado en la raíz de `devsecops-toolbox/`) empaqueta todos los archivos del proyecto en un ZIP distribuible.

```powershell
# Uso basico
.\make_dist.ps1

# Con carpeta de salida personalizada y lista de excluidos
.\make_dist.ps1 -OutputDir "C:\entregas" -ShowExcluded

# Generar ZIP y publicar release en GitHub
.\make_dist.ps1 -GitHubPublish -ReleaseTag "v1.4.0" -GitHubToken "ghp_xxxx"

# Con titulo, notas y modo draft
.\make_dist.ps1 -GitHubPublish -ReleaseTag "v1.4.0" -ReleaseTitle "Release 1.4.0" -ReleaseNotes "Cambios incluidos..." -Draft

# El token puede venir de una variable de entorno
$env:GITHUB_TOKEN = "ghp_xxxx"
.\make_dist.ps1 -GitHubPublish -ReleaseTag "v1.4.0"
```

**Parametros de GitHub Release:**

| Parametro | Requerido | Descripcion |
|---|---|---|
| `-GitHubPublish` | Para publicar | Activa el flujo de publicacion en GitHub |
| `-ReleaseTag` | Si usa `-GitHubPublish` | Tag de version (ej: `v1.4.0`) |
| `-GitHubToken` | Si no hay `GITHUB_TOKEN` | PAT con scope `Contents: Read and Write` |
| `-ReleaseTitle` | No | Titulo del release (default: mismo que el tag) |
| `-ReleaseNotes` | No | Descripcion / changelog del release |
| `-Draft` | No | Crear como borrador (no visible publicamente) |
| `-Prerelease` | No | Marcar como pre-release |

> El repositorio `owner/repo` se detecta automaticamente desde `git remote get-url origin`.

**Exclusiones automáticas:**

| Categoría | Excluido |
|---|---|
| Control de versiones | `.git/`, `.github/` |
| Secretos | `config.json` (se incluye `config.json.template`) |
| Entornos Python | `.venv/`, `venv/`, `__pycache__/`, `*.pyc` |
| Resultados | `outcome/` (logs, reportes, ZIPs anteriores) |
| IDE / sistema | `.vscode/`, `.windsurf/`, `*.log` |
| Office | `*.xlsx`, `*.docx` |

El ZIP se genera en `outcome/devsecops-toolbox_dist_<YYYYMMDD_HHMMSS>.zip`.

---

## Autor

**Harold Adrian** — DevSecOps Toolbox  
API Reference: [Azure DevOps REST API v7.2](https://learn.microsoft.com/en-us/rest/api/azure/devops/?view=azure-devops-rest-7.2)

---

## Historial de cambios

| Fecha | Versión | Cambio | Archivos afectados |
|---|---|---|---|
| 2026-12-23 | 1.9.148 | **Opción 59: partición de `branches_to_delete` en archivos de N repos** — nuevo `--chunk-size` (default **100**, 0 = un solo archivo): si los repos del payload superan el tamaño se generan `branches_to_delete_<ts>_part<N>.json` (o `<out_stem>_part<N>.json` con `--out`), máx. N repos por parte, cada una con el schema puro de la opción 55 — input independiente del procesador de borrado. El submenú opción 3 pregunta "Repositorios por archivo JSON" (default 100). `write_emit_files` ahora devuelve la lista de paths de borrado + el summary. cleanup v1.0.4, tools v1.8.65. Tests: +4 (30) | `scm/azdo/azdo_release_branch_cleanup.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_branch_cleanup.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-23 | 1.9.147 | **Opción 59: `--emit-json` ahora escribe 2 archivos** — `write_emit_files` genera `branches_to_delete_<ts>.json` (formato **puro** opción 55, `build_delete_payload`, input directo del procesador de borrado / Update Refs API; `--out` fija su ruta) **y** `release_branch_cleanup_summary_<ts>.json` (o `<stem>_summary.json` junto a `--out`) con el reporte completo (metadata + `summary` de conteos + `branches_detail` por repo). Además imprime el `summary` JSON en consola antes del panel. cleanup v1.0.3. Tests: +4 (26) | `scm/azdo/azdo_release_branch_cleanup.py`, `scm/tests/unit/test_azdo_release_branch_cleanup.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-23 | 1.9.146 | **Opción 59: `--emit-json` con reporte completo + summary en consola** — `build_cleanup_payload` reemplaza `build_delete_payload`: el JSON ahora trae metadata (`organization`, `project`, `pattern`, `keep`), `summary` con conteos (`repos_scanned`, `repos_with_pattern`, `repos_in_payload`, `branches_found`, `branches_kept`, `branches_skipped`, `branches_to_delete`) y por repo `branches_found` + `branches_detail[{rank, name, action, commit_id}]` (lista ordenada mayor→menor con la acción de cada rama); `branches_to_delete` conserva el schema de la opción 55 (el detalle va en `branches_detail`, nunca `branches` — la opción 55 la leería como strings y fallaría). Test nuevo verifica compat con `normalize_spec` de la 55. Modo emit ahora imprime el resumen con conteos de repos/ramas. cleanup v1.0.2. Tests: +2 (22) | `scm/azdo/azdo_release_branch_cleanup.py`, `scm/tests/unit/test_azdo_release_branch_cleanup.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-23 | 1.9.145 | **Opción 59: submenú + `--emit-json` (JSON formato opción 55)** — la opción 59 pasa de prompts genéricos a submenú en el launcher: **[1]** dry-run, **[2]** borrado real, **[3]** generar JSON `branches_to_delete` (`{organization, project, repositories:[{name, branches_to_delete:[{name, commit_id}]}]}` — mismo schema de la opción 55, reutilizable como su `--input`), **[4]** CLI directa. Nuevo flag `--emit-json` + `--out` en el script: con las ramas marcadas `delete` emite `outcome/branches_to_delete_<ts>.json`. Fix adicional: bootstrap UTF-8 de stdout/stderr (los emojis rompían en consolas cp1252/pipe). release_branch_cleanup v1.0.1, tools v1.8.64. Tests: +3 (20) | `scm/azdo/azdo_release_branch_cleanup.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_branch_cleanup.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-23 | 1.9.144 | **Nueva opción 59 (azdo): Release Branch Cleanup** — `azdo_release_branch_cleanup.py` aplica retención sobre ramas `release/release-*` por repo: las lista de mayor a menor (orden natural/semver), conserva las N más nuevas (`--keep`, default 2) y elimina las antiguas vía Update Refs API (`POST …/refs` `newObjectId=0000…`, un batch por repo). Scope `--repos all` (default) o nombres csv (exacto/substring único); protege `isLocked` y `defaultBranch`; **dry-run por defecto**, `--apply` con confirmación (`--yes` la omite); escaneo paralelo `--workers`; export JSON+HTML. Complementa la opción 55 (que solo genera el JSON de borrado). Launcher con prompts para repos/pattern/keep/apply/yes. release_branch_cleanup v1.0.0, tools v1.8.63. Tests: +17 | `scm/azdo/azdo_release_branch_cleanup.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_branch_cleanup.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-22 | 1.9.143 | **Opción 58: summary + comentario de commit al final** — tras procesar los archivos, genera `outcome/ci_yaml_update_<ts>.md` (modo, repo, tabla por archivo con líneas removidas/harbor, no-encontrados, errores) e imprime en consola el comentario de commit sugerido (`chore(ci-yaml): remover bloque scArtifactRegistry ... y harborProject='cadena_de_suministros' en N archivo(s)` + body con stats por archivo), listo para copiar al commitear en el repo de pipelines. ci_yaml_update v1.0.2. Tests: +4 (24) | `scm/azdo/azdo_ci_yaml_update.py`, `scm/tests/unit/test_azdo_ci_yaml_update.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-21 | 1.9.142 | **Setup wizard: no corrompe azdo ni falso-error por secciones skippeadas** — `AzdoStep` re-pregunta la org si queda vacía (Enter generaba `organization_url = "https://dev.azure.com/"` roto — raíz del fallo "no se pudieron obtener repositorios") y `validate` la rechaza; `ConfigValidator` ignora placeholders `<TU_*>` en dicts `enabled: false` (secciones skippeadas y sub-features como notifications) y además valida que `azdo.organization_url` traiga nombre de org; al hacer skip de un paso opcional la sección queda `enabled: false` (antes quedaba enabled con placeholders y el resumen mostraba ✅ engañoso, p.ej. AWS). setup v1.8.34. Tests: +5 (76) | `scm/setup/steps/azdo_step.py`, `scm/setup/wizard.py`, `scm/setup/validators/config_validator.py`, `scm/setup/test_setup_wizard.py`, `scm/setup/__init__.py` |
| 2026-12-21 | 1.9.141 | **Fix org malformada en config ("https://dev.azure.com/" sin nombre)** — `ask_common_params` (launcher) y `azdo_branches_to_delete.load_config` reconstruyen la URL con `azdo.organization` cuando `organization_url` no trae org; opción 55 fallaba con "no se pudieron obtener repositorios" por URL `dev.azure.com//<proyecto>`. El valor real en config.json también corregido a `Coppel-Retail`. tools v1.8.62, branches_to_delete v1.0.1 | `scm/azdo/tools.py`, `scm/azdo/azdo_branches_to_delete.py` |
| 2026-12-21 | 1.9.140 | **Opción 58: resolución robusta de repo-root y paths** — `--repo-root` relativo se resuelve desde el cwd y luego como sibling del toolbox (`<repos-publics>/<spec>` y por basename), así `../cds_pipelines-projects` y `cds_pipelines-projects` funcionan corriendo desde el launcher (cwd `scm/azdo`) o cualquier subcarpeta — antes fallaba con "No existe el directorio". `--files` ahora resuelve también por nombre dentro del repo: agrega `.yml`/`.yaml`, quita sufijo `-CI` del token y busca `**/*token*.yml` único (muestra `token → ruta\real`). ci_yaml_update v1.0.1. Tests: +2 (20) | `scm/azdo/azdo_ci_yaml_update.py`, `scm/tests/unit/test_azdo_ci_yaml_update.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-21 | 1.9.139 | **Nueva opción 58: CI YAML Updater (local)** — `azdo_ci_yaml_update.py` edita en lote los `.yml` de pipelines CI del repo local de definiciones (solicita `--repo-root` si falta; `--files` con paths csv, también interactivos). Remueve todo lo que está entre `parameters:` y su hijo `component:` (condicionales `${{ if/else }}` de scArtifactRegistry —simples y anidados—, comentarios y blancos; solo bloques parameters: con component: directo) y reasigna `harborProject` a `cadena_de_suministros` (`--harbor-from` csv o `*`, `--harbor-to`) preservando comentarios. Sin API; dry-run con diff por default, `--apply` escribe en sitio preservando BOM/CRLF. v1.0.0, tools v1.8.61. Tests: +18 | `scm/azdo/azdo_ci_yaml_update.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_ci_yaml_update.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-21 | 1.9.138 | **Opción 14: fix columnas vacías (modifiedDate/processType/yamlFilename/repository*/defaultBranch)** — el list call `build/definitions` devolvía `BuildDefinitionReference` shallow (sin `process`/`repository`/`modifiedDate`); `includeAllProperties=true` devuelve la definición completa en la misma llamada. Mismo fix en health_score (opción 16, fallback cache-less) y pipeline_status (`ultima_act`). Requiere `--force-refresh` una vez por el cache `ci_raw_*.json`. ci_detailed v1.0.2, health_score v1.0.2, pipeline_status v1.8.34 | `scm/azdo/cicd_inventory_ci_detailed.py`, `scm/azdo/cicd_inventory_health_score.py`, `scm/azdo/cicd_pipeline_status.py` |
| 2026-12-20 | 1.9.136 | **Opción 57: cierre del catálogo de operadores + fix-template a definición** — implementados `contains`/`not_contains` (substring o elemento de lista; en `stage_tasks` = alguna task cuyo `field` contiene `value`) y `gt`/`lt` (comparación numérica; en `stage_tasks` = existe task con `field` > / < `value`) vía helper `_eval_scalar` compartido por `release_variable`/`definition_variable`/`validator_log`/`properties_repo`/`pr` — los 4 operadores diseñados en `docs/checking_nota/02_DISENO.md` §3 que faltaban. `--fix-template` ahora acepta `--target {release,definition,both}` + `--definition-id` (default: la del release): además del yaml de release (opción 42) emite `pipe_cd_inspection_fix_<defId>.yaml` (formato opción 41, reusando `generate_template` del remediator). Nuevo perfil semilla `profiles/springboot-java21-oms-gcp.yaml` — `extends` del genérico con match OMS/GKE (regex pipeline + vars gke/ksa/nameSpaceGateway + properties_git) y 14 checks propios (env OMS, secrets GKE/KSA, properties evaluable, comparativo install↔rollback, orden de tasks, folio). `redeploy_stage` queda como instrucción manual (decisión documentada). profile_check v1.0.2. Tests: +8 (63) | `scm/azdo/azdo_release_profile_check.py`, `scm/azdo/profiles/springboot-java21-oms-gcp.yaml`, `scm/tests/unit/test_azdo_release_profile_check.py`, `scm/azdo/README.md`, `docs/checking_nota/{02_DISENO,03_GENERADOR_PERFILES,04_PLAN_IMPLEMENTACION}.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-16 | 1.9.130 | **Opción 55: Branches To Delete Resolver** — nuevo `azdo_branches_to_delete.py`: genera el JSON `{organization, project, repositories:[{name, branches_to_delete:[{name, commit_id}]}]}` a partir del repo y la lista de ramas. Resuelve `commit_id` = `objectId` de `refs?filter=heads/` en UNA llamada por repo; repo por nombre exacto o substring único, ramas case-insensitive con case real de la API, faltantes como advertencia. Input: `--repo`+`--branches`, spec multi-repo `--input` (también re-input de un output previo) o prompts; salida `outcome/branches_to_delete_<ts>.json` + stdout (`--quiet`), `--strict` exit 1 con faltantes. Registrado en launcher grupo `policy`. v1.0.0. Tests: +17 | `scm/azdo/azdo_branches_to_delete.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_branches_to_delete.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-17 | 1.9.133 | **Opción 57 fase 4: herencia e inputs de perfiles** — `profile.extends: <id\|ruta>` hereda `match`/`require_stages`/`inputs`/`checks` del perfil base (recursivo con detección de ciclos; check del hijo con mismo `id` = override conservando posición, id nuevo = añadido). `inputs:` parametriza el perfil — `$(input.<nombre>)` se resuelve en cualquier `args`/`assert`/`fix` (`_deep_resolve` en run_check y fix_rules); overrides por `--set k=v` (repetible) o `--inputs <yaml>`; coerción numérica en `max` para valores de input. Perfil semilla `profiles/springboot-generic-gcp.yaml` (12 checks comunes, demuestra extends/inputs). Ejemplo de gate CI documentado en la sección 23. profile_check v1.0.1, tools v1.8.59. Tests: +9 (55) | `scm/azdo/azdo_release_profile_check.py`, `scm/azdo/profiles/springboot-generic-gcp.yaml`, `scm/azdo/profiles/README.md`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_profile_check.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-17 | 1.9.132 | **Nueva opción 57: Release Profile Check** — `azdo_release_profile_check.py` valida un Release ID contra un perfil YAML de `scm/azdo/profiles/` (generado por la opción 56): `match` del YAML puntúa perfiles y rankea el menú (top-3 + ruta propia; `--profile` omite el menú para CI), `require_stages` marca el perfil no aplicable (exit 3) en vez de fallar todo, y evalúa `checks[]` sobre 12 fuentes — `release_variable`/`definition_variable` (`equals_value` resuelve `$(release_id)`/`$(VAR)`, `none_true` para allowOverride), `env_variable` (`not_empty_all`/`same_across_stages`/`is_secret_all` con `name`/`names`/`name_regex`, `stages: functional`), `stage`, `validator_log`, `artifact`, `properties_repo`, `pr`, `stage_tasks` (`present_in_all`/`max`/`empty`/`input_equals_var`/`ordered_before`), `inspection_rules` (`no_violations` — parsea lazy el log del stage SCM Inspection con el parser del remediator), `comparativo` (paridad tasks install↔rollback) y `folio`. Campo `rule:` alinea cada check con la regla del inspector. Contexto reusado de `diagnose_release` (opción 50). Score = pass/evaluados; exit 0=100%, 1=solo MEDIUM/LOW, 2=HIGH/<`--threshold`, 3=no aplica; `--strict` convierte warn/skip en fail. `--fix-template` traduce fixes a reglas remediator (yaml aplicable por opción 42). Export JSON+HTML vía azdo_default_export. profile_check v1.0.0, tools v1.8.58. Tests: +46 | `scm/azdo/azdo_release_profile_check.py`, `scm/azdo/tools.py`, `scm/azdo/profiles/README.md`, `scm/tests/unit/test_azdo_release_profile_check.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-17 | 1.9.131 | **Nueva opción 56: Release Profile Generator** — `azdo_release_profile_generate.py` genera un `profile_<app>.yaml` (perfil DevSecOps, formato `docs/checking_nota/profile_api_template.yaml`) analizando un Release ID golden. Infiere: `profile.id`/regex desde tokens del pipeline (runtime/team/cloud + números de versión), `match[]` (vars distintivas, Validator/Validador, properties_git, RELEASE_ID), `require_stages` (functional_min = envs − infra SCM Inspection/Validator/Validador/*Rollback/Dispacher-*), y `checks[]` por sección — vars release (`not_empty`/`none_true` override), vars env (`same_across_stages` si valor idéntico, `not_empty_all` si difieren, `is_secret_all` por patrón secreto), Validator (exists/ran/errors/imágenes), tasks (`present_in_all` cap 8, `max` inline, `empty` cmds externos, `input_equals_var`, `ordered_before`), artifacts+PR, properties repo, `inspection_rules`/`no_violations`, comparativo y folio — con `fix` sugerido (set/parity/mark_secret/block_override/redeploy/manual). Vars vacías o per-env parciales → `metadata.inference_warnings` (decisión humana). Dir nuevo `scm/azdo/profiles/` (+README) para los perfiles. profile_generate v1.0.0, tools v1.8.57. Tests: +22 | `scm/azdo/azdo_release_profile_generate.py`, `scm/azdo/tools.py`, `scm/azdo/profiles/README.md`, `scm/tests/unit/test_azdo_release_profile_generate.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-08 | 1.9.128 | **Opción 44: scope env↔release elegible en captura y editor** — las entradas manuales de vars a nivel pipeline se asumían release y no había forma de mover una regla de scope. Captura: nuevo comando `env:<stg>`/`env` (pide valor → scope environment en el/los stage(s), coma = varios); `g`/`release:<v>` = release; scopes excluyentes. `build_actionables` acepta `env_scopes {var:[stages]}` → `user_value_rule` emite una regla env por stage (dedupe `(var,stage)`); `simplify_scope_rules` nunca consolida vars en env_scopes. Editor (`e`/`v`): `g`/`release` mueve a scope release, `env:<stg>`/`env` mueve a environment (validado contra envs de la def). CLI: `--set VAR=env:STG[,STG2]:VALUE`. remediator v1.0.7. Tests: +10 (149 módulo) | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-08 | 1.9.125 | **Opción 48: stage validador 'Validator' y 'Validador'** — mismo fix de la 50 en `azdo_prod_preinstall_validator`: `--validator-stage` acepta lista por coma (default `Validator,Validador`), `stage_env_any` resuelve el primero existente (`validator_stage` en la fila). Opción 47 no consulta stage validador — sin cambio. validator v1.0.10. Tests: +3 | `scm/azdo/azdo_prod_preinstall_validator.py`, `scm/tests/unit/test_prod_preinstall_validator.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-08 | 1.9.124 | **Opción 50: stage validador 'Validator' y 'Validador'** — pipelines que nombran el stage `Validador` no se encontraban (solo se buscaba `Validator`); `--validator-stage` acepta lista por coma (default `Validator,Validador`), `stage_env_any` resuelve el primero existente, `stage_tasks_snapshot` cubre ambos. diagnostic v1.8.33. Tests: +4 | `scm/azdo/azdo_release_diagnostic.py`, `scm/tests/unit/test_azdo_release_diagnostic.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-05 | 1.9.123 | **Opción 44: fix consolidación env→release exige MISMO valor en todos los stages** — stage con var env a valor distinto ya no cuenta como cubierto (def 3361: `KSA`/`GSA`/`artifact.*` QA `*-qa` vs Staging `*-stag` colapsaban a release con el valor de QA); bloquea + nota `valor distinto` en manual. remediator v1.0.6. Tests: +3 | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-05 | 1.9.122 | **Opción 44: reglas con variable nombrada entran a captura de valores** — violaciones no-`STAGE_VARIABLES` con `variable` (p.ej. `BRANCH_CONFIG` → `branchConfig` no autorizada) pasan a `pending`: captura de valor env, `g`/`release:<v>` → UNA regla `scope=release`, `e` eliminar, `i` manual; violación a nivel pipeline → regla release `update`; sin variable siguen manuales. remediator v1.0.5. Tests: +6 | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-05 | 1.9.121 | **Opción 44: captura de valores puede colocar scope release** — `g`/`global`/`release` o `release:<valor>` en la captura interactiva emite UNA regla `scope=release` (dedupe por var) en vez de env-rules por stage; `--set VAR=release:valor` igual no-interactivo; scope conservado en rebuilds r/c. remediator v1.0.4. Tests: +3 | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-05 | 1.9.120 | **Opción 44: consolidación env→release exige cobertura de stages** — un var release cascada a todos los stages; ahora `simplify_scope_rules` solo colapsa si todo stage **funcional** tiene regla colapsable o ya posee la var env (env > release). Exentos: `SCM Inspection`/`Validator`/`Validador`/`Rollback`. Sin cobertura → reglas env conservadas + nota en `manual`. remediator v1.0.3. Tests: +3 | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-05 | 1.9.119 | **Opción 54: patrón `GSA`/`KSA`** — `GSA`/`KSA` entran al regex de selección (todas las sub-opciones). secret_yaml_manager v1.0.15 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/tests/unit/test_azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-04 | 1.9.118 | **Opción 44: consolidación env-scope → scope release** — reglas `add`/`update` environment con el mismo valor+isSecret se colapsan a una regla `scope=release` (equivalente y más eficiente). `simplify_scope_rules` corre como post-pass en `build_actionables` → cubre paridad/contenido/--set/--tbd/captura interactiva y aplica a ambos targets (def `update.variables` y release `update.global_vars`). No colapsa valores distintos por stage, copias env que necesitan cambio de atributos (la release var no voltea flags de la copia), ni `remove`. Var release existente: mismo valor → env cubiertas; otro → `update`. remediator v1.0.2. Tests: +10 (125 módulo) | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-04 | 1.9.117 | **Opción 45: Comparación 3 — manifiesto vs cluster vivo** — `--live-diff` opt-in consulta GKE en vivo (`kubectl get -o yaml` por objeto del manifiesto, kubeconfig aislado) y difiere vs lo aplicado: `LIVE_MISSING`/`LIVE_NOT_MANAGED` HIGH, `LIVE_SPEC_DIFFERS` MEDIUM, `LIVE_REPLICAS_DIFF`/`LIVE_EXTRA_GONE`/`LIVE_CHECK_ERROR` LOW. Cluster resuelto por args > logs del release > config.json > gcloud. Columna Live en tabla de objetos + resumen, bloque Comparación 3 consola/HTML. manifest_drift v1.0.10, tools v1.8.56. Tests: +17 (118 módulo) | `scm/azdo/azdo_release_manifest_drift.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |

| 2026-12-03 | 1.9.110 | **Opción 54: patrón `USER` + Excel por defecto** — `USER` entra al regex de selección (todas las sub-opciones); export ahora JSON+HTML+**xlsx** por ejecución. secret_yaml_manager v1.0.14 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/tests/unit/test_azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-03 | 1.9.109 | **Opción 54: spinner + barra de progreso en fases largas** — `Progress` Rich en carga de defs, escaneo de archivos y cobertura (avance por pipeline vía `as_completed`); resumen "Cobertura por dimensión" al final. secret_yaml_manager v1.0.13 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-03 | 1.9.108 | **Opción 54: vars no-secretas por nombre + valores reales** — selección amplia a `PASS/PASSWORD/PWD/TOKEN/API/KEY` en el nombre (release+stage) con valor real (plano en `stringData:`, base64 en `data:`); `secret_variables` → `{scope,secret,value}`; primer scope gana salvo upgrade a secreta. secret_yaml_manager v1.0.12. Tests: +3 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/tests/unit/test_azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-03 | 1.9.107 | **Opción 54: export JSON+HTML por ejecución** — `ExportManager.export_default` tras cada acción → `azdo_secret_yaml_<accion>_<ts>.{json,html}` en `outcome/` (metadata + stats + tabla filtrable); `_flat` normaliza filas. secret_yaml_manager v1.0.11. Tests: +1 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/tests/unit/test_azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-03 | 1.9.106 | **Opción 54: columna REPOSITORIO + reporte full-project** — REPOSITORIO (repo Git del artifact) en plan/validación/tasks/cobertura; opción 4 lista todos los pipelines CD sin pedir ids (`x-ms-continuationtoken`); `load_contexts`/`coverage_report` paralelos (8 workers, >4 defs) y omisiones colapsadas a conteo (`quiet`). secret_yaml_manager v1.0.10. Tests: +2 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/tests/unit/test_azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-03 | 1.9.105 | **Opción 54: `metadata.namespace` + `data:` en secret.yaml** — `namespace` desde la variable `artifact.namespace` del CD (prompt/`--namespace` si falta); vars con `PASS`/`PASSWORD`/`TOKEN` van a `data:` y el resto a `stringData:`; merge sin overwrite en ambas secciones; validación/cobertura cuentan ambas. Fix: repo Git del artifact desde `definitionReference.definition.name` (export real 2748) + fallback `alias`. secret_yaml_manager v1.0.9. Tests: +8 | `scm/azdo/azdo_secret_yaml_manager.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_secret_yaml_manager.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-12-02 | 1.9.104 | **Opción 53: PR Abandoner + mejoras opción 1b** — nueva tool `azdo_pr_abandoner.py`: abandona Pull Requests por IDs csv (`--pr-ids`) con `PATCH status=abandoned` por repo resuelto vía GET cross-repo `pullrequests/{id}` (AzDO no permite eliminar PRs; un abandonado puede reactivarse). Skipea `completed`/`abandoned`, reporta IDs inexistentes; `--dry-run`, `--yes`, export JSON/HTML. Verificado en vivo (abandon→reactivate sobre PR real). **Opción 1b (PR Pipeline Analyzer)**: `--branches` default `all`, nueva columna **Días** (antigüedad desde `creationDate`, tablas Rich y plano) y orden descendente por días. **Fix crítico**: `_get_release_definitions_paginated` usaba `$top`/`$skip` pero el endpoint VSRM ignora `$skip` → bucle infinito re-descargando la página 1; reescrito con `x-ms-continuationtoken` + `$expand=environments` (patrón del PR Master Checker) → escaneo full-project (101 PRs, 2776 repos) en **19.1s** vs >300s. Launcher: prompts del abandoner anidados bajo `--pr-ids` para no duplicar prompts en otras tools con `--dry-run`/`--yes`. azdo_pr_pipeline_analyzer v1.8.34, azdo_pr_abandoner v1.0.0, tools v1.8.55. Tests: +11 | `scm/azdo/azdo_pr_abandoner.py`, `scm/azdo/azdo_pr_pipeline_analyzer.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_pr_abandoner.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-01 | 1.9.103 | **Perf opción 1 (PR Master Checker): escaneo full-project >300s → ~25s** — antes: ~5 llamadas `searchText` por repo + detalle de TODOS los candidatos CD (~650 GETs para ~50 repos con PRs) y `requests.get` por llamada. Ahora: 1 listado paginado `GET /release/definitions?$expand=environments` (~3 llamadas por `x-ms-continuationtoken`, ~1900 defs), scoring local sobre la lista completa (superset del searchText — mejor cobertura), detalle solo del top-5 candidatos por repo deduplicado (verificación artifact source preservada dentro del top-N) y `requests.Session` compartida (keep-alive). El fallback por nombre ahora aplica a candidatos sin detalle (los summaries traen `environments` para `has_stage`). Validado en vivo en Cadena_de_Suministros (2776 repos, 69 PRs activos): 24.9s vs timeout >300s. pr_master_checker v1.8.33. Tests: +7 | `scm/azdo/azdo_pr_master_checker.py`, `scm/tests/unit/test_pr_master_checker.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-01 | 1.9.100 | **Fix "remediators no actualizan el release"** (verificado en vivo vs release 64546): el PUT `releases/{id}` sí persiste `variables` (release + stage), `environments[].variables` y `deployPhasesSnapshot` task fields — el fallo real era `update.variable_groups`: la API no permite add/remove de VGs en un release ya creado (VS403015 remove / VS403016 add release / VS403023 add env; con int id a nivel env responde 200 ignorando el cambio). Al ir todo en un solo PUT, una regla VG **tiraba todos los cambios válidos**. `build_patch_payload` ahora reporta `variable_groups` como error "no modificables en release existente" y las excluye del payload; opción 52 ya no las emite en `release_validator_fix_*` (definition-only → aplicar def + crear release nuevo) y advierte en consola. Extras: `load_template` `value: null` → `''` (antes escribía literal `"None"`); `show_changes` render de `key` int; ambos remediators aclaran que los hallazgos vienen de logs de intentos históricos (reaparecen hasta redeploy exitoso). update_release v1.8.35, validator v1.0.1, inspection v1.0.1. Tests: +3 | `scm/azdo/pipeline_cd_update_release/pipeline_cd_update_release.py`, `scm/azdo/scm_validator_remediator.py`, `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_validator_remediator.py`, `scm/azdo/README.md`, `scm/README.md`, `README.version.md`, `README.md`, `VERSION` |
| 2026-12-01 | 1.9.99 | **Opción 52: SCM Validator Remediator** — nueva tool `scm_validator_remediator.py`: descubre fallos del stage `Validador`/`Validator` del pipeline CD desde los task logs del último deploy (si el último attempt está limpio, retrocede a intentos fallidos del mismo release). Parser de 3 fuentes: `##[error]`/`##[warning]`, `##vso[task.logissue type=error]` y líneas planas `ERROR:`/`fatal:`/`Error from server`; `fatal: ... already exists` tratado como benigno. Firmas → acción: `VAL_SECUREFILE` → `update.tasks` (`inputs.secureFile`, GUID resuelto por `--secure-file`/SECURE_FILE_NAME/otra cara/namespace); `VAL_REPO_URL`/`VAL_PAT_REPO`/`VAL_MISSING_VAR` → vincula el VG que provee las vars o captura valor; resto → lista manual. Genera `pipe_cd_validator_fix_*` (def: `update.variables`/`tasks`/`variable_groups`, opción 41) y `release_validator_fix_*` (release: `global_vars`/`env_vars`/`tasks`/`variable_groups`, opción 42); `--target`, `--redeploy`, `--set/--remove/--tbd`. **Engines**: `update.variable_groups` con `add`/`remove` + `scope: release|environment` — opción 41 edita `definition.variableGroups`/`environments[].variableGroups` (antes solo removía vía `ignore_variable_groups`); opción 42 edita el snapshot del release (embebe objeto `group` completo en scope release) y fix de `payload['environments']` sobreescrito por el bloque de tasks. scm_validator_remediator v1.0.0, pipeline_updater v1.8.37, pipeline_cd_update_release v1.8.34, tools v1.8.53. Tests: 32 | `scm/azdo/scm_validator_remediator.py`, `scm/azdo/tools.py`, `scm/azdo/pipeline_updater/{update_engine,validator,__init__}.py`, `scm/azdo/pipeline_updater/README.md`, `scm/azdo/pipeline_cd_update_release/pipeline_cd_update_release.py`, `scm/tests/unit/test_scm_validator_remediator.py`, `scm/azdo/README.md`, `README.version.md`, `README.md`, `scm/README.md`, `VERSION` |
| 2026-11-30 | 1.9.96 | **Pipeline Updater (41): `when` + `old_value` como precondiciones reales** — `update.tasks[].when: [{path, equals}]` es condición atómica a nivel regla (si falla, no toca ningún campo; registrado en `skipped`); `old_value` en `fields` ahora filtra por campo (la ESPECIFICACION siempre lo describió como "valor actual a buscar" pero el engine lo ignoraba). Ambos con wildcards `*`; el gate aplica a `fields` de tasks/stages/artifacts/triggers; `parallel_executor` reporta "⚠ omitido <field>: actual≠expected" y no dispara PUT. Template `pipe_cd_update_task_kubectl_remove_secret.yaml` usa `when` para vaciar el secreto solo donde existe el `--from-literal=TU-SECRET=MuySecreto`. Hallazgo: `search.stages` no limita el search de tasks (usar `stage:` en el criterio de task). pipeline_updater v1.8.36. Tests: +16 | `scm/azdo/pipeline_updater/{update_engine,parallel_executor,__init__}.py`, `scm/azdo/pipeline_updater/test_fields_old_value_gate.py`, `scm/templates/pipe_cd_update_task_kubectl_remove_secret.yaml`, `scm/templates/README.md`, `docs/features/feature_actualizacion_pipeline_cd_with_template/ESPECIFICACION.md` |
| 2026-11-30 | 1.9.95 | **Opción 51: CD Variable Audit** — nueva tool `azdo_cd_variable_audit.py`: auditoría de variables en pipelines CD en 2 fases. Fase estática: vars definidas (release/stage/variableGroups via `/_apis/distributedtask/variablegroups`) vs usadas (`$(x)`, `#{x}#`, `variables['x']` en inputs/conditions de workflowTasks y deploymentInput.tasks, y refs anidadas en valores de variables) → clasificación `used`/`unused`/`group_unused`/`unresolved` (built-ins `Release.*`/`System.*` excluidos). Fase release: vars del último release efectivo del stage + logs de tasks de tokenización (`--task-patterns`) → tokens `#{x}#`/`$(x)`/`{{x}}` sin renderizar y `variable not found` de replacetokens. Flags `--stage-name`, `--all-stages`, `--no-logs`, `--threads`, `--severity`, `--show-skipped`. Reusa `AzdoClient` del remediator y helpers de `azdo_release_manifest_drift`. azdo_cd_variable_audit v1.0.0. Tests: 50 | `scm/azdo/azdo_cd_variable_audit.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_cd_variable_audit.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-11-27 | 1.9.93 | **Pipeline Updater (41): nuevo template `pipe_cd_remove_variable.yaml`** — elimina variables de pipelines CD via `action: "remove"` en `update.variables`: scope `release` (default, `definition.variables`) y scope `environment` con `stage` exacto para `environments[].variables` (una regla por stage; sin wildcards). Variable inexistente en el scope → warning y se omite (sin cambio, sin PUT). Cambios registrados como `variable_remove`. | `scm/templates/pipe_cd_remove_variable.yaml`, `scm/templates/README.md` |
| 2026-11-27 | 1.9.92 | **Pipeline Updater (41): `replace_agent_pools` con filtro de stages** — `options.replace_agent_pools` acepta formato estructurado `mappings` + `stages` opcional (criterios `name` exacto/wildcards y `pattern` regex `re.match`, misma semántica que `search.stages`, lógica OR) para limitar el reemplazo de `queueId` a stages específicos; el formato plano `{old: new}` sigue aplicando a todos los stages (backward compatible). Regex inválido aborta el parseo (fail-fast). `ReplaceAgentPools.stage_filters`; `_replace_agent_pools` filtra environments antes de reemplazar. Templates nuevos `pipe_cd_replace_agent_pools_{all,stages}.yaml`. pipeline_updater v1.8.35. Tests: +15 | `scm/azdo/pipeline_updater/{models,template_parser,update_engine,__init__}.py`, `scm/azdo/pipeline_updater/test_replace_agent_pools.py`, `scm/templates/pipe_cd_replace_agent_pools_{all,stages}.yaml`, `scm/azdo/pipeline_updater/README.md`, `scm/templates/README.md`, `docs/features/feature_actualizacion_pipeline_cd_with_template/ESPECIFICACION.md` |
| 2026-11-25 | 1.9.91 | **Opción 15: separación limpia 2-archivos** — el inventario principal deja de emitir `tasksContentPerStage_*` y `taskContent_<stage>_<N>` (el detalle por task duplicado inflaba el xlsx a ~6,100 columnas/51MB y era la raíz del OOM). El row conserva solo listas ligeras (`tasksPerStage_`, `taskNamesPerStage_`, `taskVersionsPerStage_`, `taskDetailPerStage_`, `agentPerStage_`); **todo el detalle por task (inputs/valores/atributos) vive exclusivamente en `cd_detailed_tasks_*`** (una fila por workflowTask). Eliminadas `_stage_task_columns`/`_stage_task_contents`. cd_detailed v1.0.16. Tests: 69 | `scm/azdo/cicd_inventory_cd_detailed.py` |
| 2026-11-25 | 1.9.90 | **Opción 15: fix PermissionError en hoja Charts (DrvFS)** — tras escribir el xlsx, `_add_charts_sheet` hacía `wb.save(excel_path)` in-place y en `/mnt/c` (DrvFS) la reescritura fallaba con `PermissionError` (locks transitorios antivirus/indexador sobre el archivo recién creado). Ahora: `wb.close()` + save a temp + `os.replace` con 3 reintentos; además la hoja Charts se **omite** cuando el dataset supera `_XLSX_STREAM_CELLS` (recargar 11.7M celdas reintroduciría el pico de OOM que el streaming evitó) y cualquier fallo de Charts ya no tumba el export (warn + continúa). cd_detailed v1.0.15. Tests: 75 | `scm/azdo/cicd_inventory_cd_detailed.py` |
| 2026-11-25 | 1.9.89 | **Fix OOM al escribir xlsx grandes (SIGKILL -9)** — `export_excel` escribía el workbook completo en memoria con openpyxl (modo normal) + pase de auto-width que lo recargaba entero; con ~11.7M celdas (6,147 columnas × 1,898 filas de la opción 15) el proceso moría por OOM en WSL. Ahora, sobre `_XLSX_STREAM_CELLS` (2M celdas), el xlsx se escribe en modo **write-only** (fila a fila, memoria constante; NaN→celda vacía, sin auto-width). Beneficia a todas las opciones que exportan a Excel. export_manager v1.8.35. Tests: +4 | `scm/export_manager.py` |
| 2026-11-24 | 1.9.88 | **Opción 15: una columna por task** — además de `tasksContentPerStage_<stage>` (celda combinada), ahora `taskContent_<stage>_<N>` emite cada task del stage en su propia columna (`Nombre@ver{inputs}` resueltos), evitando mega-celdas; formato una-fila-por-pipeline. cd_detailed v1.0.14. Tests: 75 | `scm/azdo/cicd_inventory_cd_detailed.py` |
| 2026-11-24 | 1.9.87 | **Opción 15: fix proceso "colgado" por Excel de tasks** — el inventario por task genera ~118k filas × ~240 columnas; escribir ese xlsx con openpyxl tarda muchísimo (parecía proceso colgado). Ahora el Excel de tasks se omite con >20,000 filas (`TASKS_XLSX_MAX_ROWS`) con mensaje explicativo; CSV/JSON siempre se generan. Nuevo flag `--tasks-excel` para forzarlo. cd_detailed v1.0.13. Tests: 73 | `scm/azdo/cicd_inventory_cd_detailed.py` |
| 2026-11-24 | 1.9.86 | **Opción 15: fix warning Excel celda >32k** — columnas con scripts completos superaban el límite de 32,767 chars por celda (UserWarning + truncado silencioso). `_truncate_for_excel()` recorta con marcador `…[truncated]` únicamente para xlsx; JSON/CSV conservan el valor completo. cd_detailed v1.0.12. Tests: 73 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-24 | 1.9.85 | **Opción 15: contenido de tasks por stage** — nueva columna `tasksContentPerStage_<stage>` con cada task del stage como `Nombre@version{input1=valor1; input2=valor2}` (inputs ordenados, `$(var)` resueltas con la misma precedencia group < def < release < stage, ` [disabled]` si enabled=false). Scripts inline viajan completos en la celda. cd_detailed v1.0.11. Tests: 71 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-24 | 1.9.84 | **Opción 15: resolución de `$(var)` en inputs de tasks** — los inputs almacenan referencias tipo `$(SECURE_FILE_NAME)`; ahora se resuelven contra variable groups linkeados (`GET /_apis/distributedtask/variablegroups`, 1 llamada por corrida), variables de definición, variables del último release (valor encolado real) y variables de stage (`environments[].variables`), con precedencia group < def < release-instance < stage. Nuevas columnas `inputsResolvedJson` e `inputRes_<key>` (solo cuando la resolución cambia el valor); `input_<key>`/`inputsJson` conservan el valor crudo. Variables secretas (`value: null`) se dejan sin resolver. cd_detailed v1.0.10. Tests: 65 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-24 | 1.9.83 | **Opción 15: inventario por task con atributos + inputs** — nuevo export `cicd_inventory_cd_detailed_tasks_*.{json,csv,xlsx}` (hoja `CD Tasks`): una fila por workflowTask (pipeline × stage × task) con `enabled`, `alwaysRun`, `continueOnError`, `condition`, `timeoutInMinutes`, `retryCountOnTaskFailure`, `refName`, `taskId`, `definitionType`, `taskOrder`, `phaseType`, `inputsJson` completo e inputs aplanados `input_<key>` (dinámicos). `task_rows` también viaja en el cache scoped. cd_detailed v1.0.9. Tests: 55 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-24 | 1.9.82 | **Opción 15: atributos de tasks por stage** — nuevas columnas `taskNamesPerStage_<stage>`, `taskVersionsPerStage_<stage>` y `taskDetailPerStage_<stage>` (`"name@version"`) extraídas de `deployPhases[].workflowTasks[]` (0 llamadas API extra, ya venía en el full definition); tasks deshabilitadas marcadas ` [disabled]`; name fallback `refName`→`taskId`. cd_detailed v1.0.8. Tests: 49 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-09 | 1.9.79 | **Opción 15: columna de agentes por stage** — `agents` (queues únicas del pipeline) + `agentPerStage_<stage>` desde `deployPhases[].deploymentInput.queueId` vía `/_apis/distributedtask/queues` (1 llamada, queueId→nombre); stages sin agente → `Server-side`. cd_detailed v1.0.7. Tests: 43 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-08 | 1.9.78 | **Cache de inventories scoped por proyecto** — filename `{script}_{proyecto}_raw_*.json` + validación `metadata.project` al cargar; corrige que un `--project` distinto reusara cache de otro proyecto (saltaba APIs y reportaba datos equivocados). Cross-script: prod_deploy y health_score leen cache del proyecto correcto; azdo_parser scopea `azdo_release_{org}_{project}_{id}`. cd_detailed v1.0.6, ci_detailed v1.0.1, prod_deploy v1.0.1, health_score v1.0.1, pipeline_status v1.8.33. Tests: 35 | `scm/azdo/cicd_inventory_{cd,ci}_detailed.py`, `scm/azdo/cicd_inventory_prod_deploy.py`, `scm/azdo/cicd_inventory_health_score.py`, `scm/azdo/cicd_pipeline_status.py`, `scm/azdo/health-probe-masive/azdo_parser.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-08 | 1.9.77 | **Setup wizard hidrata `azdo.projects`** — AzdoStep pregunta proyectos adicionales (coma-separados) y escribe `projects` hidratado; el placeholder `["<TU_PROYECTO>"]` ya no queda stale en config.json generado. setup v1.8.33. Tests: 71 | `scm/setup/steps/azdo_step.py`, `scm/setup/test_setup_wizard.py` |
| 2026-11-08 | 1.9.76 | **Multi-proyecto AzDO** — nuevo `azdo.projects` (lista) en config.json; `azdo.project` sigue como default. El launcher muestra selector numerado cuando hay >1 proyecto (Enter=default, texto libre=nombre); `select_project`/`configured_projects` en tools.py v1.8.52; `AZDO_PROJECTS` (CSV) exportado por main.py y terminal/tools.py; `cicd_inventory` v1.0.1 usa `azdo.projects` como default de `--project`. Tests: 22 | `scm/azdo/tools.py`, `scm/config.json.template`, `scm/main.py`, `scm/terminal/tools.py`, `scm/azdo/cicd_inventory.py`, `scm/tests/unit/test_azdo_projects_config.py` |
| 2026-11-05 | 1.9.64 | **Opción 50: properties del artifact + contraste Validator** — repo/rama del propio artifact de properties (no autodetect/master fijo); install elegido = último commit folder, rollback = por fecha; check "commit properties (log Validator) == folder"; header `repo@rama` | `scm/azdo/azdo_release_diagnostic.py` (v1.0.29) |
| 2026-11-05 | 1.9.63 | **Opción 50: variables Production + tasks/PRs + folio PR** — comparativo variables con scope Production; comparativo Tasks Validator/Production por contenido (IGUAL/DIFIERE con diff rojo); comparativo PRs a master (AMBOS, URL, elegido); folio con URL del PR; filas Release y Artifact Build | `scm/azdo/azdo_release_diagnostic.py` (v1.0.12–v1.0.24) |
| 2026-11-05 | 1.9.62 | **Opción 3: columnas raw + HTML paginado** — `stages_raw`/`stages_norm_raw` preservan el valor crudo; `_html_report` pagina 200 filas/página cliente-side — ya no colapsa el navegador | `scm/azdo/azdo_release_cd_health.py` (v1.8.35), `scm/azdo/azdo_default_export.py` (v1.0.3) |
| 2026-11-05 | 1.9.61 | **Opción 3: stages en formato inventory** — `stages`/`stages_norm` exportados `develop / QA` en vez de repr de lista | `scm/azdo/azdo_release_cd_health.py` (v1.8.34) |
| 2026-11-05 | 1.9.59 | **Opción 3: fix Excel faltante** — `write_default_reports` sin `excel=True` → no salía `.xlsx`; restaurado por defecto en `outcome/` | `scm/azdo/azdo_release_cd_health.py` (v1.8.33) |
| 2026-11-03 | 1.9.41 | **Opción 50: listado sin duplicados** — merge por commitId → `LADO=AMBOS`, `◀ AMBOS/INSTALL/ROLLBACK` según lado elegido | `scm/azdo/azdo_release_diagnostic.py` (v1.0.10) |
| 2026-11-03 | 1.9.40 | **Opción 50: tablas sin truncado** — `overflow="fold"`: URLs de imagen y tokens largos se envuelven completos, sin `…` | `scm/azdo/azdo_release_diagnostic.py` (v1.0.9) |
| 2026-11-03 | 1.9.39 | **Opción 50: fix imágenes del Validator** — 2 pasadas en aggregate: patrones explícitos (`Imagen nueva/actual`) antes que el fallback por hosts; evitaba que un task con la imagen actual reportara falsamente install==prod | `scm/azdo/azdo_release_diagnostic.py` (v1.0.8) |
| 2026-11-03 | 1.9.38 | **Opción 50: listado folder-only** — solo commits que tocan `/<componente>` en ambos lados (install→último, rollback→por fecha) | `scm/azdo/azdo_release_diagnostic.py` (v1.0.7) |
| 2026-11-03 | 1.9.37 | **Opción 50: AMBOS en comparativo** — valor idéntico en ambos lados → `AMBOS: v` / `—` | `scm/azdo/azdo_release_diagnostic.py` (v1.0.6) |
| 2026-11-03 | 1.9.36 | **Opción 50: fix semántica properties** — install lista commits del repo (HEAD del día, lo que el deploy checkout), rollback lista commits del folder a su fecha; `Commit properties deploy` = repo HEAD; el check sigue vs folder | `scm/azdo/azdo_release_diagnostic.py` (v1.0.5) |
| 2026-11-03 | 1.9.35 | **Opción 50: commits elegidos resaltados** — el commit elegido por lado se imprime en verde bold con `◀ ELEGIDO`, resto atenuado | `scm/azdo/azdo_release_diagnostic.py` (v1.0.4) |
| 2026-11-03 | 1.9.34 | **Opción 50: listado de commits de properties** — nueva sección antes del comparativo con los últimos 15 commits del folder `/<componente>` (PATH/COMMIT/USUARIO/FECHA) para install y rollback, marcando el commit elegido | `scm/azdo/azdo_release_diagnostic.py` (v1.0.3) |
| 2026-11-03 | 1.9.33 | **Opción 50: props del rollback por fecha + PR del rollback** — `Commit properties Rollback` usa `commit_matching_date` (folder vigente a la fecha del release de rollback, igual que la 47); el detalle del check PR muestra el PR de cada lado | `scm/azdo/azdo_release_diagnostic.py` (v1.0.2) |
| 2026-11-03 | 1.9.32 | **Opción 50: correcciones de diagnóstico** — resolución completa del repo fuente (build `sourceRepositories` + prefix-match, igual que la 47): arregla componente/folder/PR cuando el artifact Git no trae repo; checks N/A en vez de ✘ sin evidencia (folder sin commits, imagen igual o ausente); prompts del launcher corregidos para release-id y branch-properties | `scm/azdo/azdo_release_diagnostic.py` (v1.0.1), `scm/azdo/tools.py` |
| 2026-11-03 | 1.9.31 | **Opción 50: Release Diagnostic & Folio** — diagnóstico install↔rollback por `--release-id`: artifacts (build+git source), build↔PR commit, log del Validator (imágenes install/prod, excepto-a, kubectl apply→delete, props commit en log), variables `commitPropertiesRollback`/`RELEASE_ID`, commit del folder `/<componente>` en repo properties, mismo diagnóstico del rollback, comparativo lado a lado con veredicto, y **folio Service Desk** en formato literal + `.txt`/JSON/HTML/Excel. Reutiliza extractores de la opción 47 y `validator_task_logs` de la 48. azdo_release_diagnostic v1.0.0. Tests: 23 | `scm/azdo/azdo_release_diagnostic.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_diagnostic.py`, `docs/features/feat_diagnostic_release/`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-27 | 1.9.30 | **Opción 49: Permission & Access Auditor** — auditoría de solo lectura de permisos efectivos (CD/CI/repos/proyecto): Graph API (usuarios, grupos, membresías transitivas) + Security ACLs (`recurse`+`includeExtendedInfo`) → matriz usuario×recurso con origen de cada permiso (grupo heredante / ACE directa). Vistas por usuario y por recurso, `--user` deep dive, `--compare a,b`, `--expected-users`. azdo_permission_audit v1.0.0. Tests: 21 | `scm/azdo/azdo_permission_audit.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_permission_audit.py`, `docs/permision_azdo/`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-22 | 1.9.29 | **Opción 48: criterio final — trigger refs/heads/master + Production sin ejecutar** — `release_is_candidate` se simplifica a: la rama trigger del release (artifact Git fuente) es master Y el stage Production aún no se ejecutó (sin status terminal ni deploySteps). Sin verificación de PR por API en el filtro → el listado es más rápido | `scm/azdo/azdo_prod_preinstall_validator.py` (v1.0.9) |
| 2026-10-22 | 1.9.28 | **Opción 48: criterios del listado — PR target master + release en vuelo** — `release_is_candidate` (compartido por listado y `process_cd`): Production no instalado + release en vuelo (Production/Validator en progreso o no ejecutado, o sin ejecutar en SCM Inspection/develop/QA/Staging) + PR con `targetRefName` refs/heads/master verificado por API (fallback: rama del artifact Git). El listado muestra solo releases elegibles; workers reciben `eligible_ids` | `scm/azdo/azdo_prod_preinstall_validator.py` (v1.0.8) |
| 2026-10-22 | 1.9.27 | **Opción 48: listado inicial por release + rutas de archivos al final** — el primer listado muestra una fila por cada RELEASE que cumple los criterios (pendiente de Production + artifact Git fuente en master): CD, release, build id, commit git, repo, rama. La exportación JSON/HTML/Excel corre al final (rutas absolutas visibles tras el resumen) | `scm/azdo/azdo_prod_preinstall_validator.py` (v1.0.7), `scm/azdo/azdo_default_export.py` (v1.0.2) |
| 2026-10-22 | 1.9.26 | **Opción 48: primer listado con release/build/commit** — los releases de cada CD candidato se descargan en paralelo antes de listar; la tabla inicial muestra ahora RELEASE (pendiente más reciente o el último), BUILD ID y COMMIT GIT del artifact fuente. Los releases se reutilizan en `process_cd` (sin doble fetch) | `scm/azdo/azdo_prod_preinstall_validator.py` (v1.0.6) |
| 2026-10-22 | 1.9.25 | **Opción 48: paginación de listados** — `get_release_defs_list` baja TODAS las definiciones iterando `x-ms-continuationtoken` (el tope de la API es 500/página; antes se quedaba en la primera). `get_releases` pagina hasta completar `--top-releases`; `0` = todos los releases del CD | `scm/azdo/azdo_prod_preinstall_validator.py` (v1.0.5) |
| 2026-10-22 | 1.9.24 | **Opción 48: filtro de rama por artifact FUENTE** — corrección: el filtro de CD ya no acepta cualquier artifact Git en master; solo cuenta el artifact Git del componente (se excluye el de `properties` por alias/nombre) y la rama se normaliza (`refs/heads/master` ≡ `master`). Además, por release se verifica que la rama del artifact Git del componente sea master — si el release reporta `develop` u otra, se excluye. Rollback toma el commit del artifact fuente (no properties). Nueva columna de exportación `git_branch`. azdo_prod_preinstall_validator v1.0.4. Tests: 41 | `scm/azdo/azdo_prod_preinstall_validator.py`, `scm/tests/unit/test_prod_preinstall_validator.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-22 | 1.9.23 | **Opción 48: lista de CDs primero + análisis paralelo** — primero imprime la tabla de todos los CDs con artifact Git master (nombre/id/repo/rama), luego `process_cd` corre en paralelo con `--threads` workers (default 20) y la barra avanza por CD completado | `scm/azdo/azdo_prod_preinstall_validator.py` (v1.0.3) |
| 2026-10-22 | 1.9.22 | **Opción 48: spinner + barra de progreso** — 4 fases con `Progress` de Rich (definiciones CD spinner → detalle por definición en paralelo con barra → repositorios spinner → análisis por CD con barra y nombre del CD en la descripción); sin Rich cae a `[i/N]` plano. azdo_prod_preinstall_validator v1.0.2 | `scm/azdo/azdo_prod_preinstall_validator.py` |
| 2026-10-22 | 1.9.21 | **Opción 48: detalle en tablas (sin fichas) + Excel por defecto** — el detalle por release deja de imprimir paneles (fichas) y pasa a dos tablas: "Detalle por release" (stages snapshot, prod, PR, build, commits, rollback, validator) y "Hallazgos del Validator" (release/severidad/regla/stage/variable/razón/detalle). `write_default_reports` acepta `excel=True` y genera además `.xlsx`; la opción 48 exporta siempre JSON + HTML + Excel con filas planas (`export_row`). azdo_prod_preinstall_validator v1.0.1, azdo_default_export v1.0.1. Tests: +5 | `scm/azdo/azdo_prod_preinstall_validator.py`, `scm/azdo/azdo_default_export.py`, `scm/tests/unit/test_prod_preinstall_validator.py`, `scm/tests/unit/test_azdo_default_export.py`, `scm/azdo/README.md`, `VERSION` |
| 2026-10-22 | 1.9.19 | **Opción 48: Production Pre-Install Validator** — nueva herramienta basada en la opción 1: lista los CDs con artifact Git branch master, excluye releases con Production instalado, identifica el PR a master (rama `refs/pull/N/merge` del build + fallback por commit), extrae los logs del stage Validator y evalúa las violaciones con la lógica de la opción 44 (+ issues genéricos), calcula el score health del CD (opción 3) y el snapshot de stages (opción 5), con rollback desde `RELEASE_ID`. azdo_prod_preinstall_validator v1.0.0. Tests: 33 | `scm/azdo/azdo_prod_preinstall_validator.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_prod_preinstall_validator.py` |
| 2026-10-22 | 1.9.18 | **Opción 47: sin dump de respuestas API** — retirado el volcado de JSON que devolvían las llamadas (release detail, build, changes, PR, lista de releases, repos) y el listado de commits del folder en modo debug; `--debug` queda solo para errores HTTP. azdo_release_deploy_check v1.0.15. Tests: 78 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.17 | **Opción 47: scan de PR por rama + paginado** — el Git source artifact trae su rama (`branch.id`, ej: master): el scan de PRs filtra por `searchCriteria.targetRefName=refs/heads/{rama}` (un PR a `feature/` cuyo target previo coincide con el commit del release queda fuera, caso real #360315) y pagina hasta 5×200=1000 PRs completados (releases viejos → PRs viejos). azdo_release_deploy_check v1.0.14. Tests: 78 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.16 | **Opción 47: PR solo por lastMergeCommit** — el scan matcheaba `lastMergeSourceCommit`/`lastMergeTargetCommit` y un PR "parecido" ganaba (caso real: #360315 compartía source/target con el commit del release pero su merge commit era otro). Ahora SOLO el `lastMergeCommit` (commit definitivo en la rama destino) asocia el PR con el release; scan ampliado a 200 PRs. azdo_release_deploy_check v1.0.13. Tests: 75 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.15 | **Opción 47: PR por commit (no por ref) + línea CI retirada** — el `refs/pull/{id}/merge` del `sourceBranch` es el PR que disparó el CI en `pipelines-projects` (por eso salía un id equivocado en la URL); la resolución del PR ahora es SOLO por el commit del source artifact en el repo fuente (scan de completados). Retirada la línea `Commit Artifact (CI)`. La ruta del repo se construye desde `org/project/_git/{repo}` si falta `remoteUrl`. azdo_release_deploy_check v1.0.12. Tests: 75 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.14 | **Opción 47: dump completo en debug** — con `--debug` se imprime TODO lo que devuelve la API por consulta: lista de releases (fuente de la columna COMMIT), repositorios, release detail (install y rollback), build, changes, PR y el listado de commits del folder `/{repo fuente}` en properties con el elegido marcado (último / a la fecha del release). La columna COMMIT se toma del Git source artifact (`version.id`) de la lista; fallback al `sourceVersion` del Build — por eso se repite entre releases que re-despliegan el mismo build. azdo_release_deploy_check v1.0.11. Tests: 80 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.13 | **Opción 47: source artifact (Git) del release** — el release trae 2 artifacts: Build (CI) y **Source (tipo Git)** = el artifact source repository con el repo real del componente y el **commit de los fuentes** (`version.id`). `Commit Release` viene del source artifact (fallback: sources del build); del build se toman los commits de **sources** (comparado contra el release) y **properties** (compilación); un artifact Git `properties` en el release sirve de fallback. Columna `COMMIT` de la tabla también desde el source artifact. azdo_release_deploy_check v1.0.10. Tests: 79 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.12 | **Opción 47: Commit Release sigue la cadena hasta el repo del componente** — el `sourceVersion` del artifact es el commit del repo del CI (pipeline YAML); el `Commit Release` ahora se resuelve hasta el source del build cuyo repo hace match con el componente (`sourceRepositories` → changes del build en ese repo), y el commit del artifact se muestra como `Commit Artifact (CI)` cuando difiere. El PR y su commit definitivo se comparan contra el commit del componente. azdo_release_deploy_check v1.0.9. Tests: 76 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.11 | **Opción 47: commit del build por nombre de componente, URL del PR, Commit Properties por fecha y columna COMMIT** — el commit de la compilación se toma del source del build cuyo repo tiene el mismo nombre del componente; nueva línea `URL Pull Request` copiable; `Commit Properties` del install = último commit del folder `/{repo fuente}`, del rollback = el commit que coincide con la fecha de ejecución del release (último en o antes de `createdOn`); columna `COMMIT` (artifact source repository) en la tabla de releases. azdo_release_deploy_check v1.0.8. Tests: 74 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.10 | **Opción 47: changes multi-repo** — en builds multi-checkout, `builds/{id}/changes` trae commits de varios repos; el loop hacía `break` en el primer match (caía en el repo del CI). Ahora recolecta todos los repoIds del commit, prefiere uno que no sea el repo del YAML CI, y si solo existe el del CI cae a la resolución por prefijo. azdo_release_deploy_check v1.0.7. Tests: 70 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.9 | **Opción 47: el alias `sources` puede ser el repo del CI** — caso real: `sourceRepositories` traía `sources`→`pipelines-projects` (repo del YAML); ahora `find_source_entry` excluye `definitionReference.repository` (el repo del CI) en todos sus pases y solo lo acepta como último recurso (YAML dentro del repo del componente). azdo_release_deploy_check v1.0.6. Tests: 68 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.8 | **Opción 47: repo por prefijo `_{repo}-{stack}-CI`** — `find_source_entry` ya no cae a un repo arbitrario (elegía `pipelines-projects` cuando no había match); fallback final: el repo se resuelve como el prefijo `-` más largo del `artifact.name` limpio presente en los repos del proyecto. `Nombre del componente` = repo resuelto; el `artifact.name` limpio queda como anotación `(CI: …)`. El folder de properties prueba cada prefijo del nombre. azdo_release_deploy_check v1.0.5. Tests: 66 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.7 | **Opción 47: repo fuente vía build changes + componente limpio** — el build se consulta con api `7.2-preview.1` (expone `sourceRepositories`); si no viene, el repo fuente se resuelve buscando el commit del release en `builds/{id}/changes` (`location` → repoId → `git/repositories/{id}`). `Nombre del componente` = `artifact.name` limpio (`_…-CI` → nombre), con anotación del repo fuente real si difiere. Folder de properties se intenta primero con el nombre del repo fuente. azdo_release_deploy_check v1.0.4. Tests: 63 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.6 | **Opción 47: sección Repositories del build + PR por ref** — `sourceRepositories` clasificado por alias (`sources`=fuente, `self`=YAML CI, `properties`); repo fuente y commit por entry, no `build.repository` (que apunta a `self`). PR resuelto por `refs/pull/{id}/merge` del `sourceBranch` → consulta directa por id y línea `Commit definitivo del PR` contrastado con el commit del release; fallback a scan de PRs completados. azdo_release_deploy_check v1.0.3. Tests: 56 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.5 | **Opción 47: repo fuente desde el build** — `componente` = `artifact.name` (validado con `build.repository.name`); `Ruta del Repositorio` = `build.repository.url` (repo fuente, no `pipelines-projects` del YAML CI); PR buscado en el repo fuente; `Commit Properties` = `sourceVersion` del repo properties en `build.sourceRepositories` (commit de la compilación) contrastado con el último commit del folder `/{artifact.name}`; releases >30 días en color tenue. azdo_release_deploy_check v1.0.2. Tests: 44 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.4 | **Opción 47: releases `inProgress` en amarillo** — el `STATUS` `inProgress` se pinta de amarillo en la tabla de selección de releases. azdo_release_deploy_check v1.0.1 | `scm/azdo/azdo_release_deploy_check.py`, `scm/tests/unit/test_azdo_release_deploy_check.py` |
| 2026-10-21 | 1.9.3 | **AZDO opción 47: Release Deploy Check** — comparativo release a instalar vs rollback: lista releases prod, selección interactiva, valida build/commit/PR del artifact, variable `RELASE_ID`/`RELEASE_ID` en verde si coincide con el rollback, y último commit del folder del componente en el repo de propiedades. azdo_release_deploy_check v1.0.0. Tests: 36 | `scm/azdo/azdo_release_deploy_check.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_deploy_check.py`, `scm/azdo/README.md` |
| 2026-10-20 | 1.9.2 | **GCP opción 1: tabla de reinicios** — `🔄 Pods/Deployments GKE con reinicios` antes del plan de trabajo; solo restarts>0, desc; reusa datos ya consultados. gcp_monitor v1.9.0 | `scm/gcp/monitoring/gcp_monitor.py`, `scm/tests/unit/test_gcp_monitor_consolidated.py` |
| 2026-10-20 | 1.9.1 | **fix SyntaxError Py<3.12** — `\n` dentro de f-string rompía colección en CI (Python 3.11). pipeline_cd_template v1.0.19 | `scm/azdo/pipeline_cd_template.py` |
| 2026-10-18 | 1.9.0 | **Release 1.9.0** — bump del proyecto a `1.9.0` y tag `1.9.0` (solicitud explícita del usuario) | `VERSION`, `README.md`, `README.version.md` |
| 2026-10-18 | 1.8.103 | **TUI por defecto** — `python scm/main.py` abre la TUI; `--classic` = menú numerado; `--k9s-style` aceptado por compatibilidad. main v1.8.37 | `scm/main.py`, `scm/tests/unit/test_tui_k9s.py` |
| 2026-10-18 | 1.8.102 | **Header TUI: `Scope:` retirado** del bloque de info. tui v1.0.9 | `scm/tui/{screens,__init__}.py` |
| 2026-10-18 | 1.8.101 | **Header TUI lista proyectos GCP** — `service_accounts_reporter.projects` bajo `Profile:`; default (`gcp.project_id`) marcado con `★`; `LogoHeader` `height: auto`. tui v1.0.8 | `scm/tui/{screens,skin,__init__}.py` |
| 2026-10-18 | 1.8.100 | **Borde del ContextBar abajo** — separador único inferior (100% ancho); línea en blanco bajo el logo eliminada (header 7 → 6). tui v1.0.7 | `scm/tui/{skin,widgets,__init__}.py` |
| 2026-10-18 | 1.8.99 | **ContextBar lista plataformas** — cada plataforma con dot de estado en la línea de contexto; separador único superior al 100% vía `border-top` CSS. tui v1.0.6 | `scm/tui/{widgets,screens,skin,__init__}.py` |
| 2026-10-18 | 1.8.98 | **TUI de arranque instantáneo** — pantalla negra eliminada: shell pinta de inmediato y la data (config, `outcome/`, import del launcher) se hidrata en workers en background. tui v1.0.5 | `scm/tui/{screens,app,__init__}.py`, `scm/tests/unit/test_tui_k9s.py` |
| 2026-10-18 | 1.8.97 | **Fix crash `NoMatches` en TUI** — `Esc` en la raíz no popea a `_default`; `:`/`/`/`Esc` en modales son seguros; `:plat` preserva back. tui v1.0.4 | `scm/tui/app.py`, `scm/tui/__init__.py`, `scm/tests/unit/test_tui_k9s.py` |
| 2026-10-18 | 1.8.96 | **Ajustes del banner TUI** — separador `═══` retirado del bloque de info; `Profile: DevSecOps / SCM Engineer Platform`. tui v1.0.3 | `scm/tui/{widgets,screens,__init__}.py` |
| 2026-10-18 | 1.8.95 | **Banner cyberpunk + ContextBar en la TUI** — logo `DSO` degradado cyan→azul→púrpura arriba-derecha, `[ DSO-TOOLBOX ]/Tactical Suite/Scope/Profile` izquierda, `CONTEXT/AUTH/TOOLS` con separadores; cmdline abajo (`toolbox>`/`:`/`/`) como k9s. tui v1.0.2 | `scm/tui/{skin,widgets,screens,__init__}.py` |
| 2026-10-18 | 1.8.94 | **TUI opt-in con `--k9s-style`** — `python scm/main.py` vuelve a abrir el menú clásico por defecto; la TUI estilo k9s solo con `python scm/main.py --k9s-style`. main.py v1.8.36 | `scm/main.py`, `test_tui_k9s.py` |
| 2026-10-18 | 1.8.93 | **TUI con skin "stock" de k9s** — `scm/tui/skin.py` con la paleta oficial de k9s (cursor negro-aqua, crumbs steelblue, logo/info naranja, título `<vista(ctx)[count]>`, hints `<tecla>Acción`, prompt `toolbox>`); `LogoHeader`, `TableTitle`, `HintsBar`, columna `ST` con `●`. tui v1.0.1 | `scm/tui/skin.py`, `scm/tui/{widgets,screens,app,__init__}.py`, `test_tui_k9s.py` |
| 2026-10-18 | 1.8.91 | **UTF-8 en stdout/stderr al arrancar** — bootstrap `_force_utf8_stdio()` evita `UnicodeEncodeError` (cp1252) cuando la salida se pipea en Windows; cubre direct-run sin PYTHONPATH. tools.py v1.8.51 | `scm/azdo/tools.py`, `scm/main.py`, `scm/base_launcher.py`, `scm/{gcp,azure,aws,terminal,kpi_analyzer}/tools.py`, `test_utf8_stdio.py` |
| 2026-10-18 | 1.8.89 | **TUI estilo k9s (Textual) como interfaz por defecto** — `scm/tui/` nuevo; tabla de tools con `/` filtro, `:` comandos, Enter → `tools.py --run <key>` (subprocess con terminal suspendida), `:outcome` browser. `--classic` para el menú. tools.py v1.8.50 | `scm/tui/`, `scm/azdo/tools.py`, `scm/main.py`, `scm/requirements.txt` |
| 2026-10-17 | 1.8.88 | **Menú AZDO: descripciones cortas restauradas** — revierte el enriquecimiento de `fd4bdf9`; se conserva `--max-releases` (opción 15). tools.py v1.8.49 | `scm/azdo/tools.py` |
| 2026-10-17 | 1.8.87 | **Reintentos ante fallos transitorios de red (VPN/WSL Errno 101)** — `pipeline_updater/azdo_client.py` migra a `requests.Session` + `HTTPAdapter(Retry)` (3 reintentos, backoff 1.5/3/6s, 502/503/504); `scm_inspection_remediator.AzdoClient._send` reintenta `ConnectionError`/`Timeout` además de 429/5xx; `pipeline_cd_update_release` gana `_urlopen_with_retry` (backoff 2/4/6s, HTTPError sin reintento). Tests: +4 remediator, +4 update_release, patches de tests actualizados a `requests.Session.put` | `pipeline_updater/azdo_client.py`, `pipeline_updater/__init__.py` (v1.8.34), `scm_inspection_remediator.py`, `pipeline_cd_update_release.py` (v1.8.33), `test_scm_inspection_remediator.py`, `test_update_release.py`, `test_update_release_definition.py`, `test_disable_pipeline.py` |
| 2026-10-15 | 1.8.86 | **Tool 15: pestaña "Charts" en el Excel** — `_add_charts_sheet` (openpyxl, hojas `_data_*` ocultas, patrón de opción 16): histogramas de stages/tasks por pipeline, scatter stages↔tasks, Pareto de releases por stage, cuellos de botella de tránsito (hrs), donuts de estado último release y obsolescencia, cadencia de deploy por stage. Script v1.0.5. Tests: +4 (28/28) | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/azdo/test_cd_detailed_inventory.py` |
| 2026-10-15 | 1.8.85 | **Tool 15: `environments`→`stages` + `environmentsCount`→`stagesCount`** — consistencia con `tasksPerStage_*`/`releasesPerStage_*`. Opción 17 (prod_deploy) lee ambas keys del cache CD para compatibilidad. Script v1.0.4. Tests: 24/24 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/azdo/cicd_inventory_prod_deploy.py`, `scm/azdo/test_cd_detailed_inventory.py` |
| 2026-10-15 | 1.8.84 | **Fix `ExportManager.export_csv`: perdía columnas dinámicas** — el header CSV se tomaba de la primera fila → columnas como `tasksPerStage_<stage>`/`var_<name>` presentes solo en otros pipelines se omitían. Ahora union de keys de todas las filas. ExportManager v1.8.33. Tests: +3 | `scm/export_manager.py`, `scm/tests/unit/test_export_manager.py` |
| 2026-10-15 | 1.8.83 | **Tool 15: stats de releases por stage** — nuevo arg `--max-releases` (default 100, `$expand=environments`, misma llamada API) y helper `_release_stage_stats` que agrega por stage via `definitionEnvironmentId`: columnas `releasesPerStage_<stage>` (releases que llegaron), `avgDaysPerStage_<stage>` (frecuencia promedio en días) y `avgHrsFromPrev_<stage>` (horas promedio desde el stage anterior dentro del mismo release). Más `totalReleasesAnalyzed`. Script v1.0.3. Tests: +4 (24/24) | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/azdo/test_cd_detailed_inventory.py`, `scm/azdo/tools.py` |
| 2026-10-15 | 1.8.82 | **Tool 15: `tasksPerStage_<stage>` como columnas dinámicas** — la columna combinada `tasksPerStage` se reemplaza por una columna por stage (`tasksPerStage_Develop`, `tasksPerStage_QA`, …) filtrable/ordenable en Excel, mismo patrón que `var_<name>`; `totalTasks` se conserva. Script v1.0.2. Tests: 20/20 | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/azdo/test_cd_detailed_inventory.py`, `scm/azdo/tools.py` |
| 2026-10-15 | 1.8.81 | **Menú enriquecido: descripciones detalladas de las 35 herramientas** — cada entrada explica qué hace, qué detecta, flags clave, salidas (Excel/CSV/JSON/HTML), exit codes para gates y relaciones entre flujos (14/15→16, 15→17, 44→41/42). Solo textos, sin cambios funcionales. tools.py v1.8.48 | `scm/azdo/tools.py` |
| 2026-10-15 | 1.8.80 | **Tool 15 (`cicd_inventory_cd_detailed`): conteo de tareas por stage** — el inventario exportaba `environmentsCount` y nombres pero no cuántas tareas tiene cada stage. Nuevo helper `_count_stage_tasks` suma `deployPhases[].workflowTasks[]` por ambiente (cubre agent/agentless/deployment-group) y agrega columnas `totalTasks` y `tasksPerStage` (`"Develop: 2 / QA: 3 / Prod: 0"`) al Excel/CSV/JSON. Script v1.0.0 → v1.0.1. Tests: +5 (20/20) | `scm/azdo/cicd_inventory_cd_detailed.py`, `scm/azdo/test_cd_detailed_inventory.py` |
| 2026-10-13 | 1.8.79 | **Opción 44: `RULE_5_OVERRIDE` ahora es accionable + reglas desconocidas ya no se descartan** — Bug: solo `RULE_1_SECRET`/`STAGE_VARIABLES` producían ajustes; `RULE_5_OVERRIDE` y `SECURITY_SCAN` caían en `continue` → `rules`/`manual` vacíos → el flujo salía tras el descubrimiento sin ofrecer template ni aplicación. `RULE_5_OVERRIDE` genera `update` con `allowOverride: false` (bloquea "settable at release time", conserva valor e `isSecret`) verificando el flag en definición y snapshot del release. Reglas sin accionable → pendientes manuales visibles. Nuevo flag `force` en `add_rule`. Tests: +9 (`TestRule5Override`, `TestUnknownRulesManual`), 112/112 módulo. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-09 | 1.8.74 | **Fix opción 46: "Archivos generados" impreso dos veces** — el flujo corría `apply_template` dos veces (preview dry-run + PUT real) y **cada una escribía** su propio BACKUP_DESTINO/ORIGEN/UPDATER con timestamps distintos → bloque duplicado en consola y archivos dobles en disco. Nuevo parámetro `write_files`: el preview previo a un PUT real es solo de cómputo (`write_files=False`); el apply definitivo escribe e imprime una sola vez. En modo dry-run el preview sigue escribiendo los archivos (es la corrida final). Tests: +1 (100 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.18), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-09 | 1.8.73 | **Opción 46: nombres de archivo con `<srcId>-to-<dstId>`** — los archivos del apply (`ORIGEN_`, `BACKUP_DESTINO_`, `UPDATER_`) y el reporte `EVIDENCIA_` ahora llevan ambos definitionIds (ej. `UPDATER_3687-to-1899_LAB-X_<ts>.yaml`). El srcId se resuelve de `--source-id` → `metadata.source.definition_id` de la template → dígito del nombre `pipe_cd_(full|updater)_<id>_*.yaml`; fallback `src`. Nuevo helper `_ids_tag`, parámetros `source_id` en `apply_template` e `ids_tag` en `backup_definition`. Tests: +4 (99 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.17), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-09 | 1.8.72 | **Opción 46: comentario del PUT = resumen de todo lo actualizado** — el `comment` de revisión (historial AzDO) se construye al final del apply con el summary completo: diff de stages/variables, target, estrategia, stages conservados/nuevos/sobrescritos, variables, preserve aplicado/sin valor, alias remapeados, placeholders sin resolver. Encabezado: `--comment` → `metadata.comment`/`description` de la template → autogenerado (antes era un texto estático fijado antes de calcular los cambios). Nuevo parámetro `template_comment` separado de `comment` (override). Se excluyen rutas de archivos locales (backup/yaml). Tests: +2, 95 módulo. | `scm/azdo/pipeline_cd_template.py` (v1.0.16), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-09 | 1.8.71 | **Opción 46: reporte de evidencia con colores de terminal** — la sección "Salida de consola" del `EVIDENCIA_*.html` ahora reproduce los estilos del terminal: `Console(record=True)` + `export_html(theme=MONOKAI, inline_styles, code_format="{code}")` dentro del `<pre class="console">` oscuro (cyan/green/red/dim/bold exactos). Las respuestas de `Prompt.ask`/`Confirm.ask` se ecean en `dim` al buffer de Rich (no quedan en el record por sí solas). Fallback sin Rich: transcript ahora guarda `(texto, estilo)` y se renderiza como spans con mapa `_STYLE_COLORS`→CSS. Tests: +2 (93 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.15), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-09 | 1.8.70 | **Fix opción 46: PUT sin comentario de revisión y descripción del origen pisada** — el apply enviaba `description` de la template (la del pipeline origen, p.ej. `commitPropertiesRollback`) sobre el destino y ningún `comment` de revisión. Ahora el PUT lleva `comment` desde `--comment` → `metadata.comment`/`description` de la template → autogenerado, y `description` conservada del destino por defecto (`--description` la sobreescribe). `load_template()` nuevo devuelve `(definition, metadata)`; `load_template_definition()` preserva la firma. Prompt interactivo del comentario; metadato `comment` en el reporte de evidencia. Tests: +7 (90 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.14), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-09 | 1.8.69 | **Opción 46: reporte de evidencia HTML** — todo lo que se imprime en consola (incluidos prompts y respuestas del modo interactivo, que no quedan en el buffer de Rich) se registra en un transcript y se vuelca a `outcome/reports/EVIDENCIA_pipe_cd_template_<ts>.html` al terminar: metadatos del run (org/proyecto/modo/parámetros), archivos generados, salida completa y resultado (aplicado/dry-run/cancelado/error). Se genera en modo interactivo y CLI, en éxito o error (wrapper `_run` con `finally`). Fix: `sys.stdout.reconfigure(utf-8)` en Windows (caracteres como `←` crasheaban sin Rich). Tests: +5 (83 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.13), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md`, `README.version.md`, `VERSION` |
| 2026-10-09 | 1.8.61 | **Opción 46↔41: template updater DSL ahora porta los artifact filters** — `build_updater_template` emite `artifact_filters` por stage (alias resuelto en destino vía `$auto:<Tipo>`; alias literal + warning si ambiguo; all-or-nothing si una condition no es reconstruible) y `artifact_alias_map` para remapear `alias`/`artifactAlias` dentro de `deployPhases` (downloadInputs). Nuevo soporte `artifact_alias_map` en `UpdateEngine._add_stage` (v1.8.33) y propagación en `parallel_executor`. Verificado E2E con TemplateParser+UpdateEngine reales. Tests: +19. | `scm/azdo/pipeline_cd_template.py` (v1.0.12), `scm/azdo/pipeline_updater/update_engine.py`, `scm/azdo/pipeline_updater/parallel_executor.py`, `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.60 | **Opción 46: metadata del `UPDATER_*.yaml` renombrada a `comment`** (consistente con el `comment` de las templates exportadas). | `scm/azdo/pipeline_cd_template.py` (v1.0.11), `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.59 | **Opción 46: `UPDATER_*.yaml` documenta el apply** — su `metadata.comment` lleva el resumen completo (estrategia, stages nuevos/conservados/sobrescritos, variables, preserve, alias remapeados). Tests: +1 (59 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.10), `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.58 | **Fix opción 46: remap de alias cubre `downloadInputs[].alias`** — además de `conditions[].name`/`artifactAlias`, reescribe el alias del artifact download input dentro de `deployPhases[].deploymentInput.artifactsDownloadInput` de los stages nuevos. Tests: +1 (58 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.9), `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.57 | **Fix opción 46: artifact filters de stages nuevos apuntaban al alias del origen** — al preservar `artifacts`/`triggers` del destino, las condiciones `conditionType: artifact` de los stages agregados por la template referenciaban el alias origen → AzDO las ignoraba. `remap_artifact_aliases` remapea alias origen→destino en conditions/triggers/gates/deployPhases tras preserve (match por `definitionReference.definition.name`, fallback posicional). Tests: +6 (57 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.8), `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.56 | **Opción 46: bloque "Archivos generados" en consola** — tras el preview y tras el PUT se listan explícitamente las rutas de `BACKUP_DESTINO` (yaml+json), `ORIGEN` y `UPDATER`. Fix: llamada duplicada a `apply_template` en el preview eliminada. | `scm/azdo/pipeline_cd_template.py` (v1.0.7) |
| 2026-10-09 | 1.8.55 | **Opción 46: 3 YAML con prefijos por apply** — `ORIGEN_*.yaml` (template), `BACKUP_DESTINO_*.yaml|.json` (estado previo) y `UPDATER_*.yaml` (payload final con metadata targetId/strategy/dryRun), todos en `outcome/backups/template/` y escritos también en dry-run. | `scm/azdo/pipeline_cd_template.py` (v1.0.6), `scm/azdo/README.md` |
| 2026-10-09 | 1.8.54 | **Fix opción 46: VS402874 ranks no consecutivos + YAMLs siempre** — merge concatenaba envs con `rank` originales → PUT rechazado; ahora el payload renombra `rank` 1..N. Los 3 YAML se guardan siempre (incluso dry-run): backup destino JSON+YAML + `updater_result_<id>_*.yaml` con el payload final + metadata. Label del diff: "stages reemplazados" → "stages en ambos" / "stages solo en destino". Tests: +2 (51 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.5), `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.53 | **Opción 46: estrategia merge como default del apply** — `merge_definitions`: stages nuevos de la template se agregan, compartidos se conservan salvo overwrite por stage (`--overwrite-stages ask/all/none/CSV`; `ask` pregunta una vez y cachea decisiones entre dry-run y PUT), stages solo en destino intactos, variables preservadas salvo `--update-vars`. Stage sobrescrito conserva `id` del destino. `--strategy replace` = reemplazo total anterior. Tests: +8 (49 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.4), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md` |
| 2026-10-09 | 1.8.52 | **Opción 46: preserve de stages completos** — `--preserve env.<STAGE>` preserva el environment entero del destino (reemplaza mismo nombre en template o lo agrega si falta; conserva `id`, quita `releaseId`/`badgeUrl`/`queue`); `env.*` preserva todos los stages del destino. Tests: +4 (41 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.3), `scm/tests/unit/test_pipeline_cd_template.py` |
| 2026-10-09 | 1.8.51 | **Opción 46: backup YAML del destino + `--preserve` anti-overwrite** — el apply (PUT reemplazo total) "planchaba" los `artifacts`/`triggers` del origen sobre el destino (p.ej. cambiaba el build artifact al del pipeline origen). Nuevo flujo: GET destino → backup **JSON+YAML** del destino original en `outcome/backups/template/` → relee el YAML → `preserve_from_target` copia las rutas preservadas del destino al payload → placeholders `[[target.*]]` → PUT. `--preserve` default `artifacts,triggers`; rutas soportadas: campo top-level (`artifacts`, `triggers`, `releaseNameFormat`, `variableGroups`, `variables`…), `var.<NOMBRE>`, `env.<STAGE>.<campo>`; `none` desactiva. Prompt de preserve en modo interactivo. Tests: +13 (37 módulo). | `scm/azdo/pipeline_cd_template.py` (v1.0.2), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md` |
| 2026-10-09 | 1.8.50 | **Opción 27: outcome dir global** — `BACKUP_DIR` dejaba de ser relativo al cwd; `_resolve_outcome_dir()` aplica `DEVSECOPS_OUTPUT_DIR` > `config.json global.output_dir` > `scm/outcome`, alineado con el resto del toolbox. | `scm/azdo/pipeline_cd_backup_restore.py` (v1.8.50) |
| 2026-10-09 | 1.8.49 | **Fix opción 27: HTTP 400 en PUT de rollback** — el payload histórico incluía campos read-only (`url`, `_links`, `lastRelease`, `createdOn`, `modifiedBy`…) y `id` de environments inexistentes en la definición actual (stages recreados entre revisiones → AzDO rechaza IDs huérfanos). Se limpian campos de sistema y se conserva `id` de env solo si existe en la actual; si no se omite y AzDO lo recrea. `api_put`/`api_post` ahora propagan el **body del error HTTP** para diagnóstico real. Tests: +2. | `scm/azdo/pipeline_cd_backup_restore.py` (v1.8.49), `scm/tests/unit/test_pipeline_cd_backup_restore.py` |
| 2026-10-09 | 1.8.48 | **Fix opción 27: crash del backup previo al rollback con `variableGroups` int** — `resolve_names` llamaba `.get("id")` sobre refs de variable groups que AzDO devuelve como enteros → `'int' object has no attribute 'get'`; el rollback abortaba en el paso de backup sin modificar la definición. Acepta int o dict a nivel definición y environment. Test: +1. | `scm/azdo/pipeline_cd_backup_restore.py` (v1.8.48), `scm/tests/unit/test_pipeline_cd_backup_restore.py` |
| 2026-10-08 | 1.8.47 | **Opción 27: rollback de definición por revisión historica** — nuevos modos `list-revisions` y `rollback` en `pipeline_cd_backup_restore.py`. `GET /definitions/{id}/revisions` lista las últimas N revisiones (default 5, `--top-revisions`) con fecha/autor/tipo/comentario. `--mode rollback --pipeline-id N` muestra la tabla, permite elegir revisión (o `--to-revision`), presenta diff revisión↔actual, pide confirmación (`--yes` la omite, `--dry-run` no modifica), crea **backup automático del estado actual** antes del PUT y envía el payload con `id`/`revision` actuales (concurrency check). Secretos `null` conservan el valor del destino. Submenú interactivo gana opción 8. Tests: +15 (`test_pipeline_cd_backup_restore.py`). | `scm/azdo/pipeline_cd_backup_restore.py` (v1.8.47), `scm/azdo/tools.py` (v1.8.47), `scm/tests/unit/test_pipeline_cd_backup_restore.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.46 | **Opción 46: placeholders `[[target.*]]`** — en la template full, cualquier string puede contener `[[target.<ruta>]]` y se resuelve contra la definición **destino** al aplicar (`resolve_target_placeholders` recursivo antes del PUT). Rutas: `name`, `id`, `path`, `artifact.alias`/`artifact.name` (+`artifact.N.*`), `var.<NOMBRE>` (variable release destino), `env.<STAGE>.var.<NOMBRE>` (variable de stage destino, stage case-insensitive). Ej.: `value: "[[target.artifact.alias]]"` toma el alias del artifact del pipeline destino. Placeholders no resolubles quedan literales y se reportan en el diff (`⚠ placeholders sin resolver`). La sintaxis queda documentada en el `metadata.comment` de cada template generada. Tests: +11. | `scm/azdo/pipeline_cd_template.py` (v1.0.1), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.45 | **Nueva opción 46: Pipeline CD Template Export/Apply** — `pipeline_cd_template.py` extrae la definición completa de un pipeline CD (`--source-id`) y genera en `outcome/templates/`: (1) **`pipe_cd_full_<id>_<nombre>.yaml`** — definición normalizada (sin campos de servidor: id/revision/_links/env ids), secretos con `value: null` (al aplicar conservan el valor del destino si la variable existe), e IDs resueltos a nombres (`resolved_names`: queues, variable groups, task groups). (2) **`pipe_cd_updater_<id>_<nombre>.yaml`** — template DSL de la opción 41 con un `action: add` por stage (definición embebida) + variables release. **Apply**: `--target-id` hace PUT del template sobre otro pipeline — backup previo en `outcome/backups/template/`, diff de stages/variables, `--dry-run` y confirmación `--yes`. Acepta `--template <yaml>` para aplicar una exportada antes. `AzdoClient` gana `put()`. Tests: +13. | `scm/azdo/pipeline_cd_template.py` (v1.0.0), `scm/azdo/scm_inspection_remediator.py` (put), `scm/azdo/tools.py` (opción 46), `scm/tests/unit/test_pipeline_cd_template.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.44 | **Opción 45: Comparación 1 elemento-por-elemento (contenido)** — cuando el log del apply imprime los objetos resultantes (`kubectl apply -o yaml`), se extraen como YAML (`extract_manifest_docs`) y se comparan contra el manifiesto a nivel de campo: `diff_applied_objects` normaliza el objeto del server (`normalize_applied_object` quita `status`, `resourceVersion`, `uid`, `managedFields`, `last-applied-configuration`…) y verifica que **los campos declarados por el manifiesto** estén presentes e iguales en el aplicado (`_diff_subset` — los defaults del server no cuentan como drift). Resultado por elemento: **+ en prod sin estar en manifiesto** (finding `EXTRA_IN_PROD` MEDIUM — existe en producción fuera del manifiesto aplicado), **− en manifiesto sin objeto en resultado**, **= coincide**, **~ difiere** (finding `SPEC_DIFFERS` MEDIUM con `path: manifiesto → aplicado`). Objetos con placeholders (`#{var}#`) se excluyen del diff. Consola y HTML muestran el bloque "Elemento por elemento" (HTML con `<details>` por objeto que difiere); si el apply no imprime objetos YAML se indica explícitamente. Tests: +14. | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.9), `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.43 | **Opción 45: escala a +2000 pipelines** — (1) `$top` del listado de definitions sube 200→1000 (máximo aceptado por VSRM): ~3 requests en vez de 11+ para proyectos grandes. (2) Selector de solo IDs (`905`, `1,2,3`) **omite el listado completo** y hace `GET /definitions/{id}` directo por cada ID (`selector_all_numeric`) — con 2000+ pipelines la selección por ID pasa de descargar todo el catálogo a 1 request por pipeline; ID inexistente → warning claro. Selectores `all`/substring mantienen el listado paginado + fallback por ID de v1.8.42. Tests: +5 (`selector_all_numeric`). | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.8), `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.42 | **Opción 45: fix paginación de definitions + fetch directo por ID** — `list_release_definitions` solo descargaba la primera página (~200): VSRM devuelve el continuation token en el header `x-ms-continuationtoken`, no en el body JSON, por lo que IDs como 905 no se encontraban ("Sin definitions que matcheen"). Ahora lee el token del header (con fallback al body). Además, tokens numéricos sin match en el listado intentan `GET /definitions/{id}` directo (`fetch_definition_by_id`) — rescata IDs válidos aunque el listado esté incompleto; 404/error → warning, no crash. `AzdoClient.get/_send` aceptan `return_headers=True` (aditivo, compatible). Tests: +10 (paginación por header/body, `missing_numeric_tokens`, `fetch_definition_by_id`). | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.7), `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.41 | **Opción 45: dos comparaciones explícitas** — (1) *Comparación 1 — manifiesto ↔ apply* del último release efectivo: tasks capturadas, objetos/verdicts, y listas exactas "En manifiesto SIN línea en apply" / "Aplicado sin aparecer en manifiesto" (consola y HTML). (2) *Comparación 2 — manifiesto actual vs release previo*: `diff_manifest_objects` doc-a-doc por canonical YAML → objetos añadidos / eliminados / sin cambio / **cambiados con extracto unified-diff** (hasta 8 líneas +/-); en HTML los diffs van en `<details><pre>` colapsables. Tests: +3 (`diff_manifest_objects`, sección Comparación 2 en HTML). | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.6), `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.40 | **Opción 45: consistencia explícita de las 3 tasks + links AzDO en HTML** — (1) Nueva sección `Consistencia manifiesto ↔ apply` por pipeline (consola y HTML): qué tasks de manifiesto/apply se capturaron, cuántos objetos/verdicts produjeron, y las diferencias exactas en dos listas — "En manifiesto SIN línea en apply" y "Aplicado sin aparecer en manifiesto". (2) HTML: tabla resumen con anchors `#def-N` al detalle; nombre del pipeline linkea a la definición en AzDO (`_release?definitionId=`), el release a `_releaseProgress?releaseId=`; la sección de consistencia queda en cada detalle. Tests: +9 (consistency_summary, links/anchors). | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.5), `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.39 | **Fix opción 45: export por defecto + resumen completo** — (1) El prompt de `--output` caía a `excel` (default global) que no es válido para la 45 → Enter no exportaba nada; ahora el default efectivo es `all`. (2) La tabla resumen ahora lista **todos** los pipelines — omitidos al final con columna Estado (deploy status o causa del skip); errores reales siempre visibles aunque se filtre por severidad alta. (3) Logs de manifiesto vacíos generan `EMPTY_LOG`; logs de manifiesto con contenido pero sin docs YAML → `MANIFEST_NO_DOCS` INFO. Tests: +3 (60 módulo). | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.4), `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.38 | **Opción 45: tabla objeto×verdict + reporte HTML** — (1) El análisis de las 3 tasks (get manifest / show manifest / kubectl apply) ahora se presenta como **tabla por pipeline**: Objeto · NS · En manifiesto · Verdict apply · Severidad · Regla (`build_object_rows` reusa `map_verdicts`); findings sin objeto (DEF_RELEASE_DRIFT, APPLY_ERROR…) debajo. (2) `--output html|all` genera `manifest_drift_*.html` autocontenido en `outcome/`: resumen con badges de severidad + detalle por pipeline (release, diff, tabla de objetos, findings) + lista de omitidos. (3) Auto-descarga de tasks con "manifest" en el nombre aunque no matcheen el regex. (4) Nueva señal `NO_MANIFEST_TASKS` (INFO) cuando ninguna task produjo log. (5) El JSON exportado omite el canonical YAML (`objects`). Tests: +6 (build_object_rows, build_html_report). | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.3), `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.37 | **Fix opción 45 tras primer run real** — (1) crash `KeyError` en `print_summary` con diff vacío (`d.get`). (2) `parse_apply_log` soporta formato kubectl < 1.18 (`kind "name" configured`), verdicts `replaced`/`(dry run)` y el warning genérico antiguo → `OLD_APPLY_WARNING`. (3) Deployments API deduplicada por `release.id` — antes `--prev-release` podía devolver el mismo release por attempts. (4) Objetos con placeholders sin renderizar (`#{var}#`) → `UNRENDERED_NAME` INFO en vez de `NOT_APPLIED` MEDIUM. (5) Inputs ausentes ≡ defaults falsy → menos ruido en `task_inputs_changed`. (6) Tasks apply-typed detectadas por inputs (`command: apply` / `kubectl apply` inline) aunque el displayName no matchee. (7) Nuevas señales `APPLY_NO_VERDICTS`/`EMPTY_LOG` para diagnosticar logs sin salida. (8) `--show-skipped` — los ~120 pipelines sin stage/deploy se colapsan en conteo. Tests: +16. | `scm/azdo/azdo_release_manifest_drift.py` (v1.0.2), `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.36 | **Fix opción 45: org como URL + stage Producción** — (1) `AzdoClient`/`get_azdo_params` normalizan `--org`: el launcher pasa `azdo.organization_url` completa (`https://dev.azure.com/ORG`) y el cliente la concatenaba al host vsrm → HTTP 400. Ahora se extrae el nombre de la org en ambos puntos. (2) `find_stage_env` agrega match por sufijo `duction` → cubre stages `Production`/`Producción` sin depender del nombre exacto. Tests: +5. | `scm/azdo/scm_inspection_remediator.py`, `scm/azdo/azdo_release_manifest_drift.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-08 | 1.8.35 | **Nueva herramienta: Release Manifest Drift (opción 45)** — `azdo_release_manifest_drift.py` audita la consistencia del stage Production de pipelines CD: selección `all`/ID/lista/substring; último deploy efectivo vía Deployments API; logs de tasks de manifiesto (`get file k8-manifest`, `show manifest`, `kubectl apply`); diff def-vs-snapshot (tasks/versión/**inputs**/variables); detección de manipulación del cluster — `NOT_MANAGED_BY_APPLY` (sin anotación last-applied) y `EXTERNAL_MODIFICATION` (`configured` con YAML idéntico al release previo, flag `--prev-release`). Parser tolerante a ruido de log (`_YAMLISH` fallback), matching de tasks por regex configurable, paralelo por pipeline, export JSON/CSV, exit 2 si severidad ≥ HIGH. Launcher: prompts para `--definition-ids`, `--task-patterns`, `--prev-release`; defaults de stage/output específicos de la 45. Tests: +30. | `scm/azdo/azdo_release_manifest_drift.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_azdo_release_manifest_drift.py`, `scm/azdo/README.md` |
| 2026-10-07 | 1.8.30 | **Pipeline Updater: default `allowOverride` → `false`** — El engine de definiciones (opción 41) creaba variables nuevas con `allowOverride: true` cuando la regla no lo especificaba ("Settable at release time" marcado). Default cambiado a `false`; `update` preserva el flag y reglas explícitas (`allowOverride: true`) siguen funcionando. Complementa v1.8.29 (que ya fijaba `false` en las reglas del remediator). Test `test_add_variable_default_allow_override` actualizado. | `scm/azdo/pipeline_updater/update_engine.py`, `scm/azdo/pipeline_updater/test_triggers.py`, `scm/azdo/README.md` |
| 2026-10-07 | 1.8.29 | **Fix `allowOverride` ("Settable at release time") en opción 44** — Las reglas `add`/`update` ahora llevan `allowOverride: false`: antes el updater de definiciones creaba variables nuevas con `allowOverride: true` por default (bug: todas quedaban setteables) y el engine de release forzaba `allowOverride: True` en `build_var_entry`. El engine ganó el campo `allowOverride` en extras de `global_vars`/`env_vars` (explícito → se aplica; ausente → preserva el flag actual; variable nueva → `true` por back-compat). El editor conserva el flag al revertir remove→update. Tests: +5 (`TestAllowOverride`). | `scm/azdo/scm_inspection_remediator.py`, `scm/azdo/pipeline_cd_update_release/pipeline_cd_update_release.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-07 | 1.8.28 | **SCM Inspection Remediator: resumen de cambios → `metadata.comment`** — El comentario simplificado (`rules_summary`) ahora viaja en `metadata.comment` en vez de `description`: ambos engines lo envían en el PUT (opción 41 → `definition.comment` = historial de revisiones de la definición; opción 42 → `release.comment`). `metadata.description` vuelve a ser solo el objetivo del template. El comentario `#` al inicio del archivo se conserva. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-07 | 1.8.27 | **SCM Inspection Remediator: comentario simplificado en templates** — `rules_summary()` genera un resumen compacto de todos los cambios (`+var@Stage=val`, `~var@Stage`, `-var@release`, 🔒/🔓; secretos enmascarados, notas internas excluidas) que se escribe como comentario `#` en la primera línea del YAML **y** dentro de `metadata.description` — visible tanto al inspeccionar el archivo como al cargarlo con las opciones 41/42. Aplica a `pipe_cd_inspection_fix_*` (definición) y `release_inspection_fix_*` (release). Tests: +1 (`test_comentario_simplificado_en_yaml`). | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-07 | 1.8.26 | **SCM Inspection Remediator: existencia verificada contra el release** — `build_actionables` ahora acepta `release` y comprueba también las variables de la instancia inspeccionada. Fix real: una variable solo en el snapshot del release (ausente en la definición, p. ej. `tuSecret`) iba a "manual / ya ausente" y no podía eliminarse — ahora genera `remove`/`update` con nota "existe solo en el release" (el engine opción 42 la aplica; en la definición es no-op). `RULE_1_SECRET` ya no manda a manual cuando el valor no es legible: toma el valor del release si existe y aplica `isSecret: true` preservando el valor; solo queda manual si la variable no existe en definición ni en release. Tests: +6 (`TestReleaseFallback`). | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-06 | 1.8.25 | **Aplicación a release via engine existente (opción 42)** — La opción 44 ya no hace PUT directo: genera `release_inspection_fix_<relId>_<ts>.yaml` en formato `pipeline_cd_update_release` y lo aplica por subprocess (backup + tabla de cambios + PUT del engine). El engine ganó campos `isSecret`/`action: remove` por variable y preserva `isSecret` al actualizar vars secretas (bugfix). | `scm/azdo/scm_inspection_remediator.py`, `scm/azdo/pipeline_cd_update_release/pipeline_cd_update_release.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-06 | 1.8.24 | **SCM Inspection Remediator: menú en bucle + redeploy del stage** — El menú de aplicación reaparece tras cada acción (hasta `0`/`1`); tras aplicar al release se ofrece re-correr el deploy del stage inspeccionado (`PATCH environments/{id} status=inProgress`; `--redeploy` en CLI). Nota UX: el YAML es solo para la definición; el release usa PUT directo. `AzdoClient._send` unifica GET/PUT/PATCH. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-06 | 1.8.23 | **SCM Inspection Remediator: prompt de Release ID interactivo** — El modo interactivo ahora pregunta el Release ID tras el Definition ID (Enter = último run del stage; un ID específico inspecciona ese release y queda como destino default de las opciones `4`–`6`). Input no numérico → fallback al último. Hint CLI del submenú con ejemplos `--release-id`/`--target`. | `scm/azdo/scm_inspection_remediator.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-06 | 1.8.22 | **SCM Inspection Remediator: aplicar a un Release (instancia)** — Nuevo destino de aplicación además de la definición: PUT directo sobre `release.variables`/`environments[].variables` del último release descubierto o uno específico. Soporta `add`/`update`/`remove`/`isSecret` (incl. desmarcar), backup en `outcome/backups/` y confirmación `[s/N]`. Menú con opciones `4`/`5`/`6` y flag `--target definition|release|both` en CLI. Sección 9 del README actualizada. | `scm/azdo/scm_inspection_remediator.py`, `scm/azdo/tools.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md` |
| 2026-10-06 | 1.8.21 | **Docs: sección funcional de la opción 44** — Nueva sección `9 · SCM Inspection Remediator` con flujo interactivo, menú de confirmación completo, opciones del editor y detalle de `[r]` (recarga ajustes desde las violaciones del Definition ID del pipeline CD, sin re-consultar AzDO). | `scm/azdo/README.md` |
| 2026-10-06 | 1.8.20 | **SCM Inspection Remediator: `[r]` recargar ajustes** — Nueva opción en la confirmación: reconstruye los ajustes candidatos desde las violaciones conservando los valores pendientes capturados y los removes; descarta las ediciones manuales de `e`/`v`. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-06 | 1.8.19 | **SCM Inspection Remediator: toggle isSecret (`k`)** — En el editor de ajustes (`e`/`v`), `k` marca una variable como secreta (`isSecret: true`) o la desmarca explícitamente (`isSecret: false` — el updater aplica el desmarque). Indicadores 🔒/🔓 en la tabla; no aplica a `remove`. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-06 | 1.8.18 | **SCM Inspection Remediator: acción real en notas + edición puntual** — (1) Las reglas reflejan lo que el updater hará: add sobre existente → update ("ya existe — se actualiza"), mismo valor → "sin cambio" (sin regla), update/remove inexistente → omitida/ya ausente, update con otro valor → "sobrescribe valor actual" vs "existía vacía — se rellena"; la fuente de paridad excluye el stage destino (adiós "copiado de Production" sobre Production). (2) `[v]` en la confirmación: edición puntual por `nombre` o `nombre@stage`. (3) Contraste: prompts del editor/captura en bold con colores (cyan Enter / green texto / red e / yellow i). | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-06 | 1.8.17 | **SCM Inspection Remediator: 'Ajustes candidatos' + edición uno-a-uno** — La sección de acciones se renombra a "Ajustes candidatos" con la misma tabla coloreada del resumen. Nueva opción `[e]` en la confirmación: recorre cada ajuste permitiendo conservar (Enter), cambiar valor (texto), eliminar variable (`e`) o descartar el ajuste (`i`). | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-06 | 1.8.16 | **SCM Inspection Remediator: UI Rich + remove/ignorar por variable** — (1) Migración completa a Rich: panel de descubrimiento, tabla de violaciones por severidad, resumen final con acciones en colores de alto contraste (add=verde, update=amarillo, remove=rojo, 🔒=isSecret, TBD=cyan); fallback ASCII en cp1252. (2) Variables pendientes ahora aceptan `e`=eliminar (regla `action: remove` donde exista) e `i`=ignorar, además de Enter=TBD y valor; `--remove NAME` para CLI. (3) El ciclo de corrección permite revertir entre valor/eliminar/manual. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-06 | 1.8.15 | **SCM Inspection Remediator: isSecret en adds por paridad + warning cross-ambiente** — (1) Fix: variables marcadas por `RULE_1_SECRET` se agregan ahora con `isSecret: true` cuando llegan por paridad a otro stage (ej. `ksaSecretManager` en Production-Rollback quedaba como texto plano). (2) Warning en plan/resumen cuando el valor se copia entre stages de ambientes distintos (`⚠ origen 'Develop' es ambiente 'dev' ≠ destino 'prod'`) — evita propagar valores de dev a producción sin revisión. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-05 | 1.8.13 | **SCM Inspection Remediator: resumen final + corrección antes de aplicar** — Tras el ciclo de valores pendientes se muestra el `Resumen FINAL de cambios` (regla, scope/stage y valor; secretos enmascarados, `TBD` visible). Confirmación: Enter genera el template, `[c]` permite corregir valores (Enter conserva / texto reemplaza / `s` regresa a manual) reconstruyendo las reglas, `[0]` sale. El resumen también se imprime en modo no interactivo antes de `--apply`/`--dry-run`. | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py` |
| 2026-10-05 | 1.8.12 | **SCM Inspection Remediator: ciclo de valores pendientes con default `TBD`** — Las variables sin valor fuente (paridad sin origen, contenido vacío, variables a nivel pipeline como `tuSecret`) ahora se recorren en un ciclo interactivo: Enter = `TBD`, valor escrito = se usa, `s`/`skip` = queda manual. Modo no interactivo: flag `--tbd` rellena todas las pendientes con `TBD`. `build_actionables` expone `pending` ({var: {scope, stages}}) y los helpers `collect_pending_values`/`fill_pending_default`. Tras resolver valores se reconstruyen las reglas y el template incluye los `add`/`update` resultantes. Tests: +7 en `test_scm_inspection_remediator.py` | `scm/azdo/scm_inspection_remediator.py`, `scm/tests/unit/test_scm_inspection_remediator.py`, `scm/azdo/README.md`, `VERSION`, `README.version.md` |
| 2026-10-05 | 1.8.11 | **Opción 44: SCM Inspection Remediator** — Nueva tool `scm_inspection_remediator.py` con submenú (interactivo/CLI). Descubre violaciones del stage 'SCM Inspection' de un pipeline CD (mismo descubrimiento que `inspection_errors.sh` portado a Python: definición → último deployment → release → logs de tareas → parser de bloques `##[warning]/##[error]`). Convierte violaciones en reglas `update.variables` del motor de templates: `RULE_1_SECRET` → `isSecret: true` preservando el valor actual; paridad → `add` con valor copiado del stage origen (`(de Stage)` del detalle); contenido → `update` con valor de otro stage; sin fuente → pendiente manual o `--set NAME=VALUE`. Genera `pipe_cd_inspection_fix_<id>_<ts>.yaml` en outcome resuelto y lo aplica llamando directamente a `pipeline_updater` (opción 41) con dry-run/aplicar/solo-template. Además `inspection_errors.sh` genera columna `ACTION` en sus CSVs. Tests: `test_scm_inspection_remediator.py` (14) | `scm/azdo/scm_inspection_remediator.py` (nuevo), `scm/azdo/tools.py`, `scm/terminal/azdo_check_scm_inspection/inspection_errors.sh`, `scm/tests/unit/test_scm_inspection_remediator.py` (nuevo), `scm/azdo/README.md` |
| 2026-09-10 | 1.7.73 | **Pipeline Drift Analyzer: sin límite de descarga** — `get_release_definitions` ahora implementa paginación mediante `continuationToken` de la API de Azure DevOps. Se piden páginas de 200 resultados hasta agotar todos los pipelines, eliminando el límite anterior de `$top: 500`. Permite analizar drift en proyectos con más de 500 release pipelines. | `azdo_pipeline_drift.py` |
| 2026-08-08 | 1.0.9 | **Pipeline Updater: acción `move`** — Mover pipelines CD entre carpetas de Azure DevOps via template YAML. (1) `update.pipeline` con `action: "move"` cambia el campo `path` de la definición de release. (2) Placeholder `{current}`: se reemplaza por el path actual del pipeline, permitiendo mover sin conocer el path previo (ej: `path: '\Decomiso{current}'`). (3) Path absoluto: también soporta paths fijos sin `{current}`. (4) `TemplateParser.get_pipeline_path()`: nuevo método. (5) `ParallelExecutor`: ramifica al flujo de move, resuelve `{current}`, setea `definition["path"]` y envía via PUT. (6) Snapshot automático antes de mover. (7) Template: `pipe_cd_move_to_folder.yaml`. (8) 27 tests en `test_template_move_to_folder.py` | `scm/templates/pipe_cd_move_to_folder.yaml` (nuevo), `scm/azdo/pipeline_updater/template_parser.py`, `scm/azdo/pipeline_updater/parallel_executor.py`, `scm/azdo/pipeline_updater/test_template_move_to_folder.py` (nuevo), `scm/azdo/pipeline_updater/__init__.py`, `scm/azdo/pipeline_updater/README.md`, `README.md` |
| 2026-06-03 | 1.3.7 | **Excel Diff Lado-a-Lado línea por línea** — Hoja "Diff Lado-a-Lado": una fila por línea de comparación con columnas `# Orig │ ◀ origen │ # Dest │ ▶ destino`. Colores por tipo: delete=rojo, insert=verde, replace=amarillo, equal=gris. Fila separadora por archivo con color de severidad. `freeze_panes` en fila 2 | `azdo_repo_properties_branch_diff.py` |
| 2026-06-03 | 1.3.6 | **Vista lado-a-lado sin líneas vacías entre filas** — `show_lines=False` en la tabla Rich elimina el separador horizontal entre cada fila | `azdo_repo_properties_branch_diff.py` |
| 2026-06-03 | 1.3.5 | **Fix orden columnas y números de línea en vista lado-a-lado** — Columna izquierda = source/origen, derecha = target/destino. Números de línea independientes por lado (`ln_src`/`ln_tgt`): incrementa solo en el lado donde existe la línea | `azdo_repo_properties_branch_diff.py` |
| 2026-06-03 | 1.3.4 | **Fix descarga de ambas ramas para comparativa** — `_process_changes()` ahora descarga siempre `sc` y `tc` (antes ponía `None` para ADD/DELETE). Re-evalúa `change_type` con contenido real: ambos presentes+distintos→EDIT activa vista lado-a-lado | `azdo_repo_properties_branch_diff.py` |
| 2026-06-03 | 1.3.3 | **Vista lado-a-lado en Properties Branch Diff v1.1.0** — Reemplaza unified diff por tabla Rich 4 columnas (`# │ origen │ # │ destino`). `build_side_by_side_rows()` usa `SequenceMatcher`; `_print_side_by_side()` muestra contexto configurable con separador `···`. **Fix exit codes quality gate** — `subprocess.run(check=True)` → `result.returncode`: 0=OK, 1=HIGH, 2=CRITICAL son resultados válidos; >2 es error real. Aplica en `run_tool`, `run_all`, `run_all_json` | `azdo_repo_properties_branch_diff.py`, `tools.py` |
| 2026-06-03 | 1.3.2 | **Nueva herramienta 20: `azdo_repo_branch_diff.py`** — Informe ejecutivo de impacto de cambios entre dos ramas de cualquier repositorio AzDO. Motor de clasificación de riesgo por archivo (24 reglas regex): CRITICAL (Dockerfile/Jenkinsfile/azure-pipelines/k8s/secretos), HIGH (pom.xml/package.json/migraciones SQL/application.yml), MEDIUM (código fuente .java/.py/.ts), LOW (tests/docs). Score 0-100 = suma ponderada por riesgo + bonus log(commits). Secciones del informe: Resumen Ejecutivo (score + barra visual), Distribución por categoría (barras %) , Archivos (tabla con emoji de riesgo), Commits (SHA/autor/fecha/mensaje), Estadísticas por autor, Recomendaciones automáticas. Export JSON/CSV/Excel (3 pestañas: Archivos/Commits/Resumen). Exit 0=OK/1=HIGH/2=CRITICAL. 63 pruebas unitarias. `tools.py` v1.3.2: herramienta 20 en grupo `quality` con handlers `--top-files/--top-commits/--no-commits/--no-authors` | `azdo_repo_branch_diff.py` (nuevo), `test_azdo_repo_branch_diff.py` (nuevo), `tools.py`, `config.json.template`, `README.md` |
| 2026-06-03 | 1.3.1 | **Nueva herramienta 19: `azdo_repo_properties_branch_diff.py`** — Compara la configuración de un componente (carpeta) entre dos ramas de un repositorio de propiedades en AzDO. Detecta diferencias que puedan impactar la calidad de un despliegue productivo. Severidad: CRITICAL (archivo eliminado en source), HIGH (contenido cambiado), MEDIUM (archivo nuevo), LOW (solo formato/comentarios), NONE (idéntico). Modo interactivo: selección de repo, componente y ramas con prompts Rich. Export JSON/CSV/Excel (3 pestañas). Exit code como quality gate (0=OK, 1=HIGH, 2=CRITICAL). 36 pruebas unitarias cubren diff engine, severity classifier, fallback por items API. `tools.py` v1.3.1: grupo `quality`, herramienta 19 con handlers `--source/--target/--component/--context/--severity/--only-diff/--no-content`. `config.json.template` con bloque `properties_branch_diff` | `azdo_repo_properties_branch_diff.py` (nuevo), `test_azdo_repo_properties_branch_diff.py` (nuevo), `tools.py`, `config.json.template`, `README.md` |
| 2026-05-09 | 1.7.2 | **JSON export universal + opción B (Ejecutar Todo + JSON):** (1) `cicd_inventory.py` — `--output json` exporta repos/ci/cd/relations en un único JSON con metadata; (2) `cicd_inventory_gke_pipelines.py` — ídem, exporta pipelines GKE con stages y último release; (3) `cicd_inventory_pending_approvals.py` — ídem, exporta aprobaciones pendientes; (4) `cicd_inventory_hotfix_branches.py` — ídem, exporta ramas hotfix; (5) `tools.py` — nueva opción **B** `Ejecutar Todo + JSON` que corre las 15 herramientas batcheables forzando `--output json` (tools con cache JSON se ejecutan sin `--output`); opción **A** ampliada de 4 → 15 tools; `_JSON_FORMAT_TOOLS` y `_CACHE_JSON_TOOLS` como constantes de clasificación | `cicd_inventory.py`, `cicd_inventory_gke_pipelines.py`, `cicd_inventory_pending_approvals.py`, `cicd_inventory_hotfix_branches.py`, `tools.py`, `README.md` |
| 2026-05-07 | 1.7.1 | `cicd_pipeline_status.py`: (1) Fix conteo pipelines CI/CD — paginación via `x-ms-continuationtoken`: `api_get_paginated()` acumula todas las páginas (`$top=1000` por página) en lugar de `$top=5000` en única llamada que ignoraba páginas adicionales; (2) Umbral de deprecación cambiado de 90 → **365 días** (1 año) para CI y CD | `cicd_pipeline_status.py`, `test_cicd_pipeline_status.py`, `README.md` |
| 2026-05-06 | 1.7.0 | Herramienta 18 `cicd_pipeline_status.py`: (1) Cache JSON en `outcome/.cache/` — TTL 24h, `--force-refresh`, `--use-cache-only`; (2) Excel con 3 pestañas: Datos / Resumen / Charts — 4 gráficos nativos openpyxl: Donut CI, Donut CD, Barras agrupadas CI vs CD por bucket de inactividad, Barras resumen ejecutivo | `cicd_pipeline_status.py`, `README.md` |
| 2026-05-05 | 1.6.9 | Nueva herramienta 18: `cicd_pipeline_status.py` — Reporte consolidado CI+CD: totales, deprecados, última actualización, estado. CI usa `queueStatus` (enabled/paused/disabled). CD infiere estado por días sin releases. `--inactive-days` configurable, `--type ci/cd/all`, `--only-deprecated`. Paralelo con workers para CD | `cicd_pipeline_status.py` (nuevo), `tools.py`, `README.md` |
| 2026-05-04 | 1.6.8 | Nueva herramienta 2b: `azdo_branch_lock_checker.py` — Lista ramas bloqueadas (isLocked) por repositorio. Tabla: Repo / Rama / Bloqueado por. Exporta json/csv/excel. Progress bar por repo | `azdo_branch_lock_checker.py` (nuevo), `tools.py`, `README.md` |
| 2026-04-30 | 1.6.7 | Fixes y mejoras en `cicd_inventory_prod_deploy.py`: (1) Fix crítico — Deployments API usa `completedOn` no `finishedOn`; (2) Artefactos: `build_id`/`build_number` ahora usan `version.id`/`version.name`; (3) Nueva columna `git_commit_sha` para artefactos tipo Git separados del CI Build; (4) Nuevas columnas `refresh_release_*` — detecta releases más recientes con el mismo build (config/variable refresh); (5) `deadline_status`, `days_since_prod_deploy` e `is_obsolete` recalculados con fecha efectiva del refresh release; (6) Error logging explícito por API call, fallback de environments desde deployments, fallback a releases expandidos cuando Deployments API no retorna prod | `cicd_inventory_prod_deploy.py`, `README.md` |
| 2026-04-29 | 1.6.6 | Nueva herramienta 17: `cicd_inventory_prod_deploy.py` — Rastrea último despliegue exitoso a Producción por pipeline CD. Lee cache CD previo, consulta releases con environments+artifacts. 20 columnas: pipeline, último release, deploy a prod (fecha/status/release), commit SHA, build ID/number, deadline (Vigente/Actualizar release), days_since_prod_deploy. Fix IndexError charts, PYTHONUTF8=1 en subprocess, --run-inventory con --offline | `cicd_inventory_prod_deploy.py` (nuevo), `cicd_inventory_health_score.py`, `tools.py`, `README.md`, `docs/Plan_Trabajo_Prod_Deploy.md` |
| 2026-04-27 | 1.6.5 | Pestaña Charts en Excel de Health Score: 13 gráficos nativos Excel + 1 tabla heatmap. P1 Stacked Bar, P2 Pie ratings, P3 Grouped Bar DORA, P5 Scatter score vs uso, P6 Treemap tecnologías, P7 Pareto críticos, P8 Tendencia histórica, P9 Riesgo Tecnológico por Área (combo bar+line con colores por salud), P10 Sankey Tecnología→Recomendación (stacked bar), P11 Radar DORA por Área (5 dimensiones top 5 áreas), P12 Bubble Esfuerzo vs Impacto (antigüedad×uso, tamaño=fallos), P13 Histograma MTTR (bins con gradiente), P14 Run Chart Fallos con UCL/LCL (desde cache histórico), Heatmap Technology Status vs Rating. Fix normalize_org. Flag --run-inventory con spinner. make_dist.ps1 incluye .cache/ en ZIP | `cicd_inventory_health_score.py`, `cicd_inventory_ci_detailed.py`, `cicd_inventory_cd_detailed.py`, `tools.py`, `README.md`, `make_dist.ps1` |
| 2026-04-26 | 1.6.4 | Implementación completa de 3 herramientas: `cicd_inventory_ci_detailed.py` (14), `cicd_inventory_cd_detailed.py` (15), `cicd_inventory_health_score.py` (16). Cache-first, multihilo, Rich spinners/progress, Excel 3 pestañas, scoring DORA/SRE 5 dimensiones, resumen final | `cicd_inventory_ci_detailed.py`, `cicd_inventory_cd_detailed.py`, `cicd_inventory_health_score.py`, `tools.py`, `README.md` |
| 2026-04-26 | 1.6.3 | Plan de trabajo para Pipeline Health Score replanteado con modelo basado en DORA 2023, Google SRE, Microsoft DevOps Maturity y Accelerate. 5 dimensiones: Recency(20), Reliability(25), Usage(20), Freshness(15), TechDebt(20) | `docs/Plan_Trabajo_Pipeline_Health.md`, `README.md` |
| 2026-04-10 | 1.6.2 | Paso 3 optimizado: busca candidatos por nombre primero, descarga solo detalles de candidatos (vs 500 CDs completos). Usa `vsrm.dev.azure.com` para Release APIs | `azdo_pr_pipeline_analyzer.py`, `README.md` |
| 2026-04-10 | 1.3.1 | Launcher: herramienta 1b `azdo_pr_pipeline_analyzer.py` añadida al menú con prompts interactivos | `tools.py`, `README.md` |
| 2026-04-10 | 1.6.1 | Fix Release APIs: usa `vsrm.dev.azure.com` en lugar de `dev.azure.com`. Default threads=20 | `azdo_pr_pipeline_analyzer.py` |
| 2026-04-10 | 1.6.0 | Nueva herramienta 1b: `azdo_pr_pipeline_analyzer.py` — Análisis PRs multi-rama + CD + releases con reporte de tiempos | `azdo_pr_pipeline_analyzer.py` (nuevo), `README.md` |
| 2026-03-26 | 1.4.0 | `make_dist.ps1` publica releases en GitHub via API (ZIP como asset) | `make_dist.ps1` |
| 2026-03-25 | 1.3.1 | Script PowerShell `make_dist.ps1` para generar ZIP distribuible | `make_dist.ps1` (nuevo en raiz) |
| 2026-03-31 | 1.3.0 | Scanners 7-8: Refactor con argumentos CLI y soporte config.json | `azdo_scan_pipeline_logs.py`, `azdo_scan_repos_vulnerabilities.py`, `tools.py`, `README.md` |
| 2026-03-25 | 1.3.0 | Nueva herramienta 5: `azdo_release_deep_dive.py` — deep-dive por `--release-id` | `azdo_release_deep_dive.py` (nuevo), `tools.py` |
| 2026-03-25 | 1.3.0 | Columna `Def ID` añadida a tabla Rich y salida texto de CD Health | `azdo_release_cd_health.py` |
| 2026-03-31 | 1.2.0 | Scanners 7-8: Barras de progreso con rich (spinner + progress bar) | `azdo_scan_pipeline_logs.py`, `azdo_scan_repos_vulnerabilities.py` |
| 2026-03-31 | 1.2.0 | Herramientas 7-8: Scanners de seguridad para logs y dependencias vulnerables | `azdo_scan_pipeline_logs.py`, `azdo_scan_repos_vulnerabilities.py`, `tools.py`, `README.md` |
| 2026-03-25 | 1.2.0 | `--repo` / `-r` añadido como alias de `--filter` en tools 3 y 4 | `azdo_release_cd_health.py`, `azdo_pipeline_drift.py` |
| 2026-03-25 | 1.2.0 | Corrección `--filter` → `--repo` en TOOLS dict de launcher; handler `--release-id` | `tools.py` |
| 2026-03-26 | 1.1.0 | Nueva herramienta 6: `azdo_task_validator.py` — Validación DevSecOps de releases | `azdo_task_validator.py` (nuevo), `tools.py`, `README.md` |
| 2026-04-13 | 1.2.1 | Wildcard en `--branch`: soporta `release/*`, `release/v*` etc. Descarga PRs sin filtro de branch y filtra localmente con `fnmatch` | `azdo_pr_master_checker.py`, `README.md` |
| 2026-04-13 | 1.2.0-fix | Skip None cd_detail en artifact source matching (fix AttributeError) | `azdo_pr_master_checker.py`, `azdo_pr_pipeline_analyzer.py` |
| 2026-04-10 | 1.2.0 | CD fetching optimizado: candidatos por nombre primero, descarga solo candidatos, artifact source matching, threads=20, paginación release defs | `azdo_pr_master_checker.py`, `README.md` |
| 2026-03-25 | 1.1.0 | Refactor PR fetch: endpoint cross-project bulk (1 llamada vs N repos) | `azdo_pr_master_checker.py` |
| 2026-03-25 | 1.1.0 | Pre-fetch paralelo de CD details; `DEFAULT_THREADS` aumentado a 16 | `azdo_pr_master_checker.py` |
| 2026-03-25 | 1.0.1 | Default PR status cambiado de `all` a `active` | `azdo_pr_master_checker.py`, `config.json.template`, `tools.py` |
| 2026-03-25 | 1.0.1 | API version corregida a `7.1` para repos/políticas (fix HTTP 400) | `azdo_pr_master_checker.py`, `azdo_branch_policy_checker.py` |
