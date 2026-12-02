# 📊 Análisis de Límites de Recursos Kubernetes

Sistema automatizado para analizar y recomendar límites de CPU y memoria en clústeres GKE basado en métricas históricas de **90 días**.

---

## 📋 Componentes

### 1. **config.env** - Configuración
Define los clústeres GKE a analizar.

```bash
CLUSTERS=(
  "gke_cpl-cs-wms-qa-30112023_us-central1_gke-cs-wms-qa-01"
  "gke_cpl-cs-wms-qa-30112023_us-central1_gke-cs-wms-qa-02"
)
```

**Formato:** `gke_<PROJECT_ID>_<REGION>_<CLUSTER_NAME>`

### 2. **deployments_info.sh** - Orquestador
Script principal que:
- Itera sobre cada clúster
- Obtiene credenciales
- Cambia contexto kubectl
- Ejecuta análisis Python
- Registra logs detallados

### 3. **history_limits_v3.py** - Motor de Análisis
Analiza métricas Kubernetes para:
- **CPU:** promedio, min, max, p95, p99
- **Memoria:** total, evictable, non-evictable
- **Recomendaciones:** basadas en percentiles + margen de seguridad

---

## 🚀 Instalación de Dependencias

### Python
```bash
pip install pandas google-cloud-monitoring kubernetes openpyxl
```

### CLI Tools
```bash
# gcloud (si no está instalado)
curl https://sdk.cloud.google.com | bash

# kubectl
gcloud components install kubectl

# kubectx (recomendado)
git clone https://github.com/ahmetb/kubectx /opt/kubectx
sudo ln -s /opt/kubectx/kubectx /usr/local/bin/kubectx
```

---

## 🎯 Uso

### Ejecución Completa
```bash
# Desde el launcher: Terminal → opción 7 (no requiere cd).
# El launcher pregunta proyecto(s) GCP — igual que la opción 1 de GCP:
#   - IDs separados por comas: cpl-cs-wms-qa-30112023,cpl-oms-qa-08062023
#   - Equipo: CSC, WMS, OMS, CMANAGER  ·  Ambiente: dev, qa, stg, prod
#   - ALL: todos los proyectos de scm/config.json
#   - Vacío: todos los clústeres configurados en config.env (sin filtrar)
bash ~/repos-publics/devsecops-toolbox/scm/terminal/check_cluster_memory_cpu_limits/deployments_info.sh
```

### Selección de clústeres por proyecto
El script recibe proyectos como args posicionales (o env `GCP_PROJECTS`,
csv) y resuelve los clústeres así:

1. **Proyecto con entradas en `config.env`** → usa esos clústeres
   (permite acotar a clústeres específicos).
2. **Proyecto sin entradas en `config.env`** → descubre todos sus
   clústeres con `gcloud container clusters list --project <id>`.
3. Sin filtro → procesa todo `config.env` (comportamiento original).
4. Si ningún proyecto aporta clústeres → aborta con `exit 1`.

```bash
# Directo, equivalente al prompt del launcher:
bash deployments_info.sh cpl-cs-wms-qa-30112023 cpl-oms-qa-08062023
GCP_PROJECTS="cpl-cs-wms-qa-30112023" bash deployments_info.sh
```

### Ver Logs en Tiempo Real
```bash
tail -f scm/outcome/check_cluster_memory_cpu_limits/limits_analysis.log
```

### Ejecución Manual por Clúster
```bash
# 1. Obtener credenciales
gcloud container clusters get-credentials gke-cs-wms-qa-01 \
  --zone us-central1 \
  --project cpl-cs-wms-qa-30112023

# 2. Cambiar contexto
kubectx gke_cpl-cs-wms-qa-30112023_us-central1_gke-cs-wms-qa-01

# 3. Ejecutar análisis
python3 history_limits_v3.py cpl-cs-wms-qa-30112023 gke-cs-wms-qa-01
```

### Análisis Personalizado
```bash
# Analizar últimos 30 días (en lugar de 90)
python3 history_limits_v3.py cpl-cs-wms-qa-30112023 gke-cs-wms-qa-01 30
```

---

## 📊 Salida

Todas las salidas caen en `<outcome>/check_cluster_memory_cpu_limits/`
(`DEVSECOPS_OUTPUT_DIR` → `global.output_dir` → `scm/outcome` por defecto).

### Archivo Excel
```
scm/outcome/check_cluster_memory_cpu_limits/reporte_recursos_gke-cs-wms-qa-01.xlsx
```

### Columnas Incluidas

#### Identificación
- `namespace` - Namespace del contenedor
- `deployment` - Nombre del Deployment
- `container` - Nombre del contenedor
- `request_cpu`, `limit_cpu` - Valores actuales de CPU
- `request_mem`, `limit_mem` - Valores actuales de memoria
- `hpa_min`, `hpa_max`, `hpa_target_cpu` - Configuración HPA

#### Métricas Actuales (90 días)
- `cpu_avg_m` - CPU promedio (millicores)
- `cpu_min_m` - CPU mínimo
- `cpu_max_m` - CPU máximo
- `cpu_p95_m` - Percentil 95
- `cpu_p99_m` - Percentil 99
- `mem_avg_Mi` - Memoria promedio (MiB)
- `mem_min_Mi` - Memoria mínima
- `mem_max_Mi` - Memoria máxima
- `mem_p95_Mi` - Percentil 95
- `mem_p99_Mi` - Percentil 99
- `mem_non_evict_avg_Mi` - Memoria no evictable
- `mem_evict_avg_Mi` - Memoria evictable

#### Recomendaciones
- `cpu_request_sugerido_m` - CPU request recomendado
- `cpu_limit_sugerido_m` - CPU limit recomendado
- `mem_request_sugerido_Mi` - Memoria request recomendada
- `mem_limit_sugerido_Mi` - Memoria limit recomendada

---

## 📈 Algoritmo de Recomendaciones

### CPU Request
```
sugerido = max(promedio × 1.2, p95) redondeado a 10m
```

### CPU Limit
```
sugerido = p99 × 1.5 redondeado a 10m
```

### Memoria Request
```
sugerido = max(promedio × 1.2, p95) redondeado a 50Mi
```

### Memoria Limit
```
sugerido = p99 × 1.4 redondeado a 50Mi
```

---

## ⏱️ Tiempo Estimado

| Métrica | Tiempo |
|---------|--------|
| Por clúster | 3-5 minutos |
| 3 clústeres | 9-15 minutos |
| Timeout máximo | 60 minutos |

---

## 🔧 Configuración Ajustable

En `history_limits_v3.py` (líneas 14-21):

```python
DIAS_A_ANALIZAR = 90      # Período de análisis
MAX_TRABAJADORES = 10     # Paralelismo de consultas
CPU_STEP = 10             # Redondeo de CPU (millicores)
MEM_STEP = 50             # Redondeo de memoria (MiB)
```

En `deployments_info.sh` (línea 66):

```bash
timeout 48000 python3 ...  # Timeout en segundos (48000 = 13.3 horas)
```

---

## 🔍 Troubleshooting

### Error: "No cluster named..."
**Causa:** Comas en el array CLUSTERS en config.env
**Solución:** Remover comas finales

```bash
# ❌ Incorrecto
CLUSTERS=(
  "gke_..._01",
  "gke_..._02",
)

# ✅ Correcto
CLUSTERS=(
  "gke_..._01"
  "gke_..._02"
)
```

### Error: "failed to switch context"
**Causa:** Contexto kubectl no existe
**Solución:** Ejecutar `gcloud container clusters get-credentials` primero

### Script se cuelga
**Causa:** Consulta lenta de métricas o timeout insuficiente
**Solución:** Aumentar timeout en deployments_info.sh (línea 66)

```bash
timeout 48000 python3 ...  # Aumentar este valor
```

### No se encuentran contenedores
**Causa:** Clúster sin Deployments
**Solución:** Verificar que el clúster tiene aplicaciones desplegadas

```bash
kubectl get deployments --all-namespaces
```

---

## 📝 Logs

### Archivo de Log
```
scm/outcome/check_cluster_memory_cpu_limits/limits_analysis.log
```

Contiene:
- Cada paso del proceso
- Errores y advertencias
- Timestamps
- Detalles de ejecución

---

## 📊 Ejemplo de Salida

```
[INFO] [1/1] Procesando: gke_cpl-cs-wms-qa-30112023_us-central1_gke-cs-wms-qa-01
[INFO]   Proyecto: cpl-cs-wms-qa-30112023
[INFO]   Región: us-central1
[INFO]   Clúster: gke-cs-wms-qa-01
[INFO]   Obteniendo credenciales...
[INFO]   Cambiando contexto kubectl...
[INFO]   Iniciando análisis de límites (esto puede tomar 3-5 minutos)...
[PASO 1/5] Configurando Kubernetes...
[PASO 2/5] Obteniendo HPAs...
  → 5 HPAs encontrados
[PASO 3/5] Obteniendo contenedores...
  → 23 contenedores encontrados
[PASO 4/5] Analizando métricas (23 contenedores)...
[23/23] ██████████████████████████████ 100.0% | ETA: 0m 00s | namespace/deployment/container
✅ Completado en 4m 32s
[PASO 5/5] Generando reporte Excel...
✅ Reporte generado: reporte_recursos_gke-cs-wms-qa-01.xlsx
[INFO] ✅ Análisis completado para gke-cs-wms-qa-01
[INFO] ✅ Procesamiento completado. Ver limits_analysis.log para detalles.
```

---

## 🎯 Próximos Pasos

1. **Revisar reporte Excel** - Analizar recomendaciones
2. **Aplicar cambios** - Actualizar requests/limits en Deployments
3. **Monitorear** - Verificar impacto en performance
4. **Iterar** - Ejecutar análisis periódicamente (mensual)

---

**Versión:** 1.1  
**Última actualización:** 1 de Diciembre de 2026

## 📜 Historial

| Fecha | Versión | Descripción |
|-------|---------|-------------|
| 2026-12-01 | 1.1 | Selección de proyecto(s) GCP: el launcher (opción 7) pide proyecto(s) como la opción 1 de GCP (equipo/ambiente/ALL desde `config.json`); el script filtra `CLUSTERS` por `PROJECT_ID` y descubre con `gcloud container clusters list` los proyectos sin entradas. Args posicionales o `GCP_PROJECTS`. |
| 2026-12-01 | 1.0.1 | Fix rutas relativas: `config.env`/`history_limits_v3.py` se resuelven desde `SCRIPT_DIR` (`BASH_SOURCE`); salidas a `scm/outcome/check_cluster_memory_cpu_limits/`. |
| 2026-07-22 | 1.0 | Versión inicial. |
