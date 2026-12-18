# ✅ Release Profile Check — Validación de release contra perfil YAML

> **Idea**: una funcionalidad que vaya más allá de la opción 50 (`azdo_release_diagnostic.py`):
> validar un `Release ID` contra un **template YAML del perfil de la aplicación** —
> detectar qué perfil le corresponde al release, sugerir el candidato, pedir al
> usuario que confirme el perfil, y ejecutar todas las validaciones declaradas en
> el template, informando si cumple **100%** o qué debe organizarse.

## Documentos

| Archivo | Contenido |
|---|---|
| [`01_ANALISIS.md`](01_ANALISIS.md) | Análisis de la idea, referencias de herramientas "pro" (InSpec, Checkov, kube-score, OPA) y gap vs. opción 50 |
| [`02_DISENO.md`](02_DISENO.md) | Diseño candidato: esquema del YAML de perfil, fuentes de datos, operadores, acciones de remediación, scoring y flujo |
| [`03_GENERADOR_PERFILES.md`](03_GENERADOR_PERFILES.md) | Nueva opción 56: **generador de perfiles** — analiza un Release ID y emite `profile_*.yaml` (match aprendido, checks inferidos, fix) — complemento de la 57 |
| [`profile_api_template.yaml`](profile_api_template.yaml) | Ejemplo de perfil completo (31 checks) — formato de referencia que el generador produce |

## Resumen en una línea

**Opción 57 ✅** — `azdo_release_profile_check.py` (v1.9.132): el usuario da un
Release ID → la tool recolecta el contexto completo del release (reusa los
extractores de la opción 50) → puntúa qué perfil YAML le corresponde → el usuario
confirma/selecciona el perfil → evalúa cada `check` declarado → reporta
cumplimiento % con evidencia y acciones remediales (`--fix-template` genera el
yaml aplicable vía la opción 42).

**Opción 56 ✅** — `azdo_release_profile_generate.py` (v1.9.131): genera el
`profile_*.yaml` desde un Release ID golden — insumo de la 57.
