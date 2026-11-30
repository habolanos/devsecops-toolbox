# 📋 Templates para Pipeline Updater

Esta carpeta contiene templates YAML de ejemplo para actualizar masivamente pipelines CD en Azure DevOps.

---

## 📁 Templates Disponibles

### **pipe_cd_update_docker.yaml**
Cambiar imagen Docker en pipelines de producción.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_docker.yaml
```

---

### **pipe_cd_update_kubernetes.yaml**
Cambiar cluster Kubernetes y namespace.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_kubernetes.yaml
```

---

### **pipe_cd_update_variables.yaml**
Cambiar variables de entorno (ENVIRONMENT, etc).

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_variables.yaml
```

---

### **pipe_cd_update_azure.yaml**
Cambiar suscripción Azure en tasks.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_azure.yaml
```

---

### **pipe_cd_update_script.yaml**
Cambiar contenido de scripts PowerShell.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_script.yaml
```

---

### **pipe_cd_update_migracion.yaml**
Realizar múltiples cambios simultáneamente (imagen, cluster, variables).

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_migracion.yaml
```

---

### **pipe_cd_reorder_stages_basic.yaml** 🆕
Reordenar stages usando `rank` - Cambio de orden básico.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_reorder_stages_basic.yaml
```

**Ejemplo**:
```
Antes:  Build → Test → Deploy → Validate
Después: Build → Deploy → Test → Validate
```

---

### **pipe_cd_reorder_stages_with_dependencies.yaml** 🆕
Reordenar stages Y actualizar dependencias automáticamente.

---

### **release_update_task_script_and_contents.yaml** 🆕 (Tool 42)
Actualizar tasks en releases existentes: DataDog script y SFTP Properties contents.

**Características**:
- Busca stages específicos: Develop, QA, y stages con patrón numérico (01-*, 02-*, etc.)
- Actualiza 2 tasks: DataDog (inputs.script) y SFTP Properties (inputs.contents)
- Soporta backup automático y dry-run
- Idéntico al template CD pero para releases existentes

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 42 (Release Updater)
# Seleccionar: Template 6 (release_update_task_script_and_contents.yaml)
# Ingresar: Release ID (ej: 56485)
# Confirmar: dry-run (s/n)
```

**Resultados esperados**:
- Stages encontrados: ~34 (Develop, QA, 01-31, CEDIS Lab)
- Cambios a aplicar: ~66 (2 tasks × 33 stages)
- Backup automático en ./outcome/backups

**Ejemplo de cambios**:
```
DataDog (inputs.script):
  Antes: echo -e "\n1- Get the DataDog config...\nrm -rf temp"
  Después: [nuevo script con paso 2 agregado]

SFTP Properties (inputs.contents):
  Antes: $(artifact.fileProperties)
  Después: $(artifact.fileProperties)\nNginxStatus.conf
```

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_reorder_stages_with_dependencies.yaml
```

**Ejemplo**:
```
Antes:  QA → Staging → Producción
Después: Staging → QA → Producción
(Producción ahora depende de QA)
```

---

### **pipe_cd_insert_security_stage.yaml** 🆕
Insertar nuevo stage de seguridad en posición específica.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_insert_security_stage.yaml
```

**Ejemplo**:
```
Antes:  Build → Deploy → Producción
Después: Build → Security Check → Deploy → Producción
```

---

### **pipe_cd_insert_stage_with_n_tasks.yaml** 🆕
Insertar un nuevo stage con N tasks, configurar triggers y artifact branch filters, actualizar dependencias y reordenar por rank.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_insert_stage_with_n_tasks.yaml
```

**Ejemplo**:
```
Antes:  Staging → Producción
Después: Staging → Pre Deploy Validation → Producción

- Pre Deploy Validation contiene 3 tasks (Unit Tests, Security Scan, Smoke Tests)
- Producción depende de Pre Deploy Validation (no de Staging)
- Artifact trigger configurado con branch filter: refs/heads/main
- Artifact branch filter actualizado a "main"
```

**Características**:
- Stage con N tasks escalable (copiar y pegar bloques de task)
- Triggers: `action: add` / `update` / `remove` con `branchFilters`
- Artifact filters: actualizar `definitionReference.branch.id` y `.name`
- Reordenamiento por `rank`
- Dependencias entre stages actualizadas automáticamente

---

### **pipe_cd_move_to_folder.yaml** 🆕
Mover pipelines CD a otra carpeta dentro del proyecto de Azure DevOps.

Soporta el placeholder `{current}` para mover preservando el path relativo.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_move_to_folder.yaml
```

**Ejemplo**:
```
path: '\Decomiso{current}'
# Si el path actual es \GCP\Proyecto WMS
# Resultado: \Decomiso\GCP\Proyecto WMS
```

---

### **pipe_cd_autosort_stages.yaml** 🆕
Auto-ordenar stages numericos alfanumericamente, manteniendo fijos los stages no numericos.

**Comportamiento**:
1. Los stages en `fixed_stages` mantienen su posicion original
2. Los stages que coinciden con `sort_pattern` (default: empiezan con numero) se ordenan alfanumericamente
3. Todos los ranks se renumeran consecutivamente (1..N)

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_autosort_stages.yaml
```

**Ejemplo**:
```
Antes:  Develop → QA → Production → 03-Laguna → 01-Culiacan → 02-Leon
Después: Develop → QA → Production → 01-Culiacan → 02-Leon → 03-Laguna
```

**Opciones configurables**:
- `fixed_stages`: lista de stages que no se reordenan (default: Develop, QA, Production)
- `sort_pattern`: regex para identificar stages a ordenar (default: `^\d+`)
- `sort_order`: `asc` (ascendente) o `desc` (descendente)

---

### **pipe_cd_update_task_script_and_contents.yaml** 🆕
Actualiza `inputs.script` de una tarea y `inputs.Contents` de otra tarea en releases con `fixed_stages` y stages que coinciden con un patrón.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_task_script_and_contents.yaml
```

**Ejemplo**:
```
Task "Ejecutar Deployment Script":
  • inputs.script se reemplaza por nuevo contenido
Task "Copiar Artifacts de Release":
  • inputs.Contents pasa de **/artifact-v1/** a **/artifact-v2/**
```

**Características**:
- Busca en stages fijos por nombre + stages con **regex** (`pattern`)
- `old_value` es opcional: el engine sobrescribe el campo con `new_value`
- Reemplaza `inputs.script` y `inputs.Contents`
- Ideal para releases con stages fijos + stages con patrón numérico

---

### **pipe_cd_replace_agent_pools_all.yaml** 🆕
Reemplazar agent pools (queueId) en **todos los stages** del pipeline CD.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_replace_agent_pools_all.yaml
```

**Características**:
- Formato plano de `options.replace_agent_pools`: `{old_queue_id: new_queue_id}`
- Aplica a todos los `deployPhases[].deploymentInput.queueId` del pipeline
- Solo reemplaza cuando el queueId actual está en el mapeo; sin coincidencias → sin PUT
- Útil para migrar pools inexistentes (error `No agent pool found with identifier X`)

---

### **pipe_cd_replace_agent_pools_stages.yaml** 🆕
Reemplazar agent pools (queueId) **solo en stages específicos** filtrados por nombre o regex.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_replace_agent_pools_stages.yaml
```

**Características**:
- Formato estructurado de `options.replace_agent_pools`: `stages` + `mappings`
- `stages` usa la misma semántica que `search.stages`: `name` (exacto/wildcards `*`) y `pattern` (regex `re.match`, anclado al inicio; usar `$` para exacto, `(?i)` para case-insensitive)
- Lógica OR entre criterios; strings sueltos se tratan como `name`
- Los stages no filtrados conservan su queueId intacto
- Regex inválido aborta con error claro al parsear (fail-fast)

**Ejemplo**:
```yaml
options:
  replace_agent_pools:
    stages:
      - name: "QA"
      - name: "Production"
      - pattern: "^\\d{2}-"     # stages regionales 01-*, 02-*, ...
    mappings:
      1749: 5331                # → "gents-AutoScaling-Releases"
```

---

### **pipe_cd_remove_variable.yaml** 🆕
Eliminar una variable de un pipeline CD.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_remove_variable.yaml
```

**Características**:
- Usa `action: "remove"` en `update.variables`
- `scope: "release"` (default): elimina de `definition.variables` (global del pipeline)
- `scope: "environment"` + `stage`: elimina de `environments[].variables` de un stage específico (una regla por stage, `stage` es nombre exacto — no soporta wildcards)
- Si la variable no existe en el scope → warning, se omite (no falla, sin PUT)
- Los cambios se registran con tipo `variable_remove`

**Variante**: `pipe_cd_remove_variable_tuSecret.yaml` — copia lista para usar que elimina la variable `tuSecret` en scope `release`. No existe scope comodín: cualquier valor de `scope` distinto de `"environment"` se trata como `"release"`.

**Ejemplo**:
```yaml
update:
  variables:
    - name: "VARIABLE_A_ELIMINAR"
      action: "remove"
      scope: "release"
    - name: "VARIABLE_A_ELIMINAR"
      action: "remove"
      scope: "environment"
      stage: "QA"
```

---

### **pipe_cd_update_task_kubectl_remove_secret.yaml** 🆕
Quitar el secreto (`secretType`/`secretName`/`secretArguments`) de la task **kubectl apply**, solo donde el secreto sea exactamente `--from-literal=TU-SECRET=MuySecreto`.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 41
# Ingresar: scm/templates/pipe_cd_update_task_kubectl_remove_secret.yaml
```

**Características**:
- Usa `update.tasks[].when` → condición **atómica**: si `inputs.secretArguments` no coincide, la task no se toca (registrado en `skipped`, sin PUT para ese campo)
- `fields` → `new_value: ""` (el engine asigna valores, no borra claves; vaciar los inputs equivale a desactivar el secreto)
- `old_value` en `fields` también es precondición **por campo** (wildcards `*`); para "todo o nada" usar `when`
- El filtro de stage va en el criterio de task (`stage:`) — `search.stages` solo selecciona stages, no limita el search de tasks; sin `stage:` aplica en todos
- `name` soporta wildcards `"kubectl*"`; `stage` es match exacto

---

## 🚀 Cómo Usar

### **Templates para Tool 41 (Pipeline Updater Template)**

Estos templates modifican **definiciones** de pipelines CD (Release Definitions).

### **Templates para Tool 42 (Release Updater Template)** 🆕

Estos templates modifican **releases existentes** (por releaseId) via PATCH API.

#### **release_update_git_credentials.yaml**
Renueva credenciales Git (GIT_USER, GIT_PASS) en releases existentes.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 42
# Ingresar: --template scm/templates/release_update_git_credentials.yaml --release-id 987 --pat TOKEN
```

#### **release_update_node_version.yaml**
Actualiza NODE_VERSION por environment (QA=18, PROD=20).

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 42
# Ingresar: --template scm/templates/release_update_node_version.yaml --release-id 987 --pat TOKEN
```

#### **release_abandon_stale.yaml**
Marca releases como abandoned para limpieza trimestral.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 42
# Ingresar: --template scm/templates/release_abandon_stale.yaml --release-id 987,988 --pat TOKEN
```

#### **release_update_branchconfig.yaml** 🆕
Template unificado que realiza dos cambios en una sola operacion:
1. Busca la variable `branchConfig` con valor `config-cadenaSuministro` en **todos los stages** del release y la actualiza a `feature/feature-amad`.
2. Busca la task "get file k8-manifest" y reemplaza `path_pipelineConfig` por `path_pipelineConfigYml` en `inputs.script`.

Usa la nueva estructura `search` para separar criterios de busqueda de valores a actualizar.

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 42
# Ingresar: --template scm/templates/release_update_branchconfig.yaml --release-id 987 --pat TOKEN
```

#### **release_update_task_script_and_contents.yaml** 🆕
Actualiza `inputs.script` de una tarea y `inputs.Contents` de otra tarea en un **release existente** (Tool 42) con `fixed_stages` y stages que coinciden con un patrón regex.

**Características**:
- `search.stages` soporta `name` (exacto/wildcard) y `pattern` (regex)
- `old_value` es opcional: usar `"*"` o omitirlo para sobrescribir todo el campo
- Reemplaza `inputs.script` y `inputs.Contents`
- Ideal para releases con stages fijos + stages con patrón numérico

**Uso**:
```bash
python scm/main.py
# Seleccionar: Azure DevOps → Tool 42
# Ingresar: --template scm/templates/release_update_task_script_and_contents.yaml --release-id 987 --pat TOKEN
```

### **Estructura de Templates Tool 42**

**Estructura nueva (con search):**

```yaml
metadata:
  name: "Nombre del template"
  version: "1.2"
  description: "Descripcion"

search:
  stages:
    - name: "*"                      # o "QA", "PROD", etc.
    - pattern: "^\\d{2}-.*"          # regex para stages con patron (opcional)
  variables:                          # search_value: solo actualizar si el valor actual coincide
    - name: "branchConfig"
      value: "config-cadenaSuministro"
  release_ids: []                     # alternativa a release.ids

release:
  ids: []  # IDs de releases, o vacio para usar --release-id

update:
  global_vars:
    - name: "VAR_NAME"
      value: "new_value"
  env_vars:                           # solo name + value (stage viene de search.stages)
    - name: "branchConfig"
      value: "feature/feature-amad"
  tasks:                              # Actualizar campos de tasks en release environments
    - name: "get file k8-manifest"   # displayName de la task (case-insensitive)
      fields:
        - path: "inputs.script"      # Path anidado dentro de la task
          old_value: "old_text"      # Texto a buscar (reemplazo parcial)
          new_value: "new_text"      # Texto de reemplazo
  abandon: false
  description: "Nueva descripcion"

options:
  dry_run: true
  backup_path: "./outcome/backups"
```

**Estructura antigua (sin search, backward compatible):**

```yaml
update:
  env_vars:
    - stage: "QA"                    # stage inline
      name: "NODE_VERSION"
      value: "18"
      search_value: "old_value"      # search_value inline
```

**Notas**:
- Los flags CLI (`--set-var`, `--abandon`, etc.) sobrescriben los valores del template
- `--release-id` es requerido si el template no tiene `release.ids` ni `search.release_ids`
- `--pat` es siempre requerido (via CLI o config.json)
- `search.stages` define en que stages aplicar los cambios (`*` = todos)
- `search.variables` define el filtro: solo actualiza variables donde el valor actual coincide
- `update.env_vars` solo tiene `name` + `value` (sin `stage` ni `search_value` cuando se usa `search`)
- `tasks` busca en `deployPhases[].workflowTasks[]` de cada environment por `displayName` (case-insensitive)
- `tasks` respeta `search.stages`: si no es `*`, solo actualiza tasks en los stages especificados
- El reemplazo en tasks es parcial: busca `old_value` dentro del valor actual y lo reemplaza por `new_value`
- **Backward compatible**: templates sin `search` siguen funcionando con `stage` y `search_value` inline en `env_vars`

---

### **Paso 1: Personalizar Template**

Copia uno de los templates y personaliza los valores:

```yaml
metadata:
  name: "Tu nombre"
  comment: "Tu comentario"

search:
  stages: ["Tu stage"]
  tasks:
    - name: "Tu task"

update:
  tasks:
    - name: "Tu task"
      fields:
        - path: "inputs.tuPropiedad"
          old_value: "valor_actual"
          new_value: "valor_nuevo"
```

### **Paso 2: Guardar Template**

Guarda con un nombre descriptivo:
```
scm/templates/mi-cambio.yaml
```

### **Paso 3: Ejecutar**

```bash
python scm/main.py
```

Luego:
1. Selecciona: **Azure DevOps**
2. Selecciona: **Tool 41 (Pipeline Updater Template)**
3. Ingresa: **definition-ids** (ej: 3388,3389,3390)
4. Ingresa: **ruta del template** (ej: scm/templates/mi-cambio.yaml)
5. Confirma: **Y**

### **Paso 4: Revisar Resultados**

El programa generará un reporte JSON con los cambios aplicados.

---

## 📖 Documentación

Para más información sobre el formato de templates, consulta:

- `docs/features/feature_actualizacion_pipeline_cd_with_template/README.md`
- `docs/features/feature_actualizacion_pipeline_cd_with_template/ESPECIFICACION.md`
- `docs/features/feature_actualizacion_pipeline_cd_with_template/EJEMPLOS.md`

---

## ✅ Checklist Antes de Ejecutar

- [ ] Personalicé el template
- [ ] Verifiqué nombres exactos de stages/tasks
- [ ] Preparé lista de definition-ids
- [ ] Guardé el archivo en `scm/templates/`
- [ ] Leí la documentación
- [ ] Estoy listo para ejecutar

---

## 🔒 Seguridad

✅ Validación automática de estructura  
✅ Confirmación del usuario antes de ejecutar  
✅ Snapshots automáticos antes de cambios  
✅ Rollback automático si algo falla  
✅ Auditoría completa en cada pipeline  

---

### Historial de cambios

| Versión | Fecha | Cambios |
|---|---|---|
| 1.2.15 | 2026-11-30 | Feature: Nuevo template `pipe_cd_update_task_kubectl_remove_secret.yaml` — vacía `inputs.secretType`/`secretName`/`secretArguments` de la task kubectl apply solo donde `secretArguments` == valor esperado (condición `when` atómica); filtro de stage via `stage:` en el criterio de task |
| 1.2.14 | 2026-11-30 | Fix: Template `pipe_cd_remove_variable_tuSecret.yaml` — corregido `scope: "*"` a `scope: "release"` (el engine trata cualquier scope ≠ `environment` como `release`; no existe comodín), `search.variables` usa el nombre real `tuSecret`, y documentación ampliada en `metadata.comment`/`description`. Tests: 4 |
| 1.2.13 | 2026-11-27 | Feature: Nuevo template `pipe_cd_remove_variable.yaml` — elimina variables de pipelines CD via `action: "remove"` en `update.variables` (scope `release` y scope `environment` con `stage`) |
| 1.2.12 | 2026-11-27 | Feature: Nuevos templates `pipe_cd_replace_agent_pools_all.yaml` (reemplazo de queueId en todos los stages) y `pipe_cd_replace_agent_pools_stages.yaml` (filtro por stage con `name`/`pattern`, formato estructurado `stages` + `mappings`) |
| 1.2.11 | 2026-09-07 | Feature: Documentación completa de template `release_update_task_script_and_contents.yaml` (Tool 42) con ejemplos y resultados esperados |
| 1.2.10 | 2026-09-07 | Fix: Corregir path `inputs.Contents` a `inputs.contents` (lowercase) en template |
| 1.2.9 | 2026-09-07 | Fix: Agregar sanitización de definición en `azdo_client.py` para detectar y limpiar duplicate keys antes de enviar a Azure DevOps |
| 1.2.8 | 2026-09-07 | Feature: Agregar soporte `stage` filter en search.tasks para limitar búsqueda a stages específicos |
| 1.2.7 | 2026-09-07 | Fix: `search_tasks` busca en `deploymentInput.tasks` O `workflowTasks`, no en ambos (evita duplicados) |
| 1.2.6 | 2026-09-07 | Fix: `_task_matches` ahora busca en `task.name` (workflowTasks) además de `displayName` (deploymentInput.tasks) |
| 1.2.5 | 2026-09-07 | Fix: `search_tasks` ahora busca en `workflowTasks` además de `deploymentInput.tasks`; `_apply_task_updates_to_stage` también |
| 1.2.4 | 2026-09-07 | Fix: `search.tasks.type` ahora compara contra `definitionType` y `task.name`; removido `type` de templates que causaba 0 task matches |
| 1.2.3 | 2026-09-07 | Agregado template `release_update_task_script_and_contents.yaml` (Tool 42); soporte `pattern` regex y `old_value` opcional en release updater |
| 1.2.2 | 2026-09-07 | `search.stages` soporta `pattern` (regex); template `pipe_cd_update_task_script_and_contents.yaml` usa fixed_stages + pattern_stages |
| 1.2.1 | 2026-09-07 | Agregado template `pipe_cd_update_task_script_and_contents.yaml` |
| 1.2 | 2026-08-09 | Templates iniciales listos para usar |

**Versión**: 1.2.15  
**Última actualización**: 2026-11-30  
**Estado**: ✅ Listos para usar
