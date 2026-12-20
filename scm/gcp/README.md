# Google Cloud Platform Tools

[![Toolbox Version](../../README.version.md)](../../README.version.md)

Este directorio contiene herramientas y scripts para interactuar con Google Cloud Platform (GCP) y automatizar tareas comunes de operaciones en la nube.

## 📋 Contenido

| Directorio/Archivo | Descripción |
|--------------------|-------------|
| **[artifact-registry/](artifact-registry/README.md)** | Extractor de imágenes Docker de Artifact Registry con filtrado y exportación a Excel |
| **[cloud-sql/](cloud-sql/README.md)** | Herramientas para Cloud SQL: verificación de conectividad y monitoreo de disco |
| **[monitoring/](monitoring/README.md)** | Monitoreo de recursos GCP/GKE y generación de reportes de deployments |
| **[notification/](notification/README.md)** | Scripts de notificaciones y alertas vía webhooks de Google Chat |
| **[rolesypermisos/](rolesypermisos/README.md)** | Reportes detallados de roles y permisos IAM en proyectos GCP |
| **[vpc-networks/](vpc-networks/README.md)** | Visualización de VPC Networks: subnets, IPs, CIDR, firewall y rutas |
| **[gateway-services/](gateway-services/README.md)** | Monitoreo de Gateways, Routes, Services y Policies en GKE |
| **[load-balancer/](load-balancer/README.md)** | Análisis de Load Balancers, Backend Services, Health Checks y SSL |
| **[service-account/](service-account/README.md)** | Lista y analiza Service Accounts, keys y roles IAM |
| **[connectivity/](connectivity/README.md)** | Validación de conectividad Pod GKE → Cloud SQL |
| **[cluster-gke/](cluster-gke/README.md)** | Monitoreo de clusters GKE con métricas de recursos |
| **[certificate-manager/](certificate-manager/README.md)** | Monitoreo de certificados en Certificate Manager |
| **[secrets-configmaps/](secrets-configmaps/README.md)** | Análisis de Secrets y ConfigMaps en GKE |
| **[reports-viewer/](reports-viewer/README.md)** | Visualizador de reportes JSON con gráficos HTML interactivos |
| **[cloud-run/](cloud-run/README.md)** | Checker de Cloud Run: services, revisions, jobs, IAM y networking |
| **[cloud-armor/](cloud-armor/README.md)** | Auditoría de Security Policies (WAF/DDoS), cobertura de backends y gaps de seguridad |
| **[inventory/](inventory/README.md)** | Inventario consolidado de recursos GCP (GKE, Cloud SQL, Cloud Run, Pub/Sub) con Excel y gráficos radar |
| **[tools.py](tools.py)** | Lanzador unificado de herramientas GCP con menú interactivo |

## 🚀 GCP Tools Launcher

El archivo `tools.py` proporciona una interfaz de menú interactivo para ejecutar las herramientas desde un solo lugar:

```bash
python tools.py
```

### Herramientas disponibles en el launcher

| Opción | Grupo | Herramienta | Descripción |
|--------|-------|-------------|-------------|
| 1 | Monitoreo | Monitoreo de Recursos GCP | Monitorea CPU, memoria, SQL, etc. |
| 2 | Monitoreo | Reporte de Despliegues GKE | Genera reporte detallado de deployments en GKE |
| 3 | IAM & Security | Reporte de Roles y Permisos IAM | Genera reporte de roles y permisos IAM del proyecto |
| 4 | IAM & Security | Service Account Checker | Lista y analiza Service Accounts, keys y roles IAM |
| 5 | IAM & Security | Certificate Manager Checker | Monitorea certificados SSL/TLS en Certificate Manager |
| 6 | Security | Cloud Armor Checker | Audita Security Policies (WAF/DDoS), cobertura de backends |
| 7 | Database | Cloud SQL Disk Monitor | Monitorea uso de disco en instancias Cloud SQL |
| 8 | Database | Cloud SQL Database Checker | Lista bases de datos por instancia de Cloud SQL |
| 9 | Database | Cloud SQL Comparator | Compara instancias Cloud SQL entre dos proyectos GCP |
| 10 | Networking | VPC Networks Checker | Visualiza VPC, subnets, IPs, CIDR, firewall y rutas |
| 11 | Networking | Gateway Services Checker | Monitorea Gateways, Routes, Services y Policies en GKE |
| 12 | Networking | Load Balancer Checker | Analiza Load Balancers, Backend Services, Health Checks y SSL |
| 13 | Networking | IP Addresses Checker | Analiza capacidad de red de clusters GKE (IPs de pods y servicios) |
| 14 | Kubernetes | GKE Cluster Checker | Monitorea clusters GKE, versiones, nodos y pods |
| 15 | Kubernetes | Secrets & ConfigMaps Checker | Valida referencias de Secrets y ConfigMaps en GKE |
| 16 | Kubernetes | Pod Connectivity Checker | Valida conectividad Pod → Cloud SQL (TCP + infraestructura GCP: IAM, VPC, FW, WI). Exporta JSON/CSV (`-o`) |
| 17 | Kubernetes | Deploy Dependency Checker | Analiza ConfigMaps de un deployment y valida conexiones a BD (TCP + `--db-probe` nivel 2) |
| 18 | Kubernetes | Cloud Run Checker | Analiza servicios Cloud Run, revisiones, Jobs, IAM y networking |
| 19 | Kubernetes | **Deployment Validator** | **Valida ConfigMaps, Secrets y conectividad de un Deployment (TCP + `--db-probe` nivel 2, `--validate`)** |
| 20 | Artifacts | Artifact Registry Tag Filter | Filtra y exporta imágenes de Artifact Registry a Excel |
| 21 | Reports | Visualizar Reportes JSON | Genera dashboard HTML con gráficos desde reportes JSON |
| 22 | Inventory | Inventario GKE + Cloud SQL | Genera inventario consolidado de recursos GCP (CSV + Excel con gráficos radar) |
| 24 | Monitoreo | GKE Node Resources Monitor | CPU/memoria por nodo en clusters GKE (reporte HTML) |
| 25 | Monitoreo | GKE Pod Resources Monitor | CPU/memoria por pod en clusters GKE con selección interactiva |
| 26 | Monitoreo | Shift-Left Multi-Env Dashboard | Dashboard consolidado DEV/QA/STG por sistema (pods, eventos, errores Cloud Logging, eficiencia vs requests, catálogo de observabilidad) |
| 28 | Cloud Run | Cloud Run Health Analyzer | Análisis profundo de salud y rendimiento de servicios Cloud Run |
| 29 | Cloud Run | Cloud Run Security Auditor | Auditoría completa de seguridad en Cloud Run |
| 30 | Cloud Run | Cloud Run Cost Analyzer | Análisis de costos y optimización de recursos |
| 31 | Cloud Run | Cloud Run Deployment Validator | Validación de configuración pre-deploy |
| 32 | Cloud Run | Cloud Run Traffic Analyzer | Análisis de tráfico y distribución entre servicios |
| 33 | Cloud Run | Cloud Run Dependency Mapper | Mapeo de dependencias y conectividad |
| 34 | Cloud Run | Cloud Run Executive Dashboard | Dashboard ejecutivo consolidado de Cloud Run |
| 35 | Cloud Run | Cloud Run VPC IP Diagnostic | Diagnóstico de saturación de IPs en VPC Connectors y rangos CIDR por ambiente |
| 36 | Consolidation | Cloud Functions Analyzer | Análisis profundo de Cloud Functions (seguridad, costos, triggers, performance) |
| 37 | Consolidation | Infrastructure Consolidator | Consolida Load Balancers, Cloud Run y Cloud Functions con relaciones |
| 38 | Consolidation | Unified Infrastructure Dashboard | Dashboard ejecutivo unificado con alertas y recomendaciones |
| 40 | IAM & Security | Service Accounts Multi-Project Reporter | Reporte de service accounts multi-proyecto: roles, permisos, temporalidad |
| 41 | Monitoreo | Event Tracker - Rastreo de Eventos | Rastreo de eventos e interrupciones en Cloud Run y Kubernetes (Cloud Logging) |
| 42 | Kubernetes | Deployments Off Analyzer | Deployments no running en GKE con diagnóstico de causa raíz |
| 43 | Monitoreo | Pub/Sub Monitor Multi-Proyecto | Monitoreo Pub/Sub multi-proyecto con alertas preventivas (25+ reglas) |
| A | Sistema | Ejecutar Todos (Checkers) | Corre automáticamente los checkers soportados |
| Q | Sistema | Salir | Cierra el menú (atajo Q/q) |

### Características del launcher

- **UI moderna con Rich**: Paneles, tablas con colores, semáforos y emojis
- **Grupos de herramientas**: Organización por categorías (Monitoreo, IAM, Database, Network, etc.) con orden consistente del menú
- **Indicadores de estado**: Semáforos visuales (🟢 Listo, 🟡 Advertencia, 🔴 Error)
- Crea automáticamente un entorno virtual en `.venv/`
- Instala dependencias de cada herramienta automáticamente
- Caché de dependencias instaladas para ejecución más rápida

### Instalación de dependencias del launcher

Para habilitar la interfaz moderna con Rich (opcional pero recomendado):

```bash
pip install -r requirements.txt
```

> **Nota**: Si Rich no está instalado, el launcher funcionará con una interfaz básica de texto.

## 🔧 Requisitos

- Cuenta de Google Cloud Platform
- Google Cloud SDK instalado y configurado (`gcloud`)
- Python 3.8 o superior
- `kubectl` (para herramientas de GKE)
- Permisos de lectura en los proyectos de GCP a monitorear

## 📦 Estructura de Directorios

```
gcp/
├── .venv/                    # Entorno virtual (creado automáticamente)
├── artifact-registry/        # Extractor de imágenes de Artifact Registry
├── cloud-sql/                # Herramientas de Cloud SQL
├── monitoring/               # Monitoreo y reportes GKE
├── notification/             # Webhooks y notificaciones
├── outcome/                  # Directorio de salida de reportes
├── rolesypermisos/           # Reportes IAM
├── service-account/          # Service accounts (templates)
├── vpc-networks/             # Checker de VPC Networks, subnets, IPs, CIDR
├── gateway-services/         # Checker de Gateway API (Gateways, Routes, Services, Policies)
├── cloud-armor/              # Checker de Cloud Armor
├── inventory/                # Inventario consolidado GKE + Cloud SQL (CSV + Excel)
├── shift-left/               # Dashboard multi-ambiente Shift-Left (DEV/QA/STG) + catálogo de observabilidad
├── gcp_tools_launcher.py     # Launcher principal
└── README.md                 # Este archivo
```

## 📄 Documentación Adicional

- [Documentación de Google Cloud](https://cloud.google.com/docs)
- [Google Cloud Python Client Libraries](https://cloud.google.com/python/docs/reference)

---

## 📜 Historial de Cambios

| Fecha | Versión | Descripción |
|-------|---------|-------------|
| 2026-12-04 | **1.9.116** | **Opción 1 (gcp): fix visual de la pestaña 🧪 Shift-Left** — etiquetas compactas `equipo-env` en vez de `proyecto · cluster` (el header del reporte embebido quedaba con texto desproporcionado); en el builder `makeChart` usa `Object.keys(D)` (gráficas rotas con claves arbitrarias) y `filterPods` con `includes()`. dashboard v1.7.72, builder v1.0.1 |
| 2026-12-03 | **1.9.115** | **Opción 1 (gcp): pestaña 🧪 Shift-Left en el dashboard HTML** — `generate_gcp_dashboard.py` añade una pestaña que embebe el reporte completo de la opción 26 dentro de `<iframe srcdoc>` (spec idéntica, reusa `shiftleft_dashboard_builder.build_html` cargado por ruta). Usa `data.<proyecto>.shift_left` del JSON exportado; sin `--shift-left` muestra aviso. dashboard v1.7.71. Tests: +4 (49 módulo shift-left) |
| 2026-12-03 | **1.9.114** | **Opción 1 (gcp): el launcher ahora ofrece el enriquecimiento Shift-Left** — `--shift-left` queda en `TOOLS["1"].args` y `tools.py` agrega el prompt `¿Incluir análisis Shift-Left? (pods, eventos K8s, errores Cloud Logging) (s/n) [n]` con sub-prompts de `--shift-left-hours` (default 6) y `--namespace` (vacío = todos). El flag ya existía en `gcp_monitor` pero el launcher nunca lo ofrecía. tools v1.8.37 |
| 2026-12-03 | **1.9.113** | **Opción 26 (gcp): selección de proyectos idéntica a la opción 1** — la opción 26 ahora registra `args: ["--project", "--multi-project"]` en `TOOLS`, así `tools.py` muestra `Proyecto(s) GCP` + `Equipos disponibles:` (mismo prompt que `gcp_monitor`) antes de ejecutar. En `gcp_shift_left_dashboard.py`: nuevos flags `--project`/`--multi-project`, listado plano `EQUIPO: p1, p2, ...`, sistema derivado del equipo elegido (menú de sistemas solo como último recurso), autocompletado de ambientes desde el equipo en `config.json` y advertencia al mezclar equipos. shift_left_dashboard v1.0.2, tools v1.8.36. Tests: +4 (45 módulo) |
| 2026-12-03 | **1.9.111** | **Opción 26 (gcp): Shift-Left Multi-Env Dashboard** — nuevo folder `shift-left/` con `gcp_shift_left_dashboard.py` (port a Python de `observability.sh`, sin bash/jq): recolecta pods/deployments/events/nodos/top/errores de Cloud Logging por ambiente DEV/QA/STG y genera el dashboard HTML consolidado con la misma especificación original (health score, severidad por pod, eficiencia vs requests, hotspots, catálogo `observability_catalog.json`). Proyectos desde `scm/config.json` (aliases de equipo) o `--projects`/`--project-<env>`; kubeconfig aislado por cluster. **Opción 1 enriquecida (opt-in)**: `--shift-left [--shift-left-hours N] [--namespace X]` agrega tabla de salud por cluster, pods críticos, señales Warning/Logging, recomendaciones del catálogo y hallazgos al Plan de Trabajo vía `monitoring/gke_shiftleft_enrichment.py` (reusa el builder por ruta). gcp_monitor v1.9.1, tools v1.8.35. Tests: +35 (`test_gcp_shift_left.py`) |
| 2026-10-12 | **1.8.77** | `monitoring/gcp_monitor.py` (opción 1): el **Plan de Trabajo** ahora también se exporta a **`outcome/gcp_work_planning_<ts>.html`** — HTML standalone (sin dependencias) con chips de conteo por severidad y tabla de hallazgos con badges coloreados y acciones sugeridas. Se lista en "📁 Reportes guardados" junto al JSON/dashboard. Tests: +2 (23/23 módulo). |
| 2026-10-09 | **1.8.76** | `monitoring/gcp_monitor.py` (opción 1): nueva tabla **"📋 Plan de Trabajo (Work Planning)"** al final de los detalles consolidados — convierte los hallazgos de todas las tablas (VMs STOPPED, SQL no-RUNNABLE, Cloud Run público, pods no-running, nodos saturados, deploys degradados, IPs agotándose, versiones OUTDATED) en acciones ordenadas por severidad (🔴>🟠>🟡>⚪) con acción sugerida por recurso. El plan también queda en el reporte TXT y en el JSON (`work_planning`). Helpers `collect_work_items`/`work_items_summary`/`create_work_planning_table`; sin llamadas API nuevas. Tests: +10 (21/21 módulo). |
| 2026-10-09 | **1.8.75** | `monitoring/gcp_monitor.py` (opción 1): tablas consolidadas renovadas — "Resumen de Recursos" y "Salud General" pasan de listado vertical a **matriz una-fila-por-proyecto** (conteos por recurso + columna ⚠ Alertas + fila TOTAL) y nueva tabla **"🩺 Salud GKE Consolidada"** por proyecto: pods run/no-run (🟡 ADVERTENCIA cuando `not_running > running`), deploys con atención, nodos con CPU/MEM altos, peor % IPs y peor salud del cluster. Sin llamadas API nuevas — reusa `all_data` + `gke_extra`. Tests: +11 en `test_gcp_monitor_consolidated.py`. |
| 2026-10-08 | **1.8.34** | `inventory/`: columnas **`CREATED`/`UPDATED`** en todos los CSVs/hojas cuyo recurso expone fechas — K8s (deployments, services, ingress, gateways, httproutes) vía `metadata.creationTimestamp` + `max(managedFields[].time)`; clusters GKE y Cloud SQL vía `createTime`/`updateTime`; Cloud Run con fallback a `conditions[].lastTransitionTime`. `services`, `ingress` y `cloudsql` migrados a JSON (antes custom-columns / CSV de gcloud). `clouddatabases` y `pubsub` sin fechas (la API no las expone → campos vacíos, sin inferencias). Helper `_obj_dates`/`_iso_short`; TIPOS del consolidador y paridad `.sh` actualizados. Tests: `TestObjDates` + headers con fechas. |
| 2026-10-07 | **1.8.33** | `inventory/`: opción 22 suma **Gateways** e **HTTPRoutes** (Gateway API, `kubectl get … -A -o json`, graceful si el cluster no tiene los CRDs → CSV solo header) y enriquece **deployments** con `READY` (`readyReplicas/replicas`) y `CONTAINERS` (`name=image`, init con prefijo `init:`) — ahora se parsea JSON en vez de custom-columns. Nuevos helpers `_kubectl_env_for_cluster`/`_kubectl_json`/`_rm_quiet` (kubeconfig aislado reutilizado por todos los pasos K8s). Consolidador: `TIPOS` += `gateways`/`httproutes` (hojas propias + entran a RESUMEN/POR ENTORNO/POR PROYECTO/RADAR), hojas de datos con estilo de encabezado (bold azul + fila congelada). Fix: stdio UTF-8 en los 3 scripts (cp1252 lanzaba `UnicodeEncodeError` y el Excel salía vacío). Paridad en `.sh`. Tests: +12 en `test_gcp_inventory.py`. |
| 2026-10-07 | **1.8.32** | `test_pubsub_monitor.py`: fix de colección en CI — `pubsub_monitor` importa `google.cloud.pubsub_v1`/`monitoring_v3`, que son deps opcionales (solo en `pubsub_monitor/requirements.txt`, no en extras `[test]`). Import ahora protegido con `find_spec` + `skipif` por clase; los tests de wiring del launcher (sin deps GCP) siempre corren. |
| 2026-10-07 | **1.8.31** | `tools.py`: `resolve_cloud_run_projects` ahora expande **tokens de ambiente** (`dev`, `qa`, `stg`/`stag`, `prod`/`prd`) — seleccionan los proyectos configurados de ese ambiente en todos los equipos (mezclables con IDs, sin duplicados). El alias de equipo gana si un equipo se llama como un ambiente. `env_key_of_project()` nuevo; `cloud_run_env_names` usa etiquetas `<equipo>-<env>` cuando la selección no es un equipo completo. |
| 2026-06-04 | **1.6.8** | `aws/tools.py` homologado visualmente con `gcp/tools.py` — estructura, colores y nombres de grupos alineados | Referencia cruzada AWS↔GCP |
| 2026-05-18 | 1.9.2 | `tools.py`: (1) Tool **16** `pod_connectivity_checker` — agrega `-o` a args (soporta exportar JSON/CSV); (2) Tool **17** `deploy_dependency_checker` — agrega `--db-probe` a args + nuevo handler interactivo en `run_tool`; (3) Tool **19** `deployment_validator` — agrega `--db-probe` a args + handler; (4) nuevo handler `--validate` en `run_tool` para elegir `all/configmaps/secrets/connectivity` (existía en args pero nunca se pasaba al script); (5) descripciones de herramientas 16/17/19 actualizadas |
| 2026-04-16 | 1.9.0 | Nueva herramienta: Inventario GKE + Cloud SQL - Genera inventario consolidado de recursos GCP (CSV + Excel con gráficos radar) |
| 2026-03-26 | 1.8.0 | Nueva herramienta: Deployment Validator - Valida ConfigMaps, Secrets y conectividad de Deployments |
| 2026-03-25 | 1.7.0 | Nueva herramienta: Cloud Run Checker para analizar servicios, revisiones, jobs, IAM y networking |
| 2026-03-09 | 1.6.1 | Menú reorganizado por grupos (Monitoreo → Sistema) y documentación actualizada (Deploy Dependency Checker) |
| 2026-02-25 | 1.6.0 | Nueva herramienta: Cloud SQL Database Checker para listar bases de datos por instancia |
| 2026-02-25 | 1.5.0 | UI modernizada con Rich: paneles, tablas con grupos, semáforos, emojis. Agregada metadata (versión, autor) |
| 2025-02-13 | 1.4.0 | Nueva herramienta: Gateway Services Checker para monitorear Gateways, Routes, Services y Policies en GKE |
| 2026-02-13 | 1.3.1 | Renombrado script gcp_vpc_checker.py a gcp_vpc_networks_checker.py |
| 2026-02-13 | 1.3.0 | Nueva herramienta: VPC Networks Checker para visualizar redes, subnets, IPs, CIDR, firewall y rutas |
| 2026-01-12 | 1.2.0 | Launcher actualizado: agregadas herramientas Cloud SQL Connectivity Checker, Cloud SQL Disk Monitor y Artifact Registry Tag Filter |
| 2026-01-12 | 1.1.0 | Actualización de documentación: tabla de contenidos, estructura de directorios, detalle del launcher |
| 2025-01-01 | 1.0.0 | Versión inicial del README |

> 📋 **Historial completo del toolbox**: ver [README.version.md](../../README.version.md)

---

## Autor

**Harold Adrian**
