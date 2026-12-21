# 02 — Diseño candidato: Release Profile Check

## Vista general

```
Release ID ──► collect_release_context() ──► score_profiles(profiles_dir, ctx)
                     │ (reusa extractores                │ ranked candidates
                     │  de la opción 50)                 ▼
                     │                    ┌─ [1] springboot-java21-oms-gcp (92%)
                     │                    ├─ [2] springboot-generic-gcp    (61%)
                     │                    └─ [3] <ruta yaml propia>
                     │                           │ usuario selecciona
                     ▼                           ▼
              evaluate_checks(ctx, profile.checks)
                     │
                     ▼
        score = passed/total → reporte consola + JSON/HTML en outcome/
                     │ fallas agrupadas por severidad, cada una con su `fix`
                     ▼
        opcional: --fix-template → reglas remediator → yaml opción 41/42
```

**Nombre propuesto**: `azdo_release_profile_check.py` — **opción 57** del menú
azdo (55 = Branches To Delete Resolver, 56 = generador).

---

## 1. El template YAML de perfil

Ubicación: `scm/azdo/profiles/<profile_id>.yaml` (versionables por equipo; el
usuario también puede pasar `--profile <ruta>` a un archivo fuera del dir).

```yaml
profile:
  id: springboot-java21-oms-gcp
  title: "Spring Boot · Java 21 · OMS · GKE"
  version: "1.0.0"
  description: "Perfil para pipelines di-com-*-springboot-java-21-OMS-GCP-CD"
  owner: "SRE-Coppel"

# ── Auto-detección: cada regla cumplida suma `weight` ──
match:
  - pipeline_name_regex: "(?i)springboot-java-21.*OMS.*GCP"
    weight: 5
  - variable_present: "gkeSecretManager"        # release o cualquier env
    weight: 2
  - variable_present: "ksaSecretManager"
    weight: 2
  - has_stage_any: ["Validator", "Validador"]
    weight: 2
  - artifact_kind: properties_git                # usa repo properties
    weight: 3

# ── Precondiciones: deben cumplirse para evaluar el perfil ──
require_stages:
  any_of: [["Validator", "Validador"]]           # al menos uno
  functional_min: 2                              # ≥2 stages funcionales

# ── Checks: todos los atributos a validar + acción ──
checks:
  - id: OMS-VAR-001
    title: "SECURE_FILE_NAME definida y no vacía"
    severity: HIGH                               # HIGH | MEDIUM | LOW
    source: release_variable
    args: {name: SECURE_FILE_NAME}
    assert: {operator: not_empty}
    fix:
      action: set_variable
      scope: release                             # release | environment:<stg>
      hint: "Nombre del secure file que consume Validador"

  - id: OMS-VAR-002
    title: "artifact.nameSpace presente en todos los stages funcionales"
    severity: HIGH
    source: env_variable
    args: {name: artifact.nameSpace, stages: functional}
    assert: {operator: not_empty_all}
    fix:
      action: parity_variable                    # → reglas remediator por stage
      source_stage: Develop
      hint: "Copiar el valor del stage fuente a los que faltan"

  - id: OMS-VAR-003
    title: "Variables con PASS/TOKEN marcadas isSecret"
    severity: HIGH
    source: env_variable
    args: {name_regex: "(PASS|PASSWORD|TOKEN|SECRET)", stages: functional}
    assert: {operator: is_secret_all}
    fix: {action: mark_secret}

  - id: OMS-VAL-001
    title: "Stage Validator ejecutado y sin errores en el último deploy"
    severity: HIGH
    source: validator_log
    args: {field: validator_ran}
    assert: {operator: equals, value: true}
    fix:
      action: redeploy_stage
      stage: "Validator"
      hint: "Re-disparar el stage tras corregir las variables"

  - id: OMS-VAL-002
    title: "install_image y prod_image distintos en el log del Validator"
    severity: MEDIUM
    source: validator_log
    args: {fields: [install_image, prod_image]}
    assert: {operator: all_present}
    fix: {action: manual, hint: "Revisar el unified script del Validador"}

  - id: OMS-PROP-001
    title: "Properties repo = rama master y carpeta del componente"
    severity: MEDIUM
    source: properties_repo
    args: {field: props_branch}
    assert: {operator: equals, value: master}
    fix: {action: manual, hint: "Corregir artifact alias en la definición"}

  - id: OMS-PROP-002
    title: "RELEASE_ID en el folder de properties coincide con el release"
    severity: LOW
    source: properties_repo
    args: {field: props_evaluable}
    assert: {operator: equals, value: true}
    fix: {action: manual, hint: "Verificar convención de carpeta"}

  - id: OMS-ART-001
    title: "Artifact build presente y con PR mergeado"
    severity: HIGH
    source: pr
    args: {field: pr_matches}
    assert: {operator: equals, value: true}
    fix: {action: manual, hint: "El release debe apuntar a un merge a master"}

  - id: OMS-SEC-001
    title: "Ninguna variable settable at release time (allowOverride)"
    severity: MEDIUM
    source: release_variable
    args: {flag: allowOverride}
    assert: {operator: none_true}
    fix: {action: block_override}                # → update allowOverride:false
```

### Reglas del esquema

- `match` → solo para auto-detección; no forma parte del score de cumplimiento.
- `require_stages` → si no se cumple, el perfil se marca **no aplicable**
  (score N/A) en vez de fallar todos los checks.
- `checks[].fix` es **declarativo**: la tool traduce acciones de variables a
  reglas `{name, action, scope, stage, value, isSecret, allowOverride}` del
  remediator; `redeploy_stage`/`manual` quedan como instrucción.

---

## 2. Catálogo de `source` (fuentes de datos)

Cada `source` mapea a un extractor ya existente en
`azdo_release_diagnostic.py` — el contexto se colecta UNA vez y se pasa a la
evaluación:

| source | Qué expone en `ctx` | Extractor reutilizado |
|---|---|---|
| `release_variable` | `rel.variables` (release snapshot) | `release_variables(rel)` |
| `definition_variable` | `definition.variables` | `get_release_definition` (nuevo, API GET definición) |
| `env_variable` | vars por stage; `stages: functional` excluye SCM Inspection/Validator/Validador/Rollback | `env_variables(rel, stage)` + `EXCLUDED_RELEASE_SCOPE_STAGES` |
| `validator_log` | `{validator_ran, install_image, prod_image, kubectl_apply, excepto, validator_errors, validator_stage}` | `validator_log_texts` + `extract_images_from_log` + `extract_excepto` |
| `artifact` | artifacts clasificados (build/git/properties) | `extract_artifacts`, `classify_git_artifacts`, `is_properties_artifact` |
| `properties_repo` | `{props_repo_name, props_branch, props_folder_path, props_evaluable, props_match, props_folder_commit}` | `find_properties_repo`, `folder_commits`, `relase_id_matches_rollback` |
| `pr` | `{pr, pr_url, pr_commit, pr_matches}` | `find_pr_for_commit`, `pr_definitive_commit` |
| `stage` | por stage: `{exists, status, deploy_attempts, tasks_snapshot}` | `stage_env_any`, `stage_snapshot`, `stage_tasks_snapshot` |
| `stage_tasks` | tasks por stage del release snapshot: `{name, taskId, inputs, inline_script_chars, external_commands, order}` — detecta anomalías estructurales (scripts inline grandes, curl/wget, inputs de tasks) DIRECTO sobre `release.environments[].deployPhases[].workflowTasks`, sin depender del log del inspector | nuevo `stage_tasks(rel, stage)` sobre el JSON del release (firma idéntica a lo que `SECURITY_SCAN` reporta en logs) |
| `inspection_rules` | violaciones del release agrupadas por **regla** del inspector (`{rule: [(stage, detail)]}`) — un check "alineado" afirma "el release no debe violar la regla X" | `parse_log`/`discover` de `scm_inspection_remediator` (re-ejecuta el parseo del log del stage SCM Inspection) — el resultado queda consistente con lo que AzDO reporta |
| `comparativo` | pares install↔rollback por campo | `stage_tasks_snapshot` (install vs rollback) |
| `folio` | campos del folio Service Desk | `build_folio` |

## 3. Catálogo de `assert.operator`

| Operador | Semántica |
|---|---|
| `equals` / `not_equals` | valor == / != `value` |
| `exists` / `not_exists` | la fuente/campo está presente |
| `not_empty` / `empty` | string/lista no vacía |
| `not_empty_all` | `not_empty` en TODOS los stages listados |
| `is_secret_all` | `isSecret=true` en todas las ocurrencias que matchean `name_regex` |
| `none_true` | ninguna variable con `flag` en true |
| `regex_match` | valor ~ `value` (patrón) |
| `contains` / `not_contains` | substring/sublista (en `stage_tasks`: alguna task cuyo `field` contiene `value`) |
| `one_of` | valor ∈ `values[]` |
| `same_across_stages` | mismo valor en todos los stages de `args.stages` |
| `gt` / `lt` / `max` | numérico (`gt`/`lt` = comparación del campo; en `stage_tasks`: existe task con `field` > / < `value`; `max` = ningún elemento supera `value`) |
| `all_present` | todos los `args.fields`/`required` presentes |
| `exists_any` | al menos uno de `args.names` existe (Validator\|Validador) |
| `present_in_all` | `args.task_name`/`name` existe en TODOS los stages |
| `input_equals_var` | input de task = `$(VAR)` (referencia de variable) |
| `ordered_before` | tasks `args.before` aparecen antes que `args.after` |
| `empty` | lista/string vacía (p. ej. `external_commands`, `validator_errors`) |
| `no_violations` | `inspection_rules`: cero violaciones de `args.rules` en `args.stages` |
| `equals_value` | igual a `value` con sustitución `$(release_id)`, `$(var)` |

Formato de evaluación: `run_check(ctx, check)` →
`{status: pass|fail|warn|skip, actual, expected, evidence}`.
`skip` si la fuente no está disponible (p. ej. release sin stage Validator →
los checks `validator_log` van `skip` o `warn` según `severity`).

### Alineación con las reglas del inspector (`rule:`)

Cada check puede llevar `rule: <RULE_ID>` — la regla del inspector AzDO a la
que se alinea (`RULE_1_SECRET`, `STAGE_VARIABLES`, `RULE_5_OVERRIDE`,
`SECURITY_SCAN`, `BRANCH_CONFIG`, `VAL_*`, `PIPELINE_TASK_*`…). Sirve para:

- **Trazabilidad**: el reporte agrupa por regla igual que el stage SCM
  Inspection — "fallaste RULE_1_SECRET" significa lo mismo en ambos lados.
- **Dedupe conceptual**: un check `source: inspection_rules` con
  `no_violations` cubre la regla entera; checks puntuales (`stage_tasks`,
  `env_variable`) cubren la *misma* anomalía de forma estructural — `rule:`
  deja explícito que son dos vistas del mismo requisito.
- **Re-ejecución**: un fix puede apuntar "re-correr la regla" (opción 44/52
  generan el template que la resuelve).

## 4. Catálogo de `fix.action`

| action | Qué hace | Salida |
|---|---|---|
| `set_variable` | regla `add`/`update` con `scope` declarado | regla → template remediator |
| `parity_variable` | reglas `add` por stage faltante copiando `source_stage` | reglas env → template |
| `mark_secret` | regla `update` con `isSecret: true` | regla → template |
| `block_override` | regla `update` con `allowOverride: false` | regla → template |
| `remove_variable` | regla `remove` | regla → template |
| `redeploy_stage` | instrucción/API para re-disparar el stage | nota + opción de ejecutar |
| `manual` | solo instrucción `hint` | línea en reporte |

Las reglas generadas se consolidan con `simplify_scope_rules` y se escriben
como `pipe_cd_profile_fix_<defId>.yaml` (definición, opción 41) y/o
`release_profile_fix_<relId>.yaml` (release, opción 42) — **mismo formato que
la opción 44**, reuso total del motor.

## 5. Auto-detección de perfil

```python
def score_profiles(profiles: List[dict], ctx: dict) -> List[tuple]:
    """[(profile, score, [razones])] ordenado desc."""
```

Cada regla de `match` aporta `weight` si se cumple (regex sobre nombre del
pipeline/definición, presencia de variable, kind de artifact, stages).

- Score 0 → perfil no listado (o en gris si `--all-profiles`).
- Menú: top 3 + `o` = ruta propia + `0` = salir. Default = top scored.
- `--profile <ruta|id>` omite el menú (modo CI).

## 6. Reporte y score

```python
score = checks_passed / checks_evaluated    # skip/warn no cuentan en denominador opcionalmente
```

- **100%** → banner verde "release cumple el perfil X".
- **<100%** → tabla por severidad: `check | severity | actual vs esperado |
  fix sugerido`.
- `warn`/`skip` no penalizan (configurable con `--strict` → warn cuenta como
  fail y skip como warn).
- Export por defecto: `outcome/release_profile_check_<relId>_<ts>.{json,html}`
  vía `azdo_default_export` (convención del repo).
- **Exit codes**: `0` = 100%; `2` = fallos HIGH; `1` = solo MEDIUM/LOW
  (apto para gate en pipeline de CI o pre-merge check).

## 7. CLI propuesta

```
python azdo_release_profile_check.py --release-id 65385
python azdo_release_profile_check.py --release-id 65385 --profile springboot-java21-oms-gcp
python azdo_release_profile_check.py --release-id 65385 --definition-id 1941 \
    --fix-template --target both --dry-run
python azdo_release_profile_check.py --release-id 65385 --list-profiles
python azdo_release_profile_check.py --release-id 65385 --strict --threshold 90
```

## 8. Estructura de implementación

```
scm/azdo/
├── azdo_release_profile_check.py   # CLI + orquestación (~600 líneas)
├── profiles/
│   ├── springboot-java21-oms-gcp.yaml
│   ├── springboot-generic-gcp.yaml
│   └── README.md                   # cómo escribir un perfil
└── tools.py                        # opción 57 → launcher

scm/tests/unit/test_azdo_release_profile_check.py
```

El extractor de contexto convive en el mismo módulo (importa funciones de
`azdo_release_diagnostic` — mismo package, sin duplicar).

## 9. Fases sugeridas (MVP → completo)

| Fase | Alcance |
|---|---|
| **1 (MVP)** | Perfil YAML + match + fuentes `release_variable`/`env_variable`/`stage`/`validator_log` + operadores básicos (`equals`, `exists`, `not_empty(_all)`, `regex_match`, `one_of`) + reporte consola/JSON/HTML + menú de selección de perfil. ~1 perfil semilla (`springboot-java21-oms-gcp`) |
| **2** | Fuentes `properties_repo`, `pr`, `artifact`, `comparativo`, `folio` + operadores restantes + `--strict`/`--threshold` |
| **3** | `fix.action` → reglas remediator + `--fix-template` aplicable vía 41/42 + `redeploy_stage` ejecutable |
| **4** | `inputs:` parametrizados por perfil (estilo InSpec `inputs.yml`), `extends:` entre perfiles (generic → oms), gate CI documentado |

## 10. Riesgos / decisiones abiertas

- **`stages: functional`** reusa `EXCLUDED_RELEASE_SCOPE_STAGES` del
  remediator — la lista de stages de infraestructura vive en un solo lugar.
- **`definition_variable`** requiere GET de la definición (la opción 50 hoy
  solo baja el release) — una llamada extra, opcional si el perfil no usa la
  fuente.
- **Versionado del perfil**: `profile.version` + `schema_version` para evolución
  del formato sin romper perfiles viejos.
- **Ambigüedad de perfiles**: si dos perfiles empatan en score, el menú los
  muestra ambos — nunca se adivina en silencio (la idea pide confirmación del
  usuario).
