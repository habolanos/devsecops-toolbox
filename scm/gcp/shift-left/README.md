# Shift-Left Multi-Env Dashboard (opción 26)

Dashboard consolidado **DEV / QA / STAGING** por sistema (WMS, OMS, CSC, TMS)
con observabilidad Shift-Left: severidad por pod, eventos de Kubernetes,
errores de Cloud Logging, eficiencia CPU/memoria vs requests y catálogo de
controles de observabilidad con recomendaciones accionables.

Port a Python del proyecto `multi_observability_dashboard_shift_left`
(bash + jq): **la especificación del reporte se mantiene intacta**.

## Uso

```bash
# Desde el launcher GCP (opción 26): el launcher muestra los equipos
# disponibles (mismo prompt que la opción 1) y pasa --project/--multi-project
python ../tools.py

# Interactivo standalone: listado de equipos desde config.json; el
# sistema se deriva del equipo elegido (sin menú de sistema previo)
python gcp_shift_left_dashboard.py

# Explícito
python gcp_shift_left_dashboard.py --system WMS \
  --projects "cpl-cs-wms-dev-30112023,cpl-cs-wms-qa-30112023,cpl-cs-wms-stag-09042025"
```

## Argumentos

| Flag | Descripción |
|------|-------------|
| `--system` | Sistema: `WMS`, `OMS`, `CSC`, `TMS` o alias de equipo (`cs-wms`); si se omite se deriva del equipo seleccionado |
| `--project` | Proyecto único (el launcher lo pasa para selección individual; autocompleta el resto del equipo desde `config.json`) |
| `--multi-project` | IDs separados por coma (prompt genérico del launcher, igual que la opción 1) |
| `--projects` | IDs separados por coma; se mapean por token de ambiente (`dev`/`qa`/`stag`) o posición |
| `--project-dev` / `--project-qa` / `--project-stag` | Proyectos explícitos por ambiente |
| `--namespace` | Namespace K8s (default según sistema: wms/oms/csc/tms) |
| `--hours` | Ventana de errores de Cloud Logging (default: 6) |
| `--log-limit` | Máximo de entradas de error (default: 100) |
| `--cluster-<env>` / `--location-<env>` | Cluster/ubicación por ambiente (o vars `<SIS>_<ENV>_CLUSTER`/`_LOCATION`) |
| `--output-dir` | Directorio base de salida (default: `outcome/`) |
| `--config` | Ruta alternativa a `scm/config.json` |

## Resolución de proyectos y sistema (estilo opción 1)

1. `--project-<env>` explícitos.
2. `--projects` / `--multi-project` / `--project` (lo que pasa el launcher
   tras su prompt "Equipos disponibles:" — idéntico al de la opción 1).
3. **Autocompletado por equipo**: con un solo proyecto se rellenan los
   ambientes faltantes desde su equipo en `scm/config.json`.
4. **Interactivo** (sin args): listado plano `EQUIPO: proj1, proj2, ...`
   desde `scm/config.json` — se acepta un alias (`WMS`, `CSC`, `cs-wms`),
   `manual` para capturar IDs por ambiente, o IDs separados por coma.
   El equipo de `--system` queda preseleccionado (Enter lo usa).
5. No interactivo: resolución silenciosa por equipo de `--system`;
   error si algún ambiente queda sin proyecto.

El **sistema** se deriva del equipo elegido (`cs-wms` → `WMS`, `oms` → `OMS`);
`--system` o `SYSTEM` lo sobreescriben. Si no puede derivarse y hay TTY,
aparece el menú de sistemas como último recurso. Si la selección mezcla
equipos distintos se emite una advertencia (el dashboard es por sistema).

## Salida

Cada ejecución crea `outcome/shift_left_<sistema>_<UTC ts>/` con:

- `dashboard_<sistema>.html` — dashboard consolidado (misma spec del original).
- `data/<env>_{pods,deployments,events,nodes,errors}.json` + `<env>_top.txt`.
- `projects/<env>_<proyecto>/` — copias por ambiente + `resumen.txt`.
- `LEEME.txt` — índice del reporte.

## Recolección

Por ambiente: `kubectl get pods|deployments|events|nodes -o json`,
`kubectl top pods --containers` (si hay Metrics Server) y
`gcloud logging read 'resource.type="k8s_container" ... severity>=ERROR'`.
Las credenciales usan **kubeconfig aislado por proyecto+cluster**
(`gke_kube_env` / `ensure_gke_cluster_credentials` de `scm/utils.py`), sin
pisar el contexto local.

## Requisitos

- `gcloud` y `kubectl` en PATH, sesión GCP activa.
- Solo stdlib de Python (sin pip deps).
- Permisos de lectura sobre proyectos, clústeres y logs.

## Relación con la opción 1

La opción 1 (`monitoring/gcp_monitor.py`) puede activar el mismo
enriquecimiento con `--shift-left [--shift-left-hours N] [--namespace X]`
(tablas de salud por cluster, pods críticos y señales en el plan de trabajo).
Además, el dashboard HTML de la opción 1 incluye la pestaña **🧪 Shift-Left**
que embebe este reporte completo (`build_html`) en un `<iframe srcdoc>`
usando `data.<proyecto>.shift_left` del JSON exportado.
El catálogo `observability_catalog.json` de este folder es la fuente única
compartida por ambas herramientas.

## 📜 Historial de Cambios

| Fecha | Versión | Descripción |
|-------|---------|-------------|
| 2026-12-04 | 1.0.1 | Builder: `makeChart` usa `Object.keys(D)` (antes `['dev','qa','stag']` hardcodeado → las gráficas rompían con claves de ambiente arbitrarias, p.ej. las del embed de la opción 1) y `filterPods` filtra con `dataset.env.includes(filter)` (soporta etiquetas `equipo-env` además de `dev`/`qa`/`stag`). Sin cambios en la spec del reporte standalone |
| 2026-12-03 | 1.0.2 | Selección de proyectos **idéntica a la opción 1**: el launcher registra `--project`/`--multi-project` y muestra `Equipos disponibles:` antes de ejecutar; el listado interactivo pasa a formato plano `EQUIPO: p1, p2, ...`; el **sistema se deriva del equipo** elegido (el menú de sistemas solo queda como último recurso); autocompletado de ambientes faltantes desde el equipo del proyecto recibido; advertencia si se mezclan equipos |
| 2026-12-03 | 1.0.1 | Selección de proyectos **matricial** estilo opción 1 (matriz equipo × ambiente desde `config.json`, alias/`manual`/IDs) y fix del menú de sistema: acepta nombre o alias además del número 1-4 (antes `WMS` escrito en el prompt lanzaba "sistema inválido") |
| 2026-12-03 | 1.0.0 | Versión inicial — port de `observability.sh` + `build_dashboard.py` a Python puro, integrada al launcher como opción 26 |
