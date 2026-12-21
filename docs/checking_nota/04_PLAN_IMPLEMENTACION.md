# 04 — Plan de implementación

## Orden

1. **Opción 56 — `azdo_release_profile_generate.py`** (generador de perfiles)
   — produce el insumo de la 57.
2. **Opción 57 — `azdo_release_profile_check.py`** (validador) — consume los
   perfiles generados.

---

## Fase 1 — Opción 56 (generador) ✅ implementado (v1.9.131)

### Archivos

| Archivo | Acción |
|---|---|
| `scm/azdo/azdo_release_profile_generate.py` | nuevo — CLI + inferencia + emisión YAML |
| `scm/azdo/tools.py` | opción `"56"` en `TOOLS` + sub-menú `tool_key == "56"` (patrón de la 44) |
| `scm/azdo/profiles/` | directorio nuevo para perfiles (+ `README.md` corto) |
| `scm/tests/unit/test_azdo_release_profile_generate.py` | tests de inferencia con release fixture (sin red) |
| `scm/azdo/README.md` | sección de la opción + fila de historial |
| `scm/README.md`, `README.version.md`, `README.md`, `VERSION` | bump patch + historial |

### Diseño interno del script

```python
def collect_context(rel, headers, args) -> dict:
    functional   = [env.name ∉ EXCLUDED | "rollback" ∉ name | "dispach*" ∉ name]
    rel_vars     = rel["variables"]
    env_vars     = {stage: env["variables"]}
    tasks        = stage_tasks_snapshot(rel, stages=functional)
    artifacts    = extract_artifacts(rel) + classify_git_artifacts
    validator    = stage_env_any(rel, ["Validator","Validador"])
    → ctx

def infer_profile(ctx, rel, args) -> dict:    # YAML serializable
    profile.id   = slug tokens distintivos del nombre del pipeline
                   (runtime/team/cloud + sufijo -CD)
    match[]      = name_regex + variable_present(distintivas) +
                   has_stage_any(validator) + artifact_kind(properties_git)
    require_stages = validator any_of + functional_min
    checks[]     = inferidos (secciones A-I)
    metadata.generated_from = {release_id, definition_id, name, date}

def emit_yaml(profile, out_path) -> Path      # header comentado + safe_dump
def main()                                     # CLI + modo --interactive
```

### Reglas de inferencia (resumen)

- **Var release con valor** → `not_empty` (HIGH si name ~secure|cluster|project,
  MEDIUM si no); **vacía** → warning (no check — el golden no la validaría).
- **Var env en TODOS los funcionales**: valor idéntico → `same_across_stages`;
  valores distintos → `not_empty_all`; patrón secreto → `is_secret_all`
  (RULE_1_SECRET).
- **Var env parcial** → warning de ambigüedad (no check — decisión humana).
- **Stage Validator|Validador** → `exists_any` + `validator_ran` +
  `validator_errors=empty` + imágenes `all_present`.
- **Tasks funcionales**: presente-en-todos → `present_in_all` (cap 8);
  script inline → `max` (umbral `max(1000, observado)`); curl/wget → `empty`;
  secureFile → `input_equals_var`; orden validación<deploy → `ordered_before`.
- **Artifacts** → `properties_git exists`, `pr_matches=true`.
- **Properties/folio/comparativo** → checks declarativos (no requieren API
  extra — el perfil aserciona, no evalúa).
- **inspection_rules** → `no_violations` por STAGE_VARIABLES,
  RULE_1_SECRET+RULE_5_OVERRIDE, SECURITY_SCAN.

### CLI

```
python azdo_release_profile_generate.py --release-id 65385
python azdo_release_profile_generate.py --release-id 65385 \
    --profile-id oms-api --title "OMS API" --out scm/azdo/profiles/oms-api.yaml
python azdo_release_profile_generate.py --interactive   # pide release-id
```

### Salida

- `outcome/profile_<slug>_<ts>.yaml` (o `--out`) — header comentado con
  `generated_from` + resumen consola (checks por sección, fix automatizables,
  warnings de ambigüedad).

### Tests (sin red)

- fixture `rel` JSON (environments+variables+deployPhasesSnapshot+artifacts)
- infer: id/regex derivation, exclusión de stages infra (SCM Inspection,
  Validator, Validador, *Rollback, Dispacher-*), is_secret_all por patrón,
  same_across_stages vs not_empty_all, present_in_all, YAML round-trip.

---

## Fase 2 — Opción 57 (validador) ✅ implementado (v1.9.132)

- `azdo_release_profile_check.py`: carga `scm/azdo/profiles/*.yaml` →
  `collect_context` (reusa `diagnose_release` de la opción 50 — una colecta
  para validator/props/pr/artifacts + vars/env/tasks del snapshot) →
  `score_profiles` → menú → `run_check` por `source`/`assert` → score +
  reporte + exit code.
- Catálogos `source`/`assert`/`fix` según `02_DISENO.md` §2-4 — 12 fuentes
  implementadas (incluye `inspection_rules` con parse lazy del log del stage
  SCM Inspection vía `parse_log` del remediator, y `definition_variable`
  con GET lazy de la definición).
- `--fix-template` → `fix_rules` traduce los fix de las fallas a reglas del
  remediator → `release_inspection_fix_<relId>.yaml` (aplicable por opción 42).
- Exit codes: 0=100%, 1=MEDIUM/LOW, 2=HIGH/<`--threshold`, 3=no aplicable.
- Tests: `scm/tests/unit/test_azdo_release_profile_check.py` (46, sin red).

## Fase 4 — `inputs:` + `extends:` + gate CI ✅ implementado (v1.9.133)

(Fase 3 — `--fix-template` → reglas remediator — quedó cubierta en v1.9.132.)

- `profile.extends: <id|ruta>` — herencia recursiva (ciclos detectados);
  merge por sección: match/require_stages/inputs fusionados, checks por
  `id` (mismo id = override conservando posición).
- `inputs:` — `$(input.<nombre>)` resuelto en args/assert/fix; overrides
  `--set k=v` / `--inputs <yaml>`; coerción numérica en `max`.
- Perfil semilla `scm/azdo/profiles/springboot-generic-gcp.yaml` + ejemplo
  de gate CI en `scm/azdo/README.md` §23.
- profile_check v1.0.1. Tests: 55.

## Actualización v1.0.2 (v1.9.136) — cierre de gaps del catálogo

- Operadores `contains`, `not_contains`, `gt`, `lt` (diseño §3) ahora
  implementados: helper `_eval_scalar` compartido por `release_variable`/
  `definition_variable`/`validator_log`/`properties_repo`/`pr`; en
  `stage_tasks` `contains` = alguna task cuyo `field` contiene `value`
  (lista o string) y `gt`/`lt` = alguna task con `field` numérico > / <
  `value`.
- `--target {release|definition|both}` + `--definition-id` para
  `--fix-template`: además del yaml de release (opción 42) puede emitir el
  de definición (opción 41, `pipe_cd_inspection_fix_<defId>.yaml` via
  `generate_template` del remediator).
- Perfil semilla `scm/azdo/profiles/springboot-java21-oms-gcp.yaml`
  (extends del genérico + 14 checks OMS + match OMS/GKE).
- `redeploy_stage` sigue como instrucción en reporte (decisión: no
  re-disparar stages desde una tool de validación — queda manual).

## Verificación

- `pytest scm/tests/unit/test_azdo_release_profile_generate.py` (22)
- `pytest scm/tests/unit/test_azdo_release_profile_check.py` (46)
- `python scm/azdo/azdo_release_profile_generate.py --release-id <real>` contra
  un release golden → YAML parseable + checks coherentes.
- `python scm/azdo/azdo_release_profile_check.py --release-id <real>
  --profile <id>` → score + tabla de fallas + fix.
