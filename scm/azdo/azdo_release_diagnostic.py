#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
azdo_release_diagnostic.py — Release Diagnostic & Folio Generator

A partir de un `--release-id` de un pipeline CD diagnostica la coherencia
install ↔ rollback y genera el folio en formato Service Desk:

  1. Artifacts del release (Build id/number + Git source repo/commit)
  2. Build ↔ commit del PR del git source (refs/pull/N/merge → lastMergeCommit)
  3. Log del stage Validator → imagen a instalar / en producción,
     excepto-a, instrucción kubectl apply→delete, props commit en log
  4. Variables commitPropertiesRollback y RELEASE_ID/RELASE_ID
  5. commitPropertiesRollback vs último commit del folder <componente>
     en el repo de properties
  6. Mismo diagnóstico para el release de rollback (RELEASE_ID)
  7. Comparativo lado a lado → TODO EN ORDEN / REVISAR
  8. Folio copiable + exports JSON/HTML/Excel en outcome/

Solo lectura. Reutiliza los extractores probados de la opción 47 y el
fetch de logs del Validator de la opción 48.

Autor: Harold Adrian
"""

import argparse
import base64
import difflib
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote
from typing import Any, Dict, List, Optional, Tuple

# --- Directorio de salida centralizado (DEVSECOPS_OUTPUT_DIR) ---
try:
    from utils import get_output_dir
except ImportError:
    import os as _os
    from pathlib import Path as _Path

    def get_output_dir(default="."):
        env = _os.getenv("DEVSECOPS_OUTPUT_DIR")
        if env:
            p = _Path(env)
            p.mkdir(parents=True, exist_ok=True)
            return p
        p = _Path(default)
        p.mkdir(parents=True, exist_ok=True)
        return p
# -------------------------------------------------------------------

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.progress import (BarColumn, Progress, SpinnerColumn,
                               TaskProgressColumn, TextColumn)
    from rich.table import Table
    from rich import box
    RICH = True
    console = Console()
except ImportError:
    RICH = False
    console = None

try:
    import requests
except ImportError:
    requests = None

__version__ = "1.0.31"
__author__ = "Harold Adrian"

API_VERSION = "7.1"
GIT_ARTIFACT_TYPES = ("git", "github", "externalgit", "tfvc")
IMAGE_HOST_RE = re.compile(
    r"(?:gcr\.io|pkg\.dev|harbor|artifact\.coppel\.io|docker\.io"
    r"|azurecr\.io|ecr\.amazonaws\.com)[\w./-]*:[\w.-]+",
    re.IGNORECASE)


def get_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="azdo_release_diagnostic",
        description="Diagnóstico install↔rollback de un release CD y "
                    "generación de folio Service Desk.")
    p.add_argument("--release-id", type=int, required=True,
                   help="Id del release a diagnosticar")
    p.add_argument("--pat", required=True)
    p.add_argument("--org",
                   default="https://dev.azure.com/Coppel-Retail")
    p.add_argument("--project", default="Cadena_de_Suministros")
    p.add_argument("--validator-stage", default="Validator,Validador",
                   help="Stage(s) validador separados por coma — se usa "
                        "el primero que exista en el release (default: "
                        "Validator,Validador)")
    p.add_argument("--properties-repo", default="",
                   help="Hint del repo de properties (default autodetect)")
    p.add_argument("--branch", default="master",
                   help="Rama del repo properties (default: master)")
    p.add_argument("--debug", action="store_true")
    return p.parse_args()


# ═══════════════════════════════════════════════════════════════════════════════
# HTTP helpers
# ═══════════════════════════════════════════════════════════════════════════════
def make_headers(pat: str) -> Dict[str, str]:
    token = base64.b64encode(f":{pat}".encode()).decode()
    return {"Authorization": f"Basic {token}",
            "Accept": "application/json"}


def vsrm(org_url: str) -> str:
    if "vsrm.dev.azure.com" in org_url:
        return org_url
    return org_url.replace("dev.azure.com", "vsrm.dev.azure.com")


def api_get(url: str, headers: Dict, params: Dict = None,
            debug: bool = False) -> Optional[Any]:
    try:
        r = requests.get(url, headers=headers, params=params, timeout=40)
        if r.status_code >= 400 and debug:
            print(f"[DEBUG] HTTP {r.status_code} {url}\n{r.text[:300]}")
        r.raise_for_status()
        return r.json()
    except Exception as e:
        if debug:
            print(f"[DEBUG] {url}: {e}")
        return None


def api_get_text(url: str, headers: Dict,
                 debug: bool = False) -> Optional[str]:
    try:
        r = requests.get(url, headers=headers, timeout=40)
        if r.status_code >= 400 and debug:
            print(f"[DEBUG] HTTP {r.status_code} {url}")
        r.raise_for_status()
        return r.text
    except Exception as e:
        if debug:
            print(f"[DEBUG] {url}: {e}")
        return None


def _print(msg: str = "") -> None:
    if RICH and console:
        console.print(msg)
    else:
        print(re.sub(r"\[/?[a-zA-Z0-9_# =]+\]", "", str(msg)))


def strip_userinfo(url: str) -> str:
    return re.sub(r"//[^/@]+@", "//", url or "")


def _short(sha: str, n: int = 10) -> str:
    return (sha or "")[:n] or "—"


# ═══════════════════════════════════════════════════════════════════════════════
# Release / artifacts (patrones de la opción 47)
# ═══════════════════════════════════════════════════════════════════════════════
def get_release_detail(org, project, rel_id, headers,
                       debug) -> Optional[Dict]:
    url = (f"{vsrm(org)}/{quote(project, safe='')}"
           f"/_apis/release/releases/{rel_id}")
    return api_get(url, headers, {"api-version": API_VERSION,
                                  "$expand": "environments,artifacts"},
                   debug)


def extract_artifacts(rel: Dict) -> Tuple[Optional[Dict], List[Dict]]:
    """(build_art, [git_arts]) del release."""
    build_art = None
    git_arts = []
    for a in rel.get("artifacts", []) or []:
        t = (a.get("type") or "").lower()
        if t == "build" and build_art is None:
            build_art = a
        elif t in GIT_ARTIFACT_TYPES:
            git_arts.append(a)
    if build_art is None:
        arts = rel.get("artifacts", []) or []
        if arts:
            build_art = arts[0]
    return build_art, git_arts


def build_artifact_info(art: Optional[Dict]) -> Dict[str, str]:
    """Build artifact: build_id, build_number, branch (refs/pull/N/merge),
    artifact_name y ci_repo_name (repo del YAML CI — NUNCA el componente)."""
    info = {"build_id": "", "build_number": "", "branch": "",
            "artifact_name": "", "ci_repo_name": ""}
    if not art:
        return info
    ref = art.get("definitionReference", {}) or {}
    ver = ref.get("version") or {}
    info["build_id"] = str(ver.get("id", "") or "")
    info["build_number"] = ver.get("name", "") or ""
    info["artifact_name"] = (art.get("name") or art.get("alias") or "")
    info["ci_repo_name"] = (ref.get("repository") or {}).get("name", "")
    info["branch"] = (ref.get("branch") or {}).get("id", "") \
        or (ref.get("branches") or {}).get("id", "")
    return info


def git_artifact_info(art: Optional[Dict]) -> Dict[str, str]:
    """Git artifact: repo componente + commit + branch."""
    info = {"repo_id": "", "repo_name": "", "commit": "", "url": "",
            "branch": ""}
    if not art:
        return info
    ref = art.get("definitionReference", {}) or {}
    repo = ref.get("repository") or {}
    info["repo_id"] = repo.get("id", "") or ""
    info["repo_name"] = repo.get("name", "") or ""
    info["url"] = strip_userinfo(repo.get("url", "")
                                 or repo.get("remoteUrl", "") or "")
    ver = ref.get("version") or {}
    info["commit"] = ver.get("id", "") \
        or (ref.get("sourceVersion") or {}).get("id", "") or ""
    info["branch"] = (ref.get("branch") or {}).get("id", "") \
        or (ref.get("branches") or {}).get("id", "")
    return info


def is_properties_artifact(art: Dict) -> bool:
    alias = (art.get("alias") or "").lower()
    name = (art.get("name") or "").lower()
    return "properties" in alias or "properties" in name


def source_git_artifact(git_arts: List[Dict]) -> Optional[Dict]:
    for a in git_arts:
        if not is_properties_artifact(a):
            return a
    return git_arts[0] if git_arts else None


def classify_git_artifacts(git_arts: List[Dict]) -> Tuple[Dict, Dict]:
    src, props = {}, {}
    for ga in git_arts:
        gi = git_artifact_info(ga)
        if not gi["repo_name"] and not gi["commit"]:
            continue
        if "properties" in gi["repo_name"].lower():
            props = props or gi
        else:
            src = src or gi
    return src, props


def stage_env(rel: Dict, stage_name: str) -> Optional[Dict]:
    target = (stage_name or "").lower().replace(" ", "")
    for env in rel.get("environments", []) or []:
        if (env.get("name", "") or "").lower().replace(" ", "") == target:
            return env
    return None


def stage_env_any(rel: Dict,
                  stage_names: List[str]) -> Tuple[Optional[Dict], str]:
    """Primer environment que coincide con alguno de los nombres dados
    (p.ej. pipelines con stage 'Validator' vs 'Validador').
    Retorna (env, nombre_usado) o (None, primer nombre)."""
    names = [s for s in stage_names if s]
    for name in names:
        env = stage_env(rel, name)
        if env is not None:
            return env, name
    return None, (names[0] if names else "")


def stage_snapshot(rel: Dict) -> List[Tuple[str, str]]:
    return [(e.get("name", "?"), e.get("status", ""))
            for e in rel.get("environments", []) or []]


def env_variables(rel: Dict, stage_name: str) -> Dict[str, str]:
    """Variables con scope al stage (environments[].variables)."""
    env = stage_env(rel, stage_name) or {}
    out = {}
    for name, v in (env.get("variables") or {}).items():
        if isinstance(v, dict):
            out[name.upper()] = str(v.get("value", "") or "")
        else:
            out[name.upper()] = str(v)
    return out


def release_tasks(rel: Dict) -> List[Dict[str, str]]:
    """Tasks ejecutadas por stage (último intento de cada environment):
    [{stage, name, status}]."""
    out = []
    for env in rel.get("environments", []) or []:
        steps = env.get("deploySteps", []) or []
        if not steps:
            continue
        step = max(steps, key=lambda s: s.get("attempt", 0))
        for ph in step.get("releaseDeployPhases", []) or []:
            for job in ph.get("deploymentJobs", []) or []:
                for t in job.get("tasks", []) or []:
                    out.append({"stage": env.get("name", ""),
                                "name": t.get("name", "task"),
                                "status": t.get("status", "")})
    return out


def stage_tasks_snapshot(rel: Dict,
                         stages=("validator", "validador", "production")
                         ) -> List[Dict[str, Any]]:
    """Definición de las tasks de los stages dados (Validator/Validador/
    Production) desde deployPhasesSnapshot.workflowTasks — incluye
    inputs/script."""
    out = []
    wanted = {s.lower() for s in stages}
    for env in rel.get("environments", []) or []:
        en = (env.get("name", "") or "").lower().replace(" ", "")
        if en not in wanted:
            continue
        for ph in env.get("deployPhasesSnapshot", []) or []:
            for wt in ph.get("workflowTasks", []) or []:
                inputs = wt.get("inputs") or {}
                script = (inputs.get("script") or "")
                out.append({
                    "stage": env.get("name", ""),
                    "name": wt.get("name", "") or wt.get("taskId", ""),
                    "version": str(wt.get("version", "")),
                    "enabled": wt.get("enabled", True),
                    "script": script,
                    "inputs": inputs})
    return out


def release_variables(rel: Dict) -> Dict[str, str]:
    out = {}
    for name, v in (rel.get("variables") or {}).items():
        if isinstance(v, dict):
            out[name.upper()] = str(v.get("value", "") or "")
        else:
            out[name.upper()] = str(v)
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# PR / repos / properties (patrones de la opción 47)
# ═══════════════════════════════════════════════════════════════════════════════
def pr_id_from_build_branch(branch_ref: str) -> Optional[int]:
    m = re.match(r"refs/pull/(\d+)/(merge|head)", branch_ref or "")
    return int(m.group(1)) if m else None


def get_pull_request(org, project, repo_id, pr_id, headers,
                     debug) -> Optional[Dict]:
    url = (f"{org}/{quote(project, safe='')}/_apis/git/repositories/"
           f"{quote(repo_id, safe='')}/pullrequests/{pr_id}")
    return api_get(url, headers, {"api-version": API_VERSION}, debug)


def pr_definitive_commit(pr: Optional[Dict]) -> str:
    if not pr:
        return ""
    return (pr.get("lastMergeCommit") or {}).get("commitId", "") or ""


def find_pr_for_commit(org, project, repo_id, commit, headers, debug,
                       target_branch: str = "master",
                       top: int = 200) -> Optional[Dict]:
    """Fallback: scan de PRs completados del repo filtrados por rama
    destino; el PR cuyo lastMergeCommit == commit."""
    if not commit:
        return None
    url = (f"{org}/{quote(project, safe='')}/_apis/git/repositories/"
           f"{quote(repo_id, safe='')}/pullrequests")
    params = {"api-version": API_VERSION,
              "searchCriteria.status": "completed",
              "searchCriteria.targetRefName":
                  f"refs/heads/{target_branch}",
              "$top": top}
    for page in range(5):
        params["$skip"] = page * top
        data = api_get(url, headers, params, debug)
        values = (data or {}).get("value", []) or []
        for pr in values:
            c = pr_definitive_commit(pr)
            if c and c.lower() == commit.lower():
                return pr
        if len(values) < top:
            break
    return None


def list_master_prs(org, project, repo_id, headers, debug,
                    branch: str = "master", top: int = 50) -> List[Dict]:
    """PRs completados hacia `branch` del repo (más recientes primero)."""
    url = (f"{org}/{quote(project, safe='')}/_apis/git/repositories/"
           f"{quote(repo_id, safe='')}/pullrequests")
    data = api_get(url, headers, {
        "api-version": API_VERSION,
        "searchCriteria.status": "completed",
        "searchCriteria.targetRefName": f"refs/heads/{branch}",
        "$top": top}, debug)
    return (data or {}).get("value", []) if data else []


def get_repositories(org, project, headers, debug) -> List[Dict]:
    url = f"{org}/{quote(project, safe='')}/_apis/git/repositories"
    data = api_get(url, headers, {"api-version": API_VERSION}, debug)
    return (data or {}).get("value", []) if data else []


def find_properties_repo(repos: List[Dict], hint: str) -> Optional[Dict]:
    if hint:
        for r in repos:
            if r.get("name", "").lower() == hint.lower():
                return r
        for r in repos:
            if hint.lower() in r.get("name", "").lower():
                return r
    for r in repos:
        if "properties" in r.get("name", "").lower():
            return r
    return None


def folder_commits(org, project, repo_id, path, branch, headers,
                   debug, top: int = 100) -> List[Dict]:
    """Commits que tocaron el folder `path` en `branch` (más reciente
    primero)."""
    url = (f"{org}/{quote(project, safe='')}/_apis/git/repositories/"
           f"{quote(repo_id, safe='')}/commits")
    data = api_get(url, headers, {
        "api-version": API_VERSION,
        "searchCriteria.itemPath": path,
        "searchCriteria.itemVersion.version": branch,
        "searchCriteria.itemVersion.versionType": "branch",
        "$top": top}, debug)
    return (data or {}).get("value", []) if data else []


def _parse_iso(s: str) -> Optional[Any]:
    from datetime import datetime
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def commit_matching_date(commits: List[Dict],
                         date_iso: str) -> Optional[Dict]:
    """Último commit del folder en o antes de la fecha dada (fecha del
    release de rollback). Si ninguno es anterior → el más antiguo."""
    if not commits:
        return None
    target = _parse_iso(date_iso)
    if not target:
        return commits[0]
    best, best_d = None, None
    for c in commits:
        d = _parse_iso((c.get("author") or {}).get("date", "")
                       or (c.get("committer") or {}).get("date", ""))
        if d and d <= target and (best_d is None or d > best_d):
            best, best_d = c, d
    return best or commits[-1]


def relase_id_matches_rollback(value: str, rollback_name: str,
                               rollback_id) -> bool:
    v = (value or "").strip()
    if not v:
        return False
    rid = str(rollback_id or "")
    return (v == rid or v.lstrip("0") == rid.lstrip("0")
            or v.lower() == (rollback_name or "").lower())


# ── Resolución del repo fuente (cadena de la opción 47) ──
def get_build(org, project, build_id, headers, debug) -> Optional[Dict]:
    url = (f"{org}/{quote(project, safe='')}/_apis/build/builds/"
           f"{build_id}")
    return api_get(url, headers, {"api-version": API_VERSION}, debug)


def build_source_entries(build: Optional[Dict]) -> List[Dict[str, str]]:
    """build.sourceRepositories → {alias, repo_id, repo_name, url,
    commit, branch}."""
    out = []
    for sr in (build or {}).get("sourceRepositories", []) or []:
        repo = sr.get("repository") or {}
        out.append({
            "alias": (sr.get("alias") or repo.get("alias") or "").lower(),
            "repo_id": repo.get("id", "") or "",
            "repo_name": repo.get("name", "") or "",
            "url": strip_userinfo(repo.get("url", "")
                                  or repo.get("remoteUrl", "") or ""),
            "commit": sr.get("sourceVersion", "") or "",
            "branch": (sr.get("sourceBranch") or sr.get("ref")
                       or sr.get("refName") or ""),
        })
    return out


def clean_component_name(name: str) -> str:
    """artifact.name suele ser '_repo-xxx-CI': limpia '_' y -CI/-CD."""
    n = (name or "").strip().lstrip("_")
    n = re.sub(r"-CI$|-CD$", "", n, flags=re.IGNORECASE)
    return n or (name or "")


def repo_prefix_candidates(name: str) -> List[str]:
    parts = [p for p in (name or "").split("-") if p]
    return ["-".join(parts[:i]) for i in range(len(parts), 0, -1)]


def resolve_repo_by_prefix(cleaned: str, repos_by_name: Dict) \
        -> Optional[Dict]:
    for cand in repo_prefix_candidates(cleaned):
        hit = repos_by_name.get(cand.lower())
        if hit:
            return hit
    return None


def find_source_entry(entries: List[Dict], artifact_name: str,
                      exclude: str = "") -> Optional[Dict]:
    """Repo fuente del componente en sourceRepositories del build."""
    pool = [e for e in entries
            if e["repo_name"].lower() != (exclude or "").lower()]
    for e in pool:
        if e["repo_name"].lower() == (artifact_name or "").lower():
            return e
    for e in pool:
        if e["alias"] in ("sources", "source"):
            return e
    cleaned = clean_component_name(artifact_name)
    if cleaned:
        for cand in repo_prefix_candidates(cleaned):
            for e in pool:
                if e["repo_name"].lower() == cand.lower():
                    return e
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# Log del stage Validator (patrón de la opción 48) + parsers nuevos
# ═══════════════════════════════════════════════════════════════════════════════
def validator_log_texts(rel: Dict, validator_env: Optional[Dict],
                        headers, debug) -> Tuple[List[Tuple[str, str]],
                                                 List[str]]:
    """[(task_name, log_text)] de todas las tareas del último intento
    del stage Validator; solo si existe y fue ejecutado."""
    if not validator_env:
        return [], []
    steps = validator_env.get("deploySteps", []) or []
    if not steps:
        return [], []
    step = max(steps, key=lambda s: s.get("attempt", 0))
    tasks = []
    for ph in step.get("releaseDeployPhases", []) or []:
        for job in ph.get("deploymentJobs", []) or []:
            for t in job.get("tasks", []) or []:
                if t.get("status") in ("skipped", "pending"):
                    continue
                if t.get("logUrl"):
                    tasks.append((t.get("name", "task"), t["logUrl"]))
    texts, errors = [], []
    for name, url in tasks:
        text = api_get_text(url, headers, debug)
        if text is None:
            errors.append(name)
        else:
            texts.append((name, text))
    return texts, errors


def extract_images_from_log(text: str,
                            fallback: bool = True) -> Dict[str, str]:
    """{install_image, prod_image} del texto de un log.
    Patrones: 'image actual/nueva', 'IMAGE_ACTUAL/NUEVA=',
    líneas 'set image'/'kubectl apply' con host de registry conocido."""
    out = {"install_image": "", "prod_image": ""}
    if not text:
        return out
    new_pats = [
        r"image\s+nueva\s*[:=]\s*(\S+)",
        r"image_nueva\s*[:=]\s*(\S+)",
        r"new.?image\s*[:=]\s*(\S+)",
        r"imagen\s+nueva\s*[:=]\s*(\S+)",
        r"set\s+image\s+.*?=(\S+:\S+)",
    ]
    old_pats = [
        r"image\s+actual\s*[:=]\s*(\S+)",
        r"image_actual\s*[:=]\s*(\S+)",
        r"current.?image\s*[:=]\s*(\S+)",
        r"old.?image\s*[:=]\s*(\S+)",
        r"imagen\s+actual\s*[:=]\s*(\S+)",
        r"image\s+in\s+production\s*[:=]\s*(\S+)",
        r"production.?image\s*[:=]\s*(\S+)",
    ]
    for pat in new_pats:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            out["install_image"] = m.group(1).strip()
            break
    for pat in old_pats:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            out["prod_image"] = m.group(1).strip()
            break
    # fallback: primeras imágenes del registry en el log
    if fallback and not out["install_image"]:
        hosts = IMAGE_HOST_RE.findall(text)
        if hosts:
            out["install_image"] = hosts[0]
            if len(hosts) > 1 and not out["prod_image"]:
                out["prod_image"] = hosts[-1] if hosts[-1] != hosts[0] \
                    else ""
    return out


def extract_excepto(text: str) -> str:
    """'excepto a: X' del log; N/A si no aparece."""
    if not text:
        return "N/A"
    m = re.search(r"excepto\s*a\s*[:=]?\s*(.+)", text, re.IGNORECASE)
    return m.group(1).strip() if m else "N/A"


def detect_kubectl_apply(text: str) -> bool:
    """El log muestra un apply/deploy de manifiesto → instrucción
    'apply por delete'."""
    if not text:
        return False
    return bool(re.search(
        r"kubectl\s+(apply|create|replace|patch)\b"
        r"|kubectl-apply"
        r"|k8.?manifest|show.?manifest",
        text, re.IGNORECASE))


def extract_props_commit_from_log(text: str) -> str:
    """commitPropertiesRollback impreso en el log
    ('##vso[task.setvariable variable=commitPropertiesRollback]sha' o
    'commitPropertiesRollback=<sha>')."""
    if not text:
        return ""
    m = re.search(
        r"task\.setvariable\s+variable=commitPropertiesRollback\]?"
        r"\s*([0-9a-f]{7,40})",
        text, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"commitPropertiesRollback\s*[:=]\s*([0-9a-f]{7,40})",
                  text, re.IGNORECASE)
    return m.group(1) if m else ""


def aggregate_validator(texts: List[Tuple[str, str]]) -> Dict[str, Any]:
    """Une los parsers sobre TODOS los logs del Validator."""
    out = {"install_image": "", "prod_image": "", "excepto": "N/A",
           "kubectl_apply": False, "props_commit_log": ""}
    # pasada 1: solo patrones explícitos (Imagen nueva/actual) — evita que
    # un task de manifest con la imagen actual gane el fallback primero
    for _, text in texts:
        img = extract_images_from_log(text, fallback=False)
        out["install_image"] = out["install_image"] \
            or img["install_image"]
        out["prod_image"] = out["prod_image"] or img["prod_image"]
    # pasada 2: fallback por hosts + resto de parsers
    for _, text in texts:
        img = extract_images_from_log(text)
        out["install_image"] = out["install_image"] \
            or img["install_image"]
        out["prod_image"] = out["prod_image"] or img["prod_image"]
        if out["excepto"] == "N/A":
            out["excepto"] = extract_excepto(text)
        out["kubectl_apply"] = out["kubectl_apply"] \
            or detect_kubectl_apply(text)
        out["props_commit_log"] = out["props_commit_log"] \
            or extract_props_commit_from_log(text)
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# Diagnóstico de UN release (install o rollback)
# ═══════════════════════════════════════════════════════════════════════════════
def diagnose_release(org: str, project: str, rel: Dict, headers,
                     args, props_repo: Optional[Dict],
                     repos: List[Dict],
                     props_by_date: bool = False) -> Dict[str, Any]:
    """Extrae TODA la info diagnóstica de un release.
    `props_by_date=True` (rollback): el commit del folder properties es
    el vigente a la fecha del release — lo que realmente aplicaría."""
    detail = get_release_detail(org, project, rel.get("id"), headers,
                                args.debug) or rel
    build_art, git_arts = extract_artifacts(detail)
    bi = build_artifact_info(build_art)
    src_art, _ = classify_git_artifacts(git_arts)
    if not src_art:
        src_gi = git_artifact_info(source_git_artifact(git_arts))
    else:
        src_gi = src_art

    # ── Resolución del repo fuente (cadena de la opción 47): si el Git
    # source artifact no trae repo, se resuelve via build.sourceRepositories
    # → prefijo del artifact.name contra los repos del proyecto ──
    repos_by_name = {r.get("name", "").lower(): r for r in repos}
    if not src_gi["repo_name"] and bi["build_id"]:
        build = get_build(org, project, bi["build_id"], headers,
                          args.debug)
        entries = build_source_entries(build)
        source_e = find_source_entry(entries, bi["artifact_name"],
                                     exclude=bi["ci_repo_name"]) or {}
        if source_e.get("repo_name"):
            src_gi["repo_id"] = source_e["repo_id"]
            src_gi["repo_name"] = source_e["repo_name"]
            src_gi["url"] = source_e["url"]
            if not src_gi["commit"]:
                src_gi["commit"] = source_e["commit"]
    if not src_gi["repo_name"]:
        cleaned = clean_component_name(bi["artifact_name"])
        hit = resolve_repo_by_prefix(cleaned, repos_by_name)
        if hit and (hit.get("name", "").lower()
                    != bi["ci_repo_name"].lower()):
            src_gi["repo_id"] = hit.get("id", "") or ""
            src_gi["repo_name"] = hit.get("name", "") or ""
            src_gi["url"] = strip_userinfo(
                hit.get("remoteUrl", "") or hit.get("webUrl", ""))
    component = src_gi["repo_name"] \
        or clean_component_name(bi["artifact_name"]) or "component"
    vars_ = release_variables(detail)

    out: Dict[str, Any] = {
        "release_id": detail.get("id"), "release_name": detail.get("name",
                                                                 ""),
        "component": component,
        "build_id": bi["build_id"], "build_number": bi["build_number"],
        "git_commit": src_gi["commit"], "git_branch": src_gi["branch"],
        "repo_url": src_gi["url"],
        "props_artifact_commit": git_artifact_info(
            next((a for a in git_arts if is_properties_artifact(a)),
                 None))["commit"],
        "props_art": git_artifact_info(
            next((a for a in git_arts if is_properties_artifact(a)),
                 None)),
        "props_commit_var": vars_.get("COMMITPROPERTIESROLLBACK", ""),
        "relase_id_var": vars_.get("RELEASE_ID")
        or vars_.get("RELASE_ID") or "",
        "variables": vars_,
        "variables_prod": env_variables(detail, "Production"),
        "tasks": release_tasks(detail),
        "stage_tasks": stage_tasks_snapshot(detail),
        "url": f"{org}/{quote(project, safe='')}/_releaseProgress"
               f"?_a=release-pipeline-progress&releaseId="
               f"{detail.get('id')}",
        "stages": stage_snapshot(detail),
    }

    # ── Build ↔ PR del git source ──
    pr_id = pr_id_from_build_branch(bi["branch"])
    pr = None
    if pr_id and src_gi["repo_id"]:
        pr = get_pull_request(org, project, src_gi["repo_id"], pr_id,
                              headers, args.debug)
    if pr is None and src_gi["commit"] and src_gi["repo_id"]:
        pr = find_pr_for_commit(org, project, src_gi["repo_id"],
                                src_gi["commit"], headers, args.debug,
                                target_branch=args.branch)
    out["pr"] = pr
    out["pr_url"] = (
        f"{org}/{quote(project, safe='')}/_git/"
        f"{src_gi['repo_name']}/pullrequest/"
        f"{pr.get('pullRequestId')}") if pr else ""
    out["pr_commit"] = pr_definitive_commit(pr)
    out["pr_matches"] = bool(out["pr_commit"]
                             and out["pr_commit"].lower()
                             == (src_gi["commit"] or "").lower())

    # ── listado de PRs a master del repo (elegido = el del git commit) ──
    out["prs_list"] = []
    if src_gi["repo_id"]:
        for p in list_master_prs(org, project, src_gi["repo_id"],
                                 headers, args.debug,
                                 branch=args.branch, top=15):
            cid = pr_definitive_commit(p)
            out["prs_list"].append({
                "id": p.get("pullRequestId"),
                "title": (p.get("title") or "")[:70],
                "author": ((p.get("createdBy") or {})
                           .get("displayName", "")),
                "date": (p.get("closedDate") or "")[:19],
                "commit": cid,
                "url": (f"{org}/{quote(project, safe='')}/_git/"
                        f"{src_gi['repo_name']}/pullrequest/"
                        f"{p.get('pullRequestId')}"),
                "picked": bool(cid and src_gi["commit"]
                               and cid.lower()
                               == src_gi["commit"].lower())})

    # ── Log del Validator (o 'Validador' — depende del pipeline) ──
    vnames = [s.strip() for s in (args.validator_stage or "")
              .split(",") if s.strip()]
    venv, vname = stage_env_any(detail, vnames)
    out["validator_stage"] = vname
    texts, log_errors = validator_log_texts(detail, venv, headers,
                                            args.debug)
    vinfo = aggregate_validator(texts)
    out["validator_ran"] = bool(texts)
    out["validator_errors"] = log_errors
    out.update(vinfo)

    # ── Properties repo: folder <componente> ──
    # Fuente de verdad: el artifact PROPERTIES del propio release
    # (repo + rama configurados en el CD + commit desplegado), no el
    # repo autodetectado ni la rama por defecto.
    out["props_folder_commit"] = ""
    out["props_folder_path"] = component
    out["created_on"] = detail.get("createdOn", "")
    pa = out["props_art"]
    props_repo_id = pa["repo_id"] or (props_repo or {}).get("id", "")
    props_branch = (pa["branch"].rsplit("/", 1)[-1]
                    or args.branch)
    props_repo_name = (pa["repo_name"]
                       or (props_repo or {}).get("name", ""))
    out["props_repo_name"] = props_repo_name
    out["props_branch"] = props_branch
    if props_repo_id:
        fcs = folder_commits(org, project, props_repo_id,
                             f"/{component}", props_branch, headers,
                             args.debug)
        # el elegido: install → último commit del folder (lo que el
        # deploy checkout hoy); rollback → el vigente a su fecha.
        fpick = (commit_matching_date(fcs, out["created_on"])
                 if props_by_date else (fcs[0] if fcs else None))
        if fpick:
            out["props_folder_commit"] = fpick.get("commitId", "")
        commits, pick, label = fcs, fpick, f"/{component}"
        out["props_list_path"] = label
        out["props_list"] = [{
            "commitId": c.get("commitId", ""),
            "author": (c.get("author") or {}).get("name", "")
            or (c.get("committer") or {}).get("name", ""),
            "date": ((c.get("author") or {}).get("date", "")
                     or (c.get("committer") or {}).get("date", ""))[:19],
            "picked": bool(pick and c.get("commitId")
                           == pick.get("commitId"))}
            for c in commits[:15]]
        # si el commit elegido (del artifact) no está en el top-15 del
        # folder, se agrega una fila propia al inicio
        if pick and not any(c["picked"] for c in out["props_list"]):
            out["props_list"].insert(0, {
                "commitId": pick.get("commitId", ""),
                "author": "(commit del artifact)",
                "date": "",
                "picked": True})
    else:
        out["props_list"], out["props_list_path"] = [], ""
    # props_commit efectivo: variable → log → folder
    out["props_commit"] = (out["props_commit_var"]
                           or out["props_commit_log"]
                           or out["props_folder_commit"])
    out["props_match"] = bool(
        out["props_commit_var"] and out["props_folder_commit"]
        and out["props_commit_var"].lower()
        == out["props_folder_commit"].lower())
    out["props_evaluable"] = bool(out["props_commit_var"]
                                  and out["props_folder_commit"])
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# Comparativo y folio
# ═══════════════════════════════════════════════════════════════════════════════
def _ambos(a: str, b: str) -> Tuple[str, str]:
    """Si el valor es igual en install y rollback → 'AMBOS: v' / '—';
    si difiere → (a, b)."""
    a, b = a or "—", b or "—"
    return (f"AMBOS: {a}", "—") if a == b else (a, b)


def build_checks(install: Dict[str, Any],
                 rollback: Optional[Dict[str, Any]]) -> List[Dict]:
    """Checks de coherencia install↔rollback."""
    checks = []
    rb = rollback or {}
    checks.append({
        "check": "Release",
        "install": _ambos(
            f"{install['release_name']} (id {install['release_id']})",
            f"{rb.get('release_name', '—')} (id "
            f"{rb.get('release_id', '—')})")[0],
        "rollback": _ambos(
            f"{install['release_name']} (id {install['release_id']})",
            f"{rb.get('release_name', '—')} (id "
            f"{rb.get('release_id', '—')})")[1],
        "ok": None,
        "detail": "release name + id"})
    checks.append({
        "check": "Artifact Build",
        "install": _ambos(
            f"{install['build_number']} (id {install['build_id']})",
            f"{rb.get('build_number', '—')} (id "
            f"{rb.get('build_id', '—')})")[0],
        "rollback": _ambos(
            f"{install['build_number']} (id {install['build_id']})",
            f"{rb.get('build_number', '—')} (id "
            f"{rb.get('build_id', '—')})")[1],
        "ok": None,
        "detail": "build number + id del artifact"})
    pr_i, pr_r = _ambos(_short(install["pr_commit"]),
                        _short(rb.get("pr_commit", "")))
    checks.append({
        "check": "Artifact Git Source commit del PR",
        "install": pr_i,
        "rollback": pr_r,
        "ok": install["pr_matches"] if install["pr_commit"]
        else None,
        "detail": (f"install PR #{install['pr'].get('pullRequestId')}"
                   if install.get("pr") else "install: PR no encontrado")
        + (" | "
           + (f"rollback PR #{(rollback or {}).get('pr', {}).get('pullRequestId')}"
              if rollback and rollback.get("pr")
              else ("rollback: PR no encontrado" if rollback else "")))})
    props_ok = None
    props_detail = f"folder /{install['props_folder_path']}"
    if install["props_evaluable"]:
        props_ok = install["props_match"]
    elif not install["props_commit_var"]:
        props_detail += " — variable commitPropertiesRollback vacía"
    else:
        props_detail += " — folder sin commits (¿nombre incorrecto?)"
    checks.append({
        "check": "commitPropertiesRollback == folder properties",
        "install": _ambos(_short(install["props_commit_var"]),
                          _short(rb.get("props_commit_var", "")))[0],
        "rollback": _ambos(_short(install["props_commit_var"]),
                           _short(rb.get("props_commit_var", "")))[1],
        "ok": props_ok,
        "detail": props_detail})
    # contraste del log del Validator (task 'Obtener commit Properties')
    # vs el último commit del folder — lo que el Validator registró
    log_i, log_r = _ambos(_short(install.get("props_commit_log", "")),
                          _short(rb.get("props_commit_log", "")))
    log_ok = None
    if install.get("props_commit_log") and install["props_folder_commit"]:
        log_ok = (install["props_commit_log"].lower()
                  == install["props_folder_commit"].lower())
    checks.append({
        "check": "commit properties (log Validator) == folder",
        "install": log_i,
        "rollback": log_r,
        "ok": log_ok,
        "detail": "commit que el Validator registró vs último del "
                  "folder"})
    rid_ok = None
    if install["relase_id_var"] and rollback:
        rid_ok = relase_id_matches_rollback(
            install["relase_id_var"], rollback["release_name"],
            rollback["release_id"])
    checks.append({
        "check": "RELEASE_ID → apunta al rollback",
        "install": install["relase_id_var"] or "—",
        "rollback": str((rollback or {}).get("release_id", "—")),
        "ok": rid_ok, "detail": "variable vs release rollback"})
    img_ok = None
    img_detail = f"prod: {install['prod_image'] or '—'}"
    if install["install_image"] and install["prod_image"]:
        if install["install_image"] != install["prod_image"]:
            img_ok = True
        else:
            img_detail += " (misma imagen en install y prod)"
    elif install["install_image"]:
        img_detail += " — imagen de producción no detectada en el log"
    checks.append({
        "check": "Imagen install ≠ producción (cambio real)",
        "install": _ambos(install["install_image"],
                          rb.get("install_image", ""))[0],
        "rollback": _ambos(install["install_image"],
                           rb.get("install_image", ""))[1],
        "ok": img_ok,
        "detail": img_detail})
    return checks


def verdict(checks: List[Dict]) -> Tuple[bool, int]:
    """(todo_ok, n_fallados) — solo cuenta checks evaluables."""
    fails = [c for c in checks if c["ok"] is False]
    return (len(fails) == 0, len(fails))


def build_folio(install: Dict[str, Any],
                rollback: Optional[Dict[str, Any]]) -> str:
    """Bloque de texto del folio Service Desk (formato literal)."""
    lines = [
        f"Componente: {install['component']}",
        f"* Release: {install['release_name']}",
        f"* URL Release: {install['url']}",
        f"* Commit: {install['git_commit']}",
        f"* Version Build: {install['build_number']}",
        f"* Commit properties deploy: {install['props_commit']}",
        f"* Folio PR master : {install.get('pr_url') or 'N/A'}",
        f"Excepto a: {install['excepto']}",
        "Rollback:",
    ]
    if rollback:
        rb_comp = rollback["component"]
        note = ""
        lines += [
            f"Componente: {rb_comp}{note}",
            f"• Release Rollback {rollback['release_name']}",
            f"• URL Release Rollback: {rollback['url']}",
            f"• Commit Rollback Release: {rollback['git_commit']}",
            f"• Version Build: {rollback['build_number']}",
            f"• Commit properties Rollback : "
            f"{rollback['props_commit']}",
            f"• Folio PR master : {rollback.get('pr_url') or 'N/A'}",
        ]
    else:
        lines += [
            "Componente: N/A (estrategia release 0 primera vez que "
            "se instala)",
            "• Release Rollback N/A",
            "• URL Release Rollback: N/A",
            "• Commit Rollback Release: N/A",
            "• Version Build: N/A",
            "• Commit properties Rollback : N/A",
            "• Folio PR master : N/A",
        ]
    if install.get("kubectl_apply"):
        lines.append("Actualizar kubectl apply se cambia el comando "
                     "apply por delete y hacer el deploy")
    return "\n".join(lines)


def _task_cell_full(t: Optional[Dict]) -> str:
    """Contenido completo de la task para export (sin truncar)."""
    if not t:
        return "—"
    script = (t.get("script") or "").strip()
    if not script:
        script = json.dumps(t.get("inputs") or {}, sort_keys=True)
    return f"v{t['version']} | {script}"


def export_task_rows(install: Dict[str, Any],
                     rollback: Optional[Dict[str, Any]]) -> List[Dict]:
    """Filas de export del comparativo de tasks — contenido COMPLETO
    (en archivos sí se imprime, también de las iguales)."""
    ti = {(t["stage"], t["name"]): t
          for t in install.get("stage_tasks") or []}
    tr = {(t["stage"], t["name"]): t
          for t in (rollback or {}).get("stage_tasks") or []}
    rows = []
    for st, name in sorted(set(ti) | set(tr)):
        a, b = ti.get((st, name)), tr.get((st, name))
        same = _task_signature(a) == _task_signature(b)
        rows.append({"check": f"Task {st} / {name}",
                     "install": _task_cell_full(a),
                     "rollback": _task_cell_full(b),
                     "resultado": "IGUAL" if same else "DIFIERE",
                     "detalle": ""})
    return rows


def export_check_rows(checks: List[Dict]) -> List[Dict]:
    return [{"check": c["check"], "install": c["install"],
             "rollback": c["rollback"],
             "resultado": ("OK" if c["ok"] else
                           ("REVISAR" if c["ok"] is False else "N/A")),
             "detalle": c["detail"]} for c in checks]


def print_compare(install: Dict[str, Any],
                  rollback: Optional[Dict[str, Any]],
                  checks: List[Dict]) -> None:
    _print("\n[bold]═══ Comparativo Install ↔ Rollback ═══[/]")
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("CHECK", "INSTALL", "ROLLBACK", "RESULTADO",
                    "DETALLE"):
            t.add_column(col, overflow="fold")
        for c in checks:
            mark = ("[green]✔[/]" if c["ok"] else
                    ("[red]✘[/]" if c["ok"] is False else "[dim]—[/]"))
            t.add_row(c["check"], str(c["install"]), str(c["rollback"]),
                      mark, c["detail"])
        console.print(t)
    else:
        for c in checks:
            mark = "✔" if c["ok"] else ("✘" if c["ok"] is False else "—")
            print(f"  {c['check']} | {c['install']} | {c['rollback']} "
                  f"| {mark} | {c['detail']}")


def print_props_commits(install: Dict[str, Any],
                        rollback: Optional[Dict[str, Any]]) -> None:
    """Listado de commits del folder /<componente> en repo properties,
    fusionado por commitId: el mismo commit en install y rollback →
    una sola fila con LADO=AMBOS."""
    repo_lbl = ""
    if install.get("props_repo_name"):
        repo_lbl = (f" — {install['props_repo_name']}"
                    f"@{install.get('props_branch', '')}")
    _print(f"\n[bold]═══ Listado Properties de componente"
           f"{repo_lbl} ═══[/]")

    # merge por commitId: {cid: {commit, author, date, lado, picked_lados}}
    merged: Dict[str, Dict] = {}
    order: List[str] = []
    for tag, r in (("INSTALL", install), ("ROLLBACK", rollback)):
        if not r:
            continue
        path = r.get("props_list_path") \
            or f"/{r['props_folder_path']}"
        log_c = (r.get("props_commit_log")
                 or r.get("props_commit_var") or "").lower()
        for c in r.get("props_list") or []:
            cid = c["commitId"]
            if cid not in merged:
                merged[cid] = {"commitId": cid, "path": path,
                               "author": c["author"], "date": c["date"],
                               "lados": [], "picked": [],
                               "elegido": []}
                order.append(cid)
            merged[cid]["lados"].append(tag)
            if c["picked"]:
                merged[cid]["picked"].append(tag)
            if cid and cid.lower() == log_c:
                merged[cid]["elegido"].append(tag)

    rows = []
    for cid in order:
        m = merged[cid]
        lado = "AMBOS" if len(set(m["lados"])) > 1 else m["lados"][0]
        real = ("◀ AMBOS" if len(set(m["picked"])) > 1
                else (f"◀ {m['picked'][0]}" if m["picked"] else ""))
        elegido = ("◀ AMBOS" if len(set(m["elegido"])) > 1
                   else (f"◀ {m['elegido'][0]}" if m["elegido"] else ""))
        rows.append({**m, "lado": lado, "elegido": elegido,
                     "real": real,
                     "picked": bool(m["picked"] or m["elegido"])})

    if not rows and not (install.get("props_list")
                         or (rollback or {}).get("props_list")):
        rows = []

    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("LADO", "PATH", "COMMIT", "USUARIO", "FECHA",
                    "ELEGIDO", "REAL"):
            t.add_column(col, overflow="fold")
        for tag, r in (("INSTALL", install), ("ROLLBACK", rollback)):
            if r and not (r.get("props_list") or []):
                t.add_row(tag, r.get("props_list_path") or
                          f"/{r['props_folder_path']}",
                          "—", "—", "—", "[dim]sin commits[/]", "")
        for c in rows:
            if c["picked"]:
                t.add_row(f"[bold]{c['lado']}[/]", f"[bold]{c['path']}[/]",
                          f"[bold green]{c['commitId']}[/]",
                          f"[bold green]{c['author']}[/]",
                          f"[bold green]{c['date']}[/]",
                          f"[yellow]{c['elegido']}[/]",
                          f"[green]{c['real']}[/]")
            else:
                t.add_row(f"[dim]{c['lado']}[/]", c["path"],
                          f"[dim]{c['commitId']}[/]",
                          f"[dim]{c['author']}[/]", f"[dim]{c['date']}[/]",
                          "", "")
        console.print(t)
    else:
        for c in rows:
            marks = (f"  {c['elegido']}" if c["elegido"] else "") \
                    + (f"  {c['real']}" if c["real"] else "")
            print(f"  [{c['lado']}] {c['path']} "
                  f"{c['commitId']} {c['author']} {c['date']}{marks}")


def print_vars_compare(install: Dict[str, Any],
                       rollback: Optional[Dict[str, Any]]) -> None:
    """Variables del release: comparativo install↔rollback con AMBOS."""
    _print("\n[bold]═══ Comparativo Variables "
           "Install ↔ Rollback ═══[/]")
    scopes = [("Release", install.get("variables") or {},
               (rollback or {}).get("variables") or {}),
              ("Production", install.get("variables_prod") or {},
               (rollback or {}).get("variables_prod") or {})]
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("SCOPE", "VARIABLE", "INSTALL", "ROLLBACK"):
            t.add_column(col, overflow="fold")
        for scope, vi, vr in scopes:
            for k in sorted(set(vi) | set(vr)):
                a, b = _ambos(vi.get(k, "—"), vr.get(k, "—"))
                diff = a != b and not a.startswith("AMBOS")
                t.add_row(scope,
                          k if not diff else f"[bold]{k}[/]",
                          a if not diff else f"[yellow]{a}[/]",
                          b if not diff else f"[yellow]{b}[/]")
        console.print(t)
    else:
        for scope, vi, vr in scopes:
            for k in sorted(set(vi) | set(vr)):
                a, b = _ambos(vi.get(k, "—"), vr.get(k, "—"))
                print(f"  [{scope}] {k} | {a} | {b}")


def _task_cell(t: Optional[Dict]) -> str:
    """Celda con contenido de la task: version + script/inputs
    (completo, sin truncar)."""
    if not t:
        return "—"
    script = " ".join((t.get("script") or "").split())
    if not script:
        script = json.dumps(t.get("inputs") or {}, sort_keys=True)
    return f"v{t['version']} | {script}"


def _diff_spans(a: str, b: str):
    """Char-diff: ([(text,es_diff)] de a, [(text,es_diff)] de b)."""
    sm = difflib.SequenceMatcher(None, a, b)
    sa, sb = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        sa.append((a[i1:i2], tag != "equal"))
        sb.append((b[j1:j2], tag != "equal"))
    return sa, sb


def _rich_diff(a: str, b: str) -> Tuple[str, str]:
    """Markup Rich: partes iguales normales, dif en rojo."""
    try:
        from rich.markup import escape as resc
    except ImportError:
        resc = lambda s: s
    sa, sb = _diff_spans(a, b)

    def fmt(spans):
        return "".join(f"[red]{resc(t)}[/]" if d
                       else f"[yellow]{resc(t)}[/]"
                       for t, d in spans)
    return fmt(sa), fmt(sb)


def _html_diff(a: str, b: str) -> Tuple[str, str]:
    """HTML: partes iguales normales, dif en <span class='bad'>."""
    from html import escape as hesc
    sa, sb = _diff_spans(a, b)

    def fmt(spans):
        return "".join(
            f'<span class="bad">{hesc(t)}</span>' if d
            else f'<span class="diff">{hesc(t)}</span>'
            for t, d in spans)
    return fmt(sa), fmt(sb)


def _task_signature(t: Optional[Dict]) -> Tuple[str, str]:
    if not t:
        return ("", "")
    return (t.get("version", ""),
            json.dumps(t.get("inputs") or {}, sort_keys=True))


def print_tasks_compare(install: Dict[str, Any],
                        rollback: Optional[Dict[str, Any]]) -> None:
    """Tasks de Validator y Production: comparativo de contenido
    (versión + inputs/script) install↔rollback."""
    _print("\n[bold]═══ Comparativo Tasks "
           "Install ↔ Rollback ═══[/]")
    ti = {(t["stage"], t["name"]): t
          for t in install.get("stage_tasks") or []}
    tr = {(t["stage"], t["name"]): t
          for t in (rollback or {}).get("stage_tasks") or []}
    keys = sorted(set(ti) | set(tr))
    if not keys:
        _print("[dim]Sin tasks de Validator/Production en el "
               "snapshot.[/]")
        return
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("STAGE", "TASK", "INSTALL", "ROLLBACK", "ESTADO"):
            t.add_column(col, overflow="fold")
        for st, name in keys:
            a, b = ti.get((st, name)), tr.get((st, name))
            same = _task_signature(a) == _task_signature(b)
            estado = ("[green]IGUAL[/]" if same else
                      "[yellow]DIFIERE[/]")
            # contenido completo solo cuando difiere; si la celda
            # (script) es idéntica, el diff está en otro input →
            # mostrar el JSON de inputs para ver la diferencia real
            ca, cb = "—", "—"
            if not same:
                ta, tb = _task_cell(a), _task_cell(b)
                if ta == tb:
                    ta, tb = _task_signature(a)[1], _task_signature(b)[1]
                ca, cb = _rich_diff(ta, tb)
            t.add_row(st, name if same else f"[bold]{name}[/]",
                      ca, cb, estado)
        console.print(t)
    else:
        for st, name in keys:
            a, b = ti.get((st, name)), tr.get((st, name))
            same = _task_signature(a) == _task_signature(b)
            if same:
                ca = cb = "—"
            else:
                ca, cb = _task_cell(a), _task_cell(b)
            print(f"  [{st}] {name} | {ca} | {cb} | "
                  f"{'IGUAL' if same else 'DIFIERE'}")


def print_prs_compare(install: Dict[str, Any],
                      rollback: Optional[Dict[str, Any]]) -> None:
    """PRs a master del repo, fusionados por PR id — LADO=AMBOS."""
    _print("\n[bold]═══ Comparativo Pull Request "
           "Install ↔ Rollback ═══[/]")
    merged: Dict[Any, Dict] = {}
    order: List[Any] = []
    for tag, r in (("INSTALL", install), ("ROLLBACK", rollback)):
        if not r:
            continue
        for p in r.get("prs_list") or []:
            pid = p["id"]
            if pid not in merged:
                merged[pid] = {**p, "lados": [], "picks": []}
                order.append(pid)
            merged[pid]["lados"].append(tag)
            if p["picked"]:
                merged[pid]["picks"].append(tag)
    rows = []
    for pid in order:
        m = merged[pid]
        lado = "AMBOS" if len(set(m["lados"])) > 1 else m["lados"][0]
        elegido = ("◀ AMBOS" if len(set(m["picks"])) > 1
                   else (f"◀ {m['picks'][0]}" if m["picks"] else ""))
        rows.append({**m, "lado": lado, "elegido": elegido})
    if RICH and console:
        t = Table(box=box.ROUNDED)
        for col in ("PR", "TÍTULO", "AUTOR", "FECHA", "COMMIT",
                    "URL", "ELEGIDO"):
            t.add_column(col, overflow="fold")
        for c in rows:
            if c["elegido"]:
                t.add_row(f"[bold]#{c['id']}[/]",
                          f"[bold green]{c['title']}[/]",
                          f"[bold green]{c['author']}[/]",
                          f"[bold green]{c['date']}[/]",
                          f"[bold green]{_short(c['commit'], 10)}[/]",
                          f"[bold green]{c['url']}[/]",
                          f"[green]{c['elegido']}[/]")
            else:
                t.add_row(f"#{c['id']}",
                          f"[dim]{c['title']}[/]",
                          f"[dim]{c['author']}[/]",
                          f"[dim]{c['date']}[/]",
                          f"[dim]{_short(c['commit'], 10)}[/]",
                          f"[dim]{c['url']}[/]", "")
        console.print(t)
    else:
        for c in rows:
            print(f"  #{c['id']} {c['title']} "
                  f"{c['author']} {c['date']} "
                  f"{_short(c['commit'], 10)} {c['url']} {c['elegido']}")


def print_snapshot(install: Dict[str, Any],
                   rollback: Optional[Dict[str, Any]]) -> None:
    def _line(r, tag):
        snap = " → ".join(f"{n}:{s or '?'}" for n, s in r["stages"])
        _print(f"  [{tag}] {r['release_name']} "
               f"(id {r['release_id']}) — {snap}")
    _line(install, "INSTALL")
    if rollback:
        _line(rollback, "ROLLBACK")


# ═══════════════════════════════════════════════════════════════════════════════
# HTML report "pro" (todas las secciones)
# ═══════════════════════════════════════════════════════════════════════════════
def build_html_report(install: Dict[str, Any],
                      rollback: Optional[Dict[str, Any]],
                      checks: List[Dict], folio: str,
                      org: str, project: str, ok: bool,
                      nfail: int) -> str:
    """HTML standalone estilizado con todas las secciones."""
    from html import escape as esc
    from datetime import datetime
    rb = rollback or {}

    def mark(v):
        if v is True:
            return '<span class="ok">✔</span>'
        if v is False:
            return '<span class="bad">✘</span>'
        return '<span class="na">—</span>'

    def table(headers, rows):
        h = "".join(f"<th>{esc(str(x))}</th>" for x in headers)
        body = ""
        for r in rows:
            cells, picked = (r if isinstance(r, tuple)
                             else (r, False))
            cls = ' class="picked"' if picked else ""
            body += (f"<tr{cls}>" + "".join(
                f"<td>{c}</td>" for c in cells) + "</tr>")
        return (f"<table><thead><tr>{h}</tr></thead>"
                f"<tbody>{body}</tbody></table>")

    secs = []
    secs.append(table(
        ["LADO", "RELEASE", "ID", "STAGES"],
        [["INSTALL", esc(install["release_name"]),
          str(install["release_id"]),
          esc(" → ".join(f"{n}:{s or '?'}"
                         for n, s in install["stages"]))]] +
        ([["ROLLBACK", esc(rb.get("release_name", "")),
           str(rb.get("release_id", "")),
           esc(" → ".join(f"{n}:{s or '?'}"
                          for n, s in rb.get("stages", [])))]]
         if rollback else [])))

    # properties merged
    merged: Dict[str, Dict] = {}
    order: List[str] = []
    for tag, r in (("INSTALL", install), ("ROLLBACK", rollback)):
        if not r:
            continue
        path = r.get("props_list_path") \
            or f"/{r['props_folder_path']}"
        log_c = (r.get("props_commit_log")
                 or r.get("props_commit_var") or "").lower()
        for c in r.get("props_list") or []:
            cid = c["commitId"]
            if cid not in merged:
                merged[cid] = {"lados": [], "picked": [],
                               "elegido": [],
                               **{k: c[k] for k in
                                  ("commitId", "author", "date")},
                               "path": path}
                order.append(cid)
            merged[cid]["lados"].append(tag)
            if c["picked"]:
                merged[cid]["picked"].append(tag)
            if cid and cid.lower() == log_c:
                merged[cid]["elegido"].append(tag)
    prows = []
    for cid in order:
        m = merged[cid]
        lado = "AMBOS" if len(set(m["lados"])) > 1 else m["lados"][0]
        real = ("◀ AMBOS" if len(set(m["picked"])) > 1
                else (f"◀ {m['picked'][0]}" if m["picked"] else ""))
        el = ("◀ AMBOS" if len(set(m["elegido"])) > 1
              else (f"◀ {m['elegido'][0]}" if m["elegido"] else ""))
        prows.append(([lado, esc(m["path"]),
                       f'<code>{esc(m["commitId"])}</code>',
                       esc(m["author"]), esc(m["date"]),
                       f'<span class="ok">{esc(el)}</span>' if el
                       else "",
                       f'<span class="ok">{esc(real)}</span>' if real
                       else ""],
                      bool(m["picked"] or m["elegido"])))
    secs.append(table(
        ["LADO", "PATH", "COMMIT", "USUARIO", "FECHA", "ELEGIDO", "REAL"],
        prows or [["—", "—", "—", "—", "—", "sin commits", "—"]]))

    crow = []
    for c in checks:
        cls = "bad" if c["ok"] is False else ("ok" if c["ok"] else "na")
        crow.append([esc(c["check"]), esc(str(c["install"])),
                     esc(str(c["rollback"])),
                     f'<span class="{cls}">{mark(c["ok"])}</span>',
                     esc(c["detail"])])
    secs.append(table(["CHECK", "INSTALL", "ROLLBACK", "RESULTADO",
                       "DETALLE"], crow))

    vrow = []
    for scope, vi, vr in (
            ("Release", install.get("variables") or {},
             rb.get("variables") or {}),
            ("Production", install.get("variables_prod") or {},
             rb.get("variables_prod") or {})):
        for k in sorted(set(vi) | set(vr)):
            a, b = _ambos(vi.get(k, "—"), vr.get(k, "—"))
            diff = a != b and not a.startswith("AMBOS")
            vrow.append([esc(scope),
                         f"<strong>{esc(k)}</strong>" if diff
                         else esc(k),
                         (f'<span class="diff">{esc(a)}</span>'
                          if diff else esc(a)),
                         (f'<span class="diff">{esc(b)}</span>'
                          if diff else esc(b))])
    secs.append(table(["SCOPE", "VARIABLE", "INSTALL", "ROLLBACK"],
                      vrow or [["Release", "—", "—", "—"]]))

    ti = {(t["stage"], t["name"]): t
          for t in install.get("stage_tasks") or []}
    tr = {(t["stage"], t["name"]): t
          for t in rb.get("stage_tasks") or []}
    trow = []
    for st, name in sorted(set(ti) | set(tr)):
        a, b = ti.get((st, name)), tr.get((st, name))
        same = _task_signature(a) == _task_signature(b)
        est = ('<span class="ok">IGUAL</span>' if same
               else '<span class="diff">DIFIERE</span>')
        if same:
            ca = cb = f"<code>{esc(_task_cell_full(a))}</code>"
        else:
            ta, tb = _task_cell_full(a), _task_cell_full(b)
            if ta == tb:
                ta, tb = _task_signature(a)[1], _task_signature(b)[1]
            da, db = _html_diff(ta, tb)
            ca, cb = f"<code>{da}</code>", f"<code>{db}</code>"
        trow.append([esc(st), esc(name), ca, cb, est])
    secs.append(table(["STAGE", "TASK", "INSTALL", "ROLLBACK",
                       "ESTADO"],
                      trow or [["Validator", "—", "—", "—", "—"]]))

    prow = []
    pm: Dict[Any, Dict] = {}
    po: List[Any] = []
    for tag, r in (("INSTALL", install), ("ROLLBACK", rollback)):
        if not r:
            continue
        for p in r.get("prs_list") or []:
            pid = p["id"]
            if pid not in pm:
                pm[pid] = {**p, "lados": [], "picks": []}
                po.append(pid)
            pm[pid]["lados"].append(tag)
            if p["picked"]:
                pm[pid]["picks"].append(tag)
    for pid in po:
        m = pm[pid]
        lado = "AMBOS" if len(set(m["lados"])) > 1 else m["lados"][0]
        el = ("◀ AMBOS" if len(set(m["picks"])) > 1
              else (f"◀ {m['picks'][0]}" if m["picks"] else ""))
        prow.append(([f"#{m['id']}", esc(m["title"]),
                      esc(m["author"]), esc(m["date"]),
                      f"<code>{esc(_short(m['commit'], 10))}</code>",
                      (f'<a href="{esc(m.get("url", ""))}">'
                       f'{esc(m.get("url", ""))}</a>'),
                      (f'<span class="ok">{esc(el)}</span>' if el
                       else "")], bool(m["picks"])))
    secs.append(table(
        ["PR", "TÍTULO", "AUTOR", "FECHA", "COMMIT", "URL",
         "ELEGIDO"],
        prow or [["—", "—", "—", "—", "—", "—", "sin PRs"]]))

    titles = ["Snapshot de stages",
              (f"Listado Properties de componente"
               + (f" — {install['props_repo_name']}"
                  f"@{install.get('props_branch', '')}"
                  if install.get("props_repo_name") else "")),
              "Comparativo Install ↔ Rollback",
              "Comparativo Variables Install ↔ Rollback",
              "Comparativo Tasks Install ↔ Rollback",
              "Comparativo Pull Request Install ↔ Rollback",
              "Folio (copiar a Service Desk)"]
    secs.append(f'<div class="folio">{esc(folio)}</div>')
    # Data externa: el HTML es un shell ligero y las secciones (pesadas)
    # viven en release_diagnostic_<id>_data.js — se cargan por
    # <script src> (funciona en file://) y solo se renderiza la pestaña
    # seleccionada.
    data_js = ("const DATA="
               + json.dumps({"titles": titles, "secs": secs},
                            ensure_ascii=False) + ";\n")
    badge = ('<span class="badge ok">✅ TODO EN ORDEN</span>' if ok
             else f'<span class="badge bad">⚠ REVISAR '
                  f'{nfail} ítem(s)</span>')
    data_name = (f"release_diagnostic_{install['release_id']}"
                 f"_data.js")
    shell = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<title>Release Diagnostic — {install['release_name']}</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#0f172a;color:#e2e8f0;margin:0;padding:24px}}
h1{{color:#38bdf8;margin:0}} h2{{color:#7dd3fc;border-bottom:1px solid #334155;padding-bottom:4px;margin-top:28px}}
.sub{{color:#94a3b8;margin:4px 0 16px}}
table{{border-collapse:collapse;width:100%;margin:12px 0;background:#1e293b;border-radius:8px;overflow:hidden}}
th{{background:#334155;color:#7dd3fc;text-align:left;padding:8px 10px;font-size:12px;text-transform:uppercase}}
td{{padding:7px 10px;border-top:1px solid #334155;font-size:13px;vertical-align:top;word-break:break-all}}
tr.picked td{{background:#14532d33}}
.ok{{color:#4ade80;font-weight:bold}} .bad{{color:#f87171;font-weight:bold}}
.na{{color:#64748b}} .diff{{color:#fbbf24;font-weight:bold}}
.badge{{display:inline-block;padding:6px 14px;border-radius:6px;font-weight:bold;margin:12px 0}}
.badge.ok{{background:#14532d}} .badge.bad{{background:#7f1d1d}}
code{{background:#0f172a;padding:1px 6px;border-radius:4px;font-size:12px}}
a{{color:#38bdf8}} .folio{{background:#0f172a;border:1px solid #334155;border-radius:8px;padding:16px;white-space:pre-wrap;font-family:Consolas,monospace;font-size:13px;line-height:1.6}}
.tabs{{margin:16px 0;flex-wrap:wrap;display:flex;gap:6px}}
.tab{{background:#1e293b;color:#94a3b8;border:1px solid #334155;border-radius:6px;padding:8px 14px;cursor:pointer;font-size:13px}}
.tab:hover{{color:#e2e8f0}}
.tab.active{{background:#0ea5e9;color:#0f172a;font-weight:bold}}
</style></head><body>
<h1>🚀 Release Diagnostic &amp; Folio</h1>
<div class="sub">Org: {esc(org)} · Proyecto: {esc(project)} · {esc(install["component"])} · generado {datetime.now():%Y-%m-%d %H:%M} · v{__version__}</div>
{badge}
<div class="tabs" id="tabs"></div>
<div id="sec"></div>
<script src="{data_name}"></script>
<script>
function sel(i){{
document.querySelectorAll('.tab').forEach((e,j)=>e.classList.toggle('active',i===j));
document.getElementById('sec').innerHTML='<h2>'+DATA.titles[i]+'</h2>'+DATA.secs[i];
}}
DATA.titles.forEach((t,i)=>{{
const b=document.createElement('button');
b.className='tab'+(i===0?' active':'');
b.textContent=t;b.onclick=()=>sel(i);
document.getElementById('tabs').appendChild(b);
}});
sel(0);
</script>
</body></html>"""
    return shell, data_js


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════
def main() -> int:
    if requests is None:
        print("❌ Falta 'requests' (pip install requests)")
        return 2
    args = get_args()
    org = args.org.rstrip("/")
    project = args.project
    headers = make_headers(args.pat)

    # ── release + repos/properties (contexto) ──
    if RICH and console:
        with Progress(SpinnerColumn(),
                      TextColumn("[progress.description]{task.description}"),
                      console=console) as p:
            t = p.add_task(f"Release {args.release_id} + contexto…",
                           total=None)
            rel = get_release_detail(org, project, args.release_id,
                                     headers, args.debug)
            repos = get_repositories(org, project, headers, args.debug)
            props_repo = find_properties_repo(
                repos, args.properties_repo)
            p.update(t, description="✅ Contexto")
    else:
        rel = get_release_detail(org, project, args.release_id,
                                 headers, args.debug)
        repos = get_repositories(org, project, headers, args.debug)
        props_repo = find_properties_repo(repos, args.properties_repo)
        print("Contexto listo")

    if not rel:
        _print(f"[red]❌ Release {args.release_id} no encontrado.[/]")
        return 1

    # ── diagnóstico install ──
    _print(f"\n[bold cyan]═══ Release Diagnostic — "
           f"{args.release_id} ═══[/]")
    install = diagnose_release(org, project, rel, headers, args,
                               props_repo, repos)
    _print(f"  Componente: {install['component']}  |  "
           f"Release: {install['release_name']}  |  "
           f"Build: {install['build_number']} "
           f"(id {install['build_id']})")
    if not install["validator_ran"]:
        _print(f"  [yellow]⚠ Stage(s) '{args.validator_stage}' sin log "
               f"disponible — campos derivados: N/A[/]")
    for name in install["validator_errors"]:
        _print(f"  [yellow]⚠ log no legible: {name}[/]")

    # ── diagnóstico rollback (RELEASE_ID) ──
    rollback = None
    rb_id = install["relase_id_var"]
    if rb_id and rb_id.isdigit() and int(rb_id) != install["release_id"]:
        rb_rel = get_release_detail(org, project, int(rb_id), headers,
                                    args.debug)
        if rb_rel:
            rollback = diagnose_release(org, project, rb_rel, headers,
                                        args, props_repo, repos,
                                        props_by_date=True)
        else:
            _print(f"  [yellow]⚠ RELEASE_ID={rb_id} no resuelve un "
                   f"release[/]")
    elif rb_id:
        _print("  [yellow]⚠ RELEASE_ID vacío o apunta a sí mismo — "
               "rollback: N/A[/]")

    # ── comparativo ──
    print_snapshot(install, rollback)
    print_props_commits(install, rollback)
    checks = build_checks(install, rollback)
    print_compare(install, rollback, checks)
    print_vars_compare(install, rollback)
    print_tasks_compare(install, rollback)
    print_prs_compare(install, rollback)
    ok, nfail = verdict(checks)
    _print(f"\n[bold]{'[green]✅ TODO EN ORDEN[/]' if ok else f'[red]⚠ REVISAR {nfail} ítem(s)[/]'}[/]")

    # ── folio ──
    folio = build_folio(install, rollback)
    _print("\n[bold]═══ Folio (copiar a Service Desk) ═══[/]")
    if RICH and console:
        console.print(Panel(folio, box=box.ROUNDED,
                            title="Folio", expand=False))
    else:
        print(folio)

    # ── exports al final ──
    try:
        from azdo_default_export import write_default_reports
        rows = export_check_rows(checks)
        rows += export_task_rows(install, rollback)
        rows.append({"check": "Folio", "install": folio[:120],
                     "rollback": "", "resultado": "OK" if ok
                     else "REVISAR", "detalle": ""})
        outdir = get_output_dir("outcome")
        folio_path = outdir / f"release_diagnostic_{args.release_id}.txt"
        folio_path.write_text(folio + "\n", encoding="utf-8")
        html_path = outdir / f"release_diagnostic_{args.release_id}.html"
        html_shell, data_js = build_html_report(
            install, rollback, checks, folio,
            org, project, ok, nfail)
        html_path.write_text(html_shell, encoding="utf-8")
        data_path = outdir / (
            f"release_diagnostic_{args.release_id}_data.js")
        data_path.write_text(data_js, encoding="utf-8")
        write_default_reports(
            "release_diagnostic", __version__, rows,
            metadata={"organization": org, "project": project,
                      "release_id": args.release_id,
                      "rollback_release_id":
                          (rollback or {}).get("release_id", "")},
            summary={"checks": len(checks), "ok": ok,
                     "fallados": nfail,
                     "componente": install["component"]},
            organization=org, project=project,
            title="Release Diagnostic", excel=True)
        try:
            print(f"   📄 FOLIO: {folio_path.resolve()}")
            print(f"   📄 HTML PRO: {html_path.resolve()}")
        except UnicodeEncodeError:
            print(f"   [OK] FOLIO: {folio_path.resolve()}")
            print(f"   [OK] HTML PRO: {html_path.resolve()}")
    except Exception as e:
        if args.debug:
            print(f"[DEBUG] export: {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelado.")
        sys.exit(130)
