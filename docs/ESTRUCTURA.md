# 📚 Estructura de Documentación - DevSecOps Toolbox

**Fecha:** 20 de Diciembre de 2026  
**Versión:** 1.2.0  
**Estado:** ✅ ACTUALIZADO — refleja la estructura real del directorio

---

## 📂 Estructura de Carpetas

```
docs/
├── README.md                          (Índice principal - NO MOVER)
├── ESTRUCTURA.md                      (Este archivo)
├── ANALISIS_PENDIENTES_IMPLEMENTACION.md
├── RESUMEN_EJECUTIVO_PENDIENTES.md
├── AWS_TOOLS_API_DOCUMENTATION.md
│
├── planning/                          (Planes de Trabajo) — 2 docs
│   ├── Plan_Trabajo_Pipeline_Health.md
│   └── Plan_Trabajo_Prod_Deploy.md
│
├── analysis/                          (Análisis y Reportes) — 2 docs
│   ├── ANALISIS_REPORTE_SERVICE_ACCOUNTS_MULTI_PROYECTO.md
│   └── VALIDACION_SYSTEM_OPTIONS.md
│
├── checking_nota/                     (Release Profile Check — opciones 56/57) — 5 docs
│   ├── README.md
│   ├── 01_ANALISIS.md
│   ├── 02_DISENO.md
│   ├── 03_GENERADOR_PERFILES.md
│   ├── 04_PLAN_IMPLEMENTACION.md
│   └── profile_api_template.yaml
│
├── permision_azdo/                    (Permisos Azure DevOps) — 4 docs
│
├── dashboard_project/                 (Proyecto Dashboard) — 24 docs
│   ├── README.md
│   ├── INICIO_AQUI.md
│   ├── 00_REQUERIMIENTOS_FINALES.md … 05_TOOL30_VALIDACION_UMBRALES.md
│   └── DASHBOARD_*.md (múltiples)
│
├── refactor_arquitectura/             (Refactorización de Arquitectura) — 41 docs
│   ├── README.md
│   ├── GUIA_BASE_LAUNCHER.md
│   ├── GUIA_BUSQUEDA_INTERACTIVA.md
│   ├── RESUMEN_ARQUITECTURA_UNIFICADA.md
│   └── ... (fases, fixes, guías)
│
└── features/                          (Carpetas por feature)
    ├── feat_repo_maker/               (Repo Creator Pro — pendiente) — 6 docs
    ├── feat_monitoreo_pubsub/         (Pub/Sub Monitor) — 7 docs
    ├── feat_patterns_apps/            (Patrones de apps) — 6 docs
    ├── feat_diagnostic_release/       (Release Diagnostic — opción 50) — 4 docs
    ├── feature_cloudrun/              (Cloud Run) — 4 docs
    ├── feature_loadbalancer/          (Load Balancer) — 15 docs
    ├── feature_deployments_off/       (Deployments Off) — 4 docs
    ├── feature_gcp_log_eventos_servicio/ (Event Tracker GCP) — 7 docs
    ├── feature_health_probe_masive/   (Health Probe Masivo) — 6 docs
    ├── feature_kpi_indicator/         (KPI Indicator) — 4 docs
    ├── feature_actualizacion_pipeline_cd_with_template/ — 13 docs
    └── rearchitect_like_k9s/          (Re-arquitectura estilo K9s) — 5 docs
```

---

## 📖 Descripción de Carpetas

### 📋 `planning/`
Planes de trabajo y roadmaps para diferentes iniciativas.

### 📊 `analysis/`
Análisis, reportes y validaciones puntuales.

### ✅ `checking_nota/`
Diseño e implementación de las opciones 56 (Release Profile Generator) y 57
(Release Profile Check) de AZDO, más `profile_api_template.yaml` de referencia.

### 🔐 `permision_azdo/`
Análisis y diseño del auditor de permisos Azure DevOps (opción 49).

### 📊 `dashboard_project/`
Documentación completa del proyecto Dashboard (consolidador + generador HTML
en `scm/dashboard/`).

### 🔨 `refactor_arquitectura/`
Documentación del proyecto de refactorización de arquitectura (base_launcher,
búsqueda interactiva, estandarización JSON/ExportManager).

### 🚀 `features/`
Una carpeta por feature: análisis, diseño, plan e implementación. Varios ya están
implementados (Cloud Run, Pub/Sub, Diagnostic Release, Health Probe, Deployments
Off); `feat_repo_maker` sigue documentado pero pendiente.

---

## 🎯 Cómo Navegar

### Por Proyecto
1. **Dashboard** → `dashboard_project/`
2. **Release Profile Check (56/57)** → `checking_nota/`
3. **Permisos AZDO (49)** → `permision_azdo/`
4. **Refactorización** → `refactor_arquitectura/`
5. **Features individuales** → `features/<feature>/`

### Por Tipo de Documento
1. **Planes** → `planning/`
2. **Análisis** → `analysis/` y `features/<f>/ANALISIS_*.md`
3. **Implementación** → `features/<f>/IMPLEMENTACION_*.md`

---

## 📊 Estadísticas

| Carpeta | Archivos .md | Descripción |
|---------|--------------|-------------|
| planning | 2 | Planes de trabajo |
| analysis | 2 | Análisis y reportes |
| checking_nota | 5 | Release Profile Check/Generator |
| permision_azdo | 4 | Permisos AZDO |
| dashboard_project | 24 | Proyecto Dashboard |
| refactor_arquitectura | 41 | Refactorización |
| features/ (12 carpetas) | 81 | Features por iniciativa |
| raíz de docs/ | 5 | Índices y resúmenes |
| **Total** | **164** | Documentos en `docs/` |

---

## 🔄 Mantenimiento

### Agregar Nuevo Documento
1. Determinar carpeta temática (o crear `features/<nuevo>/`)
2. Crear en carpeta correspondiente
3. Actualizar este archivo si es necesario

### Mover Documento
1. Usar `git mv` para mantener historial
2. Actualizar referencias en otros documentos
3. Actualizar este archivo

### Eliminar Documento
1. Usar `git rm` para mantener historial
2. Actualizar referencias
3. Actualizar este archivo

---

## 📝 Notas Importantes

- ✅ `README.md` permanece en la raíz de `docs/` (NO MOVER)
- ✅ Cada carpeta temática puede tener su propio `README.md`
- ✅ Usar `git mv` para mover archivos y mantener historial
