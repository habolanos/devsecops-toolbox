# 03 — Nueva opción: Profile Generator (generador de perfiles desde un Release ID)

## La idea (texto del usuario)

> "una nueva opción que se encargue de generar un archivo yaml de perfil desde
> un releaseID — como un generador de perfiles [tipo] profile_api_template.yaml
> para obtener un muy buen perfil de lo que se debe realizar"

## Lectura funcional

Complemento natural de la opción 57 (validador): en vez de escribir el perfil a
mano, la tool **analiza un release real** y emite un `profile_<id>.yaml` con
`match` aprendido, `require_stages` detectado, y `checks[]` inferidos de lo que
el release efectivamente tiene — que luego el equipo revisa/refina.

**Nombre propuesto**: `azdo_release_profile_generate.py` — **opción 56** del
menú azdo (55 = Branches To Delete Resolver; la 57 queda para el validador).

## Problema que resuelve

Escribir `profile_api_template.yaml` a mano exige conocer de antemano qué
variables, stages, tasks y estructura de properties tiene cada familia de app.
El generador invierte la dirección: **un release "golden" (que hoy despliega
bien) se convierte en la referencia** — el perfil nace de la realidad, no de la
suposición. Es el mismo patrón de `aws config conformance-pack` generado desde
un recurso, o `inspec init` + scaffold.

## Flujo propuesto

```
Release ID ─► collect_release_context() (reusa extractores de la 50)
                  │
                  ▼
        infer_profile(ctx)
          ├─ profile.id/title   ← regex del nombre del pipeline
          ├─ match[]            ← rasgos detectados (name_regex, vars presentes,
          │                       stages, kinds de artifact, RELEASE_ID)
          ├─ require_stages     ← stages Validator/Validador presentes
          ├─ checks[]           ← uno por:
          │      variable release (not_empty / none_true)
          │      variable env presente en TODOS los funcionales (not_empty_all +
          │                      same_across_stages si valor idéntico /
          │                      is_secret_all si matchea patrón secreto)
          │      stage Validator presente + ejecutado + sin errores
          │      artifact properties_git / PR mergeado
          │      properties_repo (rama, folder, RELEASE_ID evaluable)
          │      tasks: required (presente en todos) / sin scripts inline /
          │             sin comandos externos / orden válido / secureFile var
          │      inspection_rules (no_violations por regla detectada)
          └─ fix{} por check    ← según naturaleza: set_variable /
                                  parity_variable / mark_secret /
                                  block_override / redeploy_stage / manual
                  │
                  ▼
        yaml.dump → outcome/profile_<id>.yaml  (+ resumen en consola:
        N checks inferidos · M fix automatizables · warnings de ambigüedad)
```

## Decisiones de diseño (ya resueltas contra el template)

| Decisión | Elección | Razón |
|---|---|---|
| ¿De dónde sale el `match:`? | `pipeline_name_regex` derivada del nombre real (tokenizar por guiones: runtime/equipo/cloud), `variable_present` de las vars distintivas (nombres con `gke|ksa|secret|artifact.`), `has_stage_any` si hay Validator/Validador, `artifact_kind` si hay properties_git | Los rasgos que discriminan una familia de pipeline de otra son exactamente esos |
| `stages: functional` | Se infiere: `functional = environments - EXCLUDED_RELEASE_SCOPE_STAGES` (reusa la lista del remediator) | Misma convención en todo el repo |
| ¿Qué vars se vuelven checks? | (a) presentes en TODOS los funcionales → `not_empty_all` (+`same_across_stages` si valor idéntico; (b) solo en algunos → NOTA manual, no check (sería falso positivo); (c) con patrón secreto → `is_secret_all` (reusa `_NAME_SECRET_RX`); (d) vacías en release → `not_empty` con fix `set_variable` | El release golden define lo que el perfil exige |
| ¿Checks de tasks? | De `stage_tasks_snapshot` (todos los funcionales): task presente en todos → `present_in_all`; scripts inline detectados → `max` con el umbral real; comandos externos → `empty`; orden validación<deploy → `ordered_before`; inputs `secureFile` → `input_equals_var` | La "forma" de las tasks del release golden es parte del perfil |
| ¿`inspection_rules`? | Si el stage SCM Inspection corrió: un check `no_violations` por cada regla reportada (RULE_1_SECRET, STAGE_VARIABLES, SECURITY_SCAN) | El perfil afirma lo que el stage valida |
| `fix:` inferido | `mark_secret` si isSecret; `parity_variable` si la var falta en algún funcional; `set_variable` si release-level vacía; `block_override` si allowOverride=true; `redeploy_stage` si validator no corrió; `manual` si no hay acción automática | Mismo catálogo que la 57 |
| Valores concretos vs. presencia | El check generado valida PRESENCIA/estructura (`not_empty`, `is_secret`, `regex`), NO el valor literal — los valores son por-ambiente y cambiarían entre releases | Copiar `gke-oms-prod` literal al perfil haría fallar a los releases de QA |
| Interactividad | Opcional: tras generar, lista los checks inferidos para marcar/omitir (`--no-review` lo emite tal cual) | Control del equipo sobre lo que el perfil exige |

## Salida

- `outcome/profile_<pipeline-slug>_<ts>.yaml` — YAML con cabecera comentada
  (id, release origen, fecha, hint de revisión).
- `metadata.generated_from: {release_id, definition_id, pipeline_name, date}`
  dentro del YAML — trazabilidad de la fuente golden.
- Resumen en consola: N checks por sección, cuántos fix automatizables, lista
  de ambigüedades (vars en algunos stages, valores que difieren por stage →
  sugerencia de `same_across_stages` vs. per-env manual).
- `--out <ruta>` para escribir directo a `scm/azdo/profiles/`.

## Ejemplo con tu release 65385 (def 1941, OMS springboot-21)

El generador produciría ~estos bloques (recorte):

```yaml
profile:
  id: springboot-java21-oms-gcp               # de tokens del nombre
  title: "di-com-formatted-…-springboot-java-21-OMS-GCP-CD"
  generated_from: {release_id: 65385, definition_id: 1941, date: "2026-12-17"}

match:
  - pipeline_name_regex: "(?i)springboot-java-21.*OMS.*GCP"   # tokens raros del nombre
    weight: 5
  - variable_present: "artifact.nameSpaceGateway"  weight: 2
  - variable_present: "gkeSecretManager"           weight: 2
  - has_stage_any: ["Validator", "Validador"]      weight: 2
  - artifact_kind: properties_git                  weight: 3

require_stages:
  any_of: [["Validator", "Validador"]]
  functional_min: 11                             # 15 envs - 4 infra

checks:
  - {id: GEN-VAR-001, rule: STAGE_VARIABLES,
     source: env_variable, args: {name: artifact.nameSpace, stages: functional},
     assert: {operator: not_empty_all}, fix: {action: parity_variable}}
  - {id: GEN-SEC-001, rule: RULE_1_SECRET,
     source: env_variable, args: {name_regex: "(PASS|…|GSA|KSA)", stages: functional},
     assert: {operator: is_secret_all}, fix: {action: mark_secret}}
  - {id: GEN-VAL-001, source: validator_log, args: {field: validator_ran},
     assert: {operator: equals, value: true}, fix: {action: redeploy_stage}}
  - {id: GEN-TSK-001, rule: PIPELINE_TASK_REQUIRED, source: stage_tasks,
     args: {task_name: "get file properties", stages: functional},
     assert: {operator: present_in_all}}
  - {id: GEN-INS-001, rule: STAGE_VARIABLES, source: inspection_rules,
     args: {rules: [STAGE_VARIABLES], stages: functional},
     assert: {operator: no_violations}}
  # … uno por variable/stage/task encontrada
```

## Diferencia con la opción 57 (validador)

| | Opción 57 (validador) | Opción 56 (generador) |
|---|---|---|
| Entrada | release-id **+** perfil YAML | solo release-id |
| Dirección | release → evalúa contra perfil | release → **produce** el perfil |
| `source`/`assert` | ejecuta las aserciones | **infiere** qué aserción aplica |
| Salida | score % + reporte de cumplimiento | archivo `profile_*.yaml` |
| Reuso | lee perfiles de `scm/azdo/profiles/` | escribe perfiles a ese dir |

Juntas cierran el ciclo: **56 genera el perfil golden → 57 valida releases
posteriores contra él** (y el mismo 57 con `--fix-template` remedia lo que se
desalineó).

## Confirmación

El diseño es consistente con todo lo existente:
- Reusa los **mismos extractores** que la 50 (release detail, stages,
  variables, tasks snapshot, validator log, properties repo, PR, inspection).
- Emite el **mismo esquema** que `profile_api_template.yaml` (§match/checks/fix).
- `fix` produce las **mismas reglas** del remediator (44) → aplicables vía 41/42.
- Ubicación natural `scm/azdo/profiles/` + tests en `tests/unit/`.

**Confirmo**: la opción generadora es viable, complementaria (56 = escribe el
perfil que 55 evalúa) y cabe en ~400-500 líneas reutilizando la maquinaria.

¿Procedo al `04_PLAN_IMPLEMENTACION` (55 + 56) o prefieres ajustar algo del
alcance del generador primero?
