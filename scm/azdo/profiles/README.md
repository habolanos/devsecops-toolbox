# 📦 Application Profiles (`scm/azdo/profiles/`)

Perfiles DevSecOps en YAML que describen **qué debe cumplir un release** de una
familia de pipelines CD (variables, stages, tasks, artifacts, secrets).

| Pieza | Rol |
|---|---|
| **Opción 56** — `azdo_release_profile_generate.py` | Genera un `profile_*.yaml` analizando un Release ID "golden" (match aprendido + checks inferidos + fix) |
| **Opción 57** — `azdo_release_profile_check.py` | Evalúa un release contra un perfil de este directorio (score % + acciones) |

## Formato

Ver especificación completa en
[`docs/checking_nota/02_DISENO.md`](../../../docs/checking_nota/02_DISENO.md) y
el ejemplo [`docs/checking_nota/profile_api_template.yaml`](../../../docs/checking_nota/profile_api_template.yaml).

```yaml
profile:          # id, title, version, schema_version, owner, generated_from,
                  # extends: <id|archivo> (herencia — mismo check.id = override)
inputs:           # {nombre: default} → $(input.nombre) en args/assert/fix;
                  # --set/--inputs del check los sobreescriben
match:            # reglas puntuables para auto-detección del perfil
require_stages:   # precondiciones (Validator|Validador, mínimo de funcionales)
checks:           # [{id,title,severity,category,rule,source,args,assert,fix}]
```

Perfil semilla incluido: [`springboot-generic-gcp.yaml`](springboot-generic-gcp.yaml)
— base con los checks comunes de una API Spring Boot en GKE; un perfil de equipo
lo hereda con `profile.extends: springboot-generic-gcp` y solo define sus
específicos (ver el comentario de cabecera del archivo).

## Flujo recomendado

```bash
# 1) Generar desde un release que despliega bien
python azdo_release_profile_generate.py --release-id 65385 \
    --out scm/azdo/profiles/springboot-java21-oms-gcp.yaml

# 2) Revisar checks inferidos + inference_warnings y refinar a mano

# 3) Validar releases posteriores contra el perfil (opción 57)
python azdo_release_profile_check.py --release-id 65400 \
    --profile springboot-java21-oms-gcp
```
