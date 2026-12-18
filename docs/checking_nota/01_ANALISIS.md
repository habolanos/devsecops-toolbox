# 01 — Análisis de la idea

## La idea (texto del usuario)

> "Quiero una funcionalidad que vaya más allá de la azdo 50, y que valide un
> releaseid contra un template yaml del perfil de la aplicacion, entonces que
> valide que perfil es de la aplicacion e indique cual puede ser y que pida
> seleccionar el perfil — es decir el archivo template de yaml — para realizar
> la validacion, en cada template deben estar todos los atributos a validar y
> las acciones, para que al final informe si cumple al 100% con el perfil o si
> requiere organizar algo lo informe"

## Descomposición funcional

| # | Requisito | Interpretación |
|---|-----------|----------------|
| 1 | Validar un release ID | Mismo punto de entrada que la opción 50: release instance de AzDO (releases/<id>) |
| 2 | "validar qué perfil es de la aplicación e indique cuál puede ser" | **Auto-detección de perfil**: con el contexto del release (nombre del pipeline, variables, artifacts, stages) puntear los perfiles YAML disponibles y sugerir el/los que mejor calzan |
| 3 | "pida seleccionar el perfil — el archivo template yaml" | Menú de perfiles rankeado por score + opción de dar ruta propia; `--profile` para saltarse el menú |
| 4 | "en cada template deben estar todos los atributos a validar y las acciones" | El YAML de perfil es **declarativo**: lista de checks (atributo + aserción) y una **acción remedial** por check (qué hacer si falla) |
| 5 | "informe si cumple al 100% o si requiere organizar algo" | **Score de cumplimiento** = % de checks que pasan; por cada fallo se informa qué está mal y qué acción lo arregla. Opcional: generar template de corrección aplicable con opciones 41/42 |

## Qué aporta ya la opción 50 (`azdo_release_diagnostic.py`)

La opción 50 es un **diagnóstico de un release específico** con checks *hardcodeados*:
artifacts → PR → log del Validator → variables → properties repo → rollback →
comparativo install↔rollback → folio Service Desk.

Limitaciones que la idea ataca:

- Los checks están **en código** — cada familia de app (springboot-java-21 OMS,
  .NET Core, node, etc.) valida lo mismo; no hay "qué debería tener ESTA app".
- No hay noción de **cumplimiento** (score): el reporte lista hallazgos pero no
  dice "cumples 87% del perfil X".
- La remediación es manual: informa problemas pero no propone/genera el fix.

La idea convierte a la 50 en un **motor genérico de validación declarativa**:
los extractores se quedan, los checks se mueven a datos (YAML).

## Referencias "pro" (herramientas que ya hacen esto)

| Herramienta | Qué hace | Qué tomamos prestado |
|---|---|---|
| **Chef InSpec** (perfiles SAF/MITRE) | "Profiles" = carpeta `controls/` + `inspec.yml`; cada `control` tiene `impact`, `title`, `desc` y assertions `describe ... it { should cmp X }`. Reporta passed/failed con score | El **concepto de perfil con metadata** (`profile.name`, `version`, `description`) y checks con `severity` + rationale. También `inputs.yml` para parametrizar perfiles |
| **Checkov custom YAML policies** | Políticas declarativas: `metadata {id, name, category, severity, guideline}` + `definition {cond_type: attribute, attribute, operator, value}` con lógica `and/or/not`. Operadores: `equals`, `exists`, `not_empty`, `regex_match`, `contains`, `starting_with`… | El **shape del check en YAML**: `id`, `title`, `severity`, `guideline`/doc, `definition` con `attribute`+`operator`+`value`. Nuestro `source`+`args`+`assert` es el equivalente adaptado a dominio release |
| **kube-score / Polaris** | Validación de objetos K8s contra checklist de buenas prácticas; salida con **score/grade** y recomendaciones por hallazgo | El **score de cumplimiento** (✓/✗/⚠ con %) y el formato de reporte por severidad |
| **OPA / conftest** | Policy-as-code en Rego sobre documentos estructurados | Descartado por peso: Rego exige aprender un DSL; un YAML declarativo con operadores cubre el 95% de los casos. OPA queda como camino futuro si los checks se vuelven lógicas complejas |
| **aws-config conformance packs / Azure Policy** | Conjuntos de reglas declarativas que evalúan recursos y reportan % de cumplimiento | La noción de **conformance pack** = el YAML de perfil como artefacto versionable y compartible por equipo |

### Conclusión del benchmark

El patrón ganador en la industria es **policy-as-code declarativo en YAML**
(Checkov/InSpec), no un lenguaje de reglas (OPA). Nuestro perfil = `metadata +
match + checks[]`, donde cada check = `id/title/severity + source + assert +
fix`. Simple de escribir para un equipo SRE sin conocer DSLs.

## Actores y artefactos existentes a reusar

- `azdo_release_diagnostic.py` (v1.8.33): **todos los extractores** —
  `get_release_detail`, `extract_artifacts`/`classify_git_artifacts`,
  `stage_env_any` (fallback Validator/Validador), `env_variables`,
  `release_variables`, `validator_log_texts`, `extract_images_from_log`,
  `extract_excepto`, `find_pr_for_commit`, `find_properties_repo`,
  `folder_commits`, `relase_id_matches_rollback`, `stage_tasks_snapshot`,
  `build_folio`.
- `scm_inspection_remediator.py` (v1.0.7): modelo de reglas
  `{name, action, scope, stage, value, isSecret, allowOverride, note}` +
  `simplify_scope_rules` → genera templates `update.variables`.
- Engines `pipeline_updater` (opción 41) y `pipeline_cd_update_release`
  (opción 42): aplican `update.variables`/`tasks`/`variable_groups` a
  definición y release — el **brazo de remediación** ya existe.
- `azdo_default_export.write_default_reports`: export JSON+HTML a `outcome/`.

## Preguntas que el diseño responde

1. ¿Cómo se detecta el perfil? → bloque `match:` en cada YAML con reglas
   puntuables (regex sobre nombre del pipeline, presencia de variables,
   kinds de artifact, stages presentes).
2. ¿Qué se puede validar? → `source:` apunta a un extractor (variable env,
   variable release, campo del log del validator, artifact, properties repo,
   PR, stage, comparativo, folio).
3. ¿Cómo se arregla? → `fix:` declara la acción (`set_variable`,
   `parity_variable`, `mark_secret`, `redeploy_stage`, `edit_template`,
   `manual` + hint). Las acciones sobre variables se traducen a reglas del
   remediator → template aplicable vía 41/42.
4. ¿Cómo se reporta? → score % + tabla por severidad + JSON/HTML en `outcome/`
   + exit code para usar como gate en CI.
