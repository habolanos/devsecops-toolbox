# DevSecOps Toolbox - SCM

Punto de entrada unificado para herramientas de múltiples plataformas cloud y DevOps.

## 📋 Contenido

| Directorio/Archivo | Descripción |
|--------------------|-------------|
| `main.py` | Launcher principal - punto de entrada unificado |
| `setup/` | Wizard de configuracion inicial (primera ejecucion) |
| `gcp/` | Herramientas SRE para Google Cloud Platform |
| `azdo/` | Herramientas para Azure DevOps |
| `aws/` | Herramientas DevSecOps para Amazon Web Services |
| `terminal/` | Scripts universales agnósticos de cloud (K8s, TLS, DBs) |
| `kpi_analyzer/` | Sistema de análisis de KPIs DevSecOps con modelo de madurez y dashboards |
| [Testing](#-testing) | Guía paso a paso para ejecutar tests |
| [Compilar](#-compilar-distribuible) | Guía para crear el ZIP distribuible |
| [Versiones](../README.version.md) | Historial completo de versiones del toolbox |

---

## 🚀 Uso Rápido

```bash
# Ejecutar el launcher principal
python main.py

# O acceder directamente a una plataforma
python gcp/tools.py
python azdo/tools.py
python aws/tools.py
python terminal/tools.py  # Scripts universales
python kpi_analyzer/analyze_kpis.py  # Análisis de KPIs DevSecOps
```

### 🔍 Búsqueda Interactiva en Vivo (v1.6.12+)

Desde la versión 1.6.12, puedes usar búsqueda interactiva en vivo en el menú de Azure DevOps:

```bash
cd scm/azdo
python tools.py

# En el menú principal:
Seleccione una opción (o '/' para buscar): /

# Se abre interfaz de búsqueda interactiva:
🔍 BÚSQUEDA EN VIVO
Escribe para filtrar: pipeline

# Resultados en tiempo real:
Coincidencias: 5/25
┌─────────────────────────────────────────────────────────────┐
│ [4]  🌪️  Pipeline Drift Analyzer                           │
│ [5]  🚀 Release Deep Dive                                  │
│ [22] 🚀 Pipeline Rollback                                  │
│ [23] 🚀 Refresh Release                                    │
│ [24] 🚀 Pipeline Restore Release                           │
└─────────────────────────────────────────────────────────────┘

# Controles:
# ⬆️  ⬇️  Navegar resultados
# ENTER Ejecutar herramienta seleccionada
# ESC Cancelar búsqueda
```

**Características de Búsqueda**:
- ✅ **Búsqueda en Vivo**: Se actualiza con cada tecla
- ✅ **Fuzzy Matching**: "pra" encuentra "PR Pipeline Analyzer"
- ✅ **Multi-campo**: Busca en ID, nombre, descripción y grupo
- ✅ **Multiplataforma**: Windows, Linux, macOS
- ✅ **Interfaz Visual**: Tabla formateada con colores y selección destacada

---

## ⚙️ Configuración

El toolbox utiliza un archivo **centralizado** `scm/config.json` para gestionar tokens y credenciales de todas las plataformas.

### Configuración Inicial

```bash
# 1. Navegar a scm/
cd scm

# 2. Copiar el template
cp config.json.template config.json

# 3. Editar con tus credenciales
nano config.json  # o tu editor preferido
```

> **✅ Configuración Consolidada**: Desde v1.6.11, todos los scripts usan `scm/config.json` como única fuente de configuración. No más archivos de configuración duplicados por plataforma.

### Estructura del config.json

```json
{
  "azdo": {
    "enabled": true,
    "organization_url": "https://dev.azure.com/TU_ORGANIZACION",
    "organization": "TU_ORGANIZACION",
    "project": "TU_PROYECTO",
    "pat": "TU_PAT_TOKEN",
    "pat_permissions": {
      "pipeline_updater": ["Release (Read & Write)"],
      "pipeline_rollback": ["Release (Read & Write)"]
    },
    "tools": {
      "pipeline_updater": {
        "definition_id": 9999999,
        "branch_config": "config-cadenaSuministro"
      }
    }
  },
  "gcp": {
    "enabled": true,
    "project_id": "TU_PROJECT_ID",
    "region": "us-central1",
    "credentials": {
      "type": "adc",
      "service_account_key_path": ""
    }
  },
  "aws": {
    "enabled": true,
    "profile": "default",
    "region": "us-east-1",
    "credentials": {
      "type": "profile"
    }
  },
  "global": {
    "debug": false,
    "output_dir": "outcome"
  }
}
```

### Variables de Entorno Exportadas

Al lanzar cada plataforma, el launcher configura automáticamente:

| Plataforma | Variables |
|------------|-----------|
| **Global** | `DEVSECOPS_OUTPUT_DIR` — Directorio de salida absoluto para reportes (desde `global.output_dir`) |
| **AZDO** | `AZDO_ORG_URL`, `AZDO_PROJECT`, `AZDO_PAT`, `AZDO_TIMEZONE` |
| **GCP** | `GCP_PROJECT_ID`, `GCP_REGION`, `GOOGLE_APPLICATION_CREDENTIALS`, `GKE_CLUSTER_NAME` |
| **AWS** | `AWS_PROFILE`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` |
| **Terminal** | No requiere configuración especial (usa kubectl, openssl, nc) |

> **Nota sobre `DEVSECOPS_OUTPUT_DIR`**: Si `global.output_dir` en `config.json` es una ruta relativa (ej: `"outcome"`), `main.py` la resuelve automáticamente como absoluta desde la raíz de `scm/` antes de exportarla. Si es absoluta se usa tal cual. Todas las herramientas pueden leer esta variable para guardar resultados en una ubicación consistente sin importar desde dónde se ejecuten.

### Comandos de Configuración

En el menú principal:
- Escriba `config` para ver el estado detallado de configuración
- El estado se muestra automáticamente: ✅ configurado, ⚠️ incompleto, ❌ sin configurar

> ⚠️ **IMPORTANTE**: Nunca subas `config.json` al repositorio. Ya está en `.gitignore`.

---

## 🎯 Plataformas Disponibles

### ☁️ Google Cloud Platform (GCP)

| # | Herramienta | Descripción |
|---|-------------|-------------|
| 40 | SRE Tools | Monitoreo, IAM, Networking, Kubernetes, Database, Cloud Run, Reports |

**Grupos de herramientas:**
- 📊 Monitoreo (7 herramientas: incluye GKE Node/Pod Resources Monitors, Event Tracker, Pub/Sub)
- 🔐 IAM & Security (5 herramientas)
- 💾 Database (3 herramientas)
- 🌐 Networking (4 herramientas)
- ☸️ Kubernetes (7 herramientas)
- 📦 Artifacts (1 herramienta)
- ☁️ Cloud Run (8 herramientas)
- 🧩 Consolidación (3 herramientas)
- 📋 Inventario (1 herramienta)
- 📈 Reports (1 herramienta)

**🆕 Nuevas herramientas (migradas desde Comercial):**
- **GKE Node Resources Monitor** (#24) - CPU/memoria por nodo en clusters GKE
- **GKE Pod Resources Monitor** (#25) - CPU/memoria por pod con selección interactiva

### 🔷 Azure DevOps (AZDO)

| # | Herramienta | Descripción |
|---|-------------|-------------|
| 46 | DevOps Tools | PRs, políticas, releases, drift, inventario, branches, pipeline management |

**Grupos de herramientas:**
- 📬 Pull Requests (3 herramientas)
- 🔒 Políticas de Rama (3 herramientas)
- 🚀 Releases & CD (10 herramientas)
- 🌪️ Drift & Cambios (2 herramientas)
- ✅ Validación (2 herramientas)
- 🛡️ Seguridad (3 herramientas)
- 📋 Inventario (7 herramientas)
- 📊 Health Score (4 herramientas)
- 🎯 Calidad Deploy (2 herramientas)
- 🔧 Update Pipelines (11 herramientas)

**🆕 Nuevas herramientas v1.6.10:**
- **Pipeline Rollback** (#22) - Sistema completo de rollback con 3 métodos:
  - Full Backup Restore (máxima seguridad)
  - Hybrid Rollback (revisión del backup desde Azure DevOps)
  - Manual Revision (rollback a revisión específica)

### 🔷 Microsoft Azure (Azure)

| # | Herramienta | Descripción |
|---|-------------|-------------|
| 39 | SRE Tools | AKS, App Service, Azure SQL, Cosmos DB, Networking, IAM, Inventario |

**Grupos de herramientas:**
- ☸️ AKS & Kubernetes (monitoring, node pools, workload identity, pod security)
- 💾 Database (Azure SQL, Cosmos DB, backups)
- 🌐 Networking (VNet, NSG, Application Gateway)
- 🖥️ App Service (monitoring, security, cost, traffic, health)
- 🔐 IAM & Security (service principals, roles, access)
- 📋 Inventario & Reportes (resource inventory, compliance, dashboards)

📚 **Documentación completa**: [azure/README.md](azure/README.md)

### 🟠 Amazon Web Services (AWS)

| # | Herramienta | Descripción |
|---|-------------|-------------|
| 54 | DevSecOps Tools | IAM, RDS, VPC, EKS, ECR, EC2, Lambda, CloudWatch, ECS, AppRunner |

**Grupos de herramientas:**
- 🔐 IAM & Security (8 herramientas: Users, Roles, ACM, Service Linked Roles)
- 💾 Database (5 herramientas: RDS Instance, Storage, Database, Comparator)
- 🌐 Networking (6 herramientas: VPC, Security Groups, Load Balancers, API Gateway)
- ☸️ Kubernetes (8 herramientas: EKS Clusters, Pods, Deployments)
- 📦 Artifacts (2 herramientas: ECR Repositories, Image Filter)
- 💻 Compute (6 herramientas: EC2, Lambda suite)
- 📊 Monitoring (4 herramientas: CloudWatch Alarms, Metrics, SQS/SNS)
- 🚢 ECS (9 herramientas: suite completa)
- 🧩 Consolidación (2 herramientas)
- 📋 Inventario & Reports (4 herramientas)

### 📊 KPI Analyzer

| Característica | Descripción |
|----------------|-------------|
| **KPIs** | 30 KPIs organizados en 6 dimensiones |
| **Modelo de Madurez** | 6 niveles (0: Caótico → 5: Optimizado) |
| **Benchmarks** | DORA, Google SRE, ITIL 4, NIST CSF, ISO 20000 |
| **Análisis Automático** | Desde 67 salidas JSON del toolbox |
| **Reportes** | JSON, CSV, HTML |
| **Dashboards** | Estático (Chart.js) e Interactivo (Streamlit) |

**Dimensiones de KPIs:**
- 🚀 Entrega Continua (20%)
- 🛡️ Confiabilidad (20%)
- 🔐 Seguridad (20%)
- 📊 Observabilidad (15%)
- ✅ Cumplimiento (15%)
- ⚡ Eficiencia Operativa (10%)

**Uso rápido:**
```bash
# Análisis básico
python kpi_analyzer/analyze_kpis.py --maturity

# Dashboard estático HTML
python kpi_analyzer/analyze_kpis.py --dashboard

# Dashboard interactivo Streamlit
streamlit run kpi_analyzer/streamlit_app.py
```

📚 **Documentación completa**: [README.kpis_analyzer.md](README.kpis_analyzer.md)

---

## 📦 Requisitos

- Python 3.8 o superior
- Rich (opcional, para interfaz moderna)

```bash
pip install rich
```

---

## 🖥️ Interfaz

El launcher principal muestra un menú interactivo:

```
╔══════════════════════════════════════════════════════════════════════════════╗
║                        🛡️  DevSecOps Toolbox  🛡️                             ║
║                       v1.9.x | by Harold Adrian                             ║
║                  DevSecOps Toolbox - Launcher Principal                     ║
╚══════════════════════════════════════════════════════════════════════════════╝

┌──────────────────────────────────────────────────────────────────────────────┐
│                       🚀 Seleccione una Plataforma                           │
├────┬────────┬──────────────────────────┬────────────────────────────────────┤
│ #  │ Config │ Plataforma               │ Descripción                        │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ 1  │ ✅     │ ☁️ Google Cloud Platform  │ 40 herramientas SRE: monitoreo,   │
│    │        │                          │ IAM, networking, K8s, Cloud Run   │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ 2  │ ✅     │ 🔷 Microsoft Azure        │ 39 herramientas SRE: AKS, App     │
│    │        │                          │ Service, SQL, networking, IAM     │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ 3  │ ✅     │ 🟠 Amazon Web Services    │ 54 herramientas: IAM, RDS, VPC,   │
│    │        │                          │ EKS, ECR, EC2, Lambda, ECS        │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ 4  │ ✅     │ 🔷 Azure DevOps           │ 47 herramientas: PRs, políticas,  │
│    │        │                          │ releases, pipeline management     │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ 5  │ ✅     │ 🐧 Terminal Scripts       │ 11 scripts shell agnósticos: TLS, │
│    │        │                          │ DB, K8s deployments, manifest     │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ 6  │ ✅     │ 📊 KPI Analyzer           │ Análisis de KPIs DevSecOps con    │
│    │        │                          │ modelo de madurez de 6 niveles    │
├────┼────────┼──────────────────────────┼────────────────────────────────────┤
│ Q  │        │ 🚪 Salir                  │ Salir del launcher                │
└────┴────────┴──────────────────────────┴────────────────────────────────────┘

💡 Tip: 'info' = información | 'config' = estado de configuración
```

---

## 📁 Estructura

```
scm/
├── main.py              # Launcher principal
├── README.md            # Este archivo
├── gcp/                 # Google Cloud Platform
│   ├── tools.py         # Launcher GCP (v1.7.0)
│   ├── cloud-run/       # Cloud Run Checker
│   ├── load-balancer/   # Load Balancer Checker
│   ├── monitoring/      # Monitoreo GCP/GKE
│   ├── vpc-networks/    # VPC Networks Checker
│   └── ...              # +15 directorios de herramientas
├── azdo/                # Azure DevOps
│   ├── tools.py         # Launcher AZDO (v1.3.4)
│   ├── rollback-pipeline.py                # Pipeline Rollback
│   ├── azdo_pr_master_checker.py
│   ├── azdo_branch_policy_checker.py
│   └── ...
├── aws/                 # Amazon Web Services
│   ├── tools.py         # Launcher AWS (v1.0.0)
│   ├── iam/             # IAM Users & Roles Checker
│   ├── acm/             # ACM Certificate Checker
│   ├── rds/             # RDS Instance & Storage Checker
│   ├── vpc/             # VPC & Security Groups Checker
│   ├── elb/             # Load Balancer Checker
│   ├── eks/             # EKS Cluster Checker
│   ├── ecr/             # ECR Repository Checker
│   ├── ec2/             # EC2 Instances Checker
│   ├── lambda/          # Lambda Functions Checker
│   └── cloudwatch/      # CloudWatch Alarms Checker
├── terminal/            # Scripts universales
│   ├── tools.py         # Launcher Terminal (v1.0.2)
│   └── ...              # Scripts shell agnósticos
└── kpi_analyzer/        # KPI Analyzer (v1.0.0)
    ├── analyze_kpis.py  # Script principal CLI
    ├── analyzer.py      # Motor de análisis
    ├── benchmarks.py    # Benchmarks de industria
    ├── maturity_model.py # Modelo de madurez
    ├── reporter.py      # Generadores de reportes
    ├── dashboard_generator.py # Dashboard HTML estático
    ├── streamlit_app.py # Dashboard interactivo
    ├── kpi_schema.yaml  # Schema de 30 KPIs
    └── README.md        # Documentación completa
```

---

## 💡 Tips

- Escriba `info` en el menú principal para ver información adicional
- Use `Ctrl+C` para volver al menú anterior o salir
- Los launchers de cada plataforma manejan sus propias dependencias

---

## 🧪 Testing

El proyecto incluye una suite de tests completa con pytest.

### Estructura de Tests

```
scm/tests/
├── conftest.py              # Fixtures globales
├── unit/                    # Tests unitarios (~2590 tests)
│   ├── test_main.py         # Tests del launcher principal
│   ├── test_gcp_*.py        # Tests herramientas GCP
│   ├── test_azdo_*.py       # Tests herramientas AZDO
│   └── test_aws_*.py        # Tests herramientas AWS
├── integration/             # Tests de integración
│   └── test_cloud_apis.py   # Tests de APIs cloud con mocks
└── mocks/                   # Mocks reutilizables
```

### 📝 Paso a Paso: Ejecutar Tests

#### 1. Instalar dependencias de testing

```bash
# Desde el directorio raíz del proyecto
pip install pytest pytest-cov pytest-mock
```

#### 2. Ejecutar todos los tests

```bash
# Ejecutar todos los tests (unitarios + integración)
python -m pytest scm/tests

# Solo unitarios
python -m pytest scm/tests/unit
```

#### 3. Ejecutar tests por categoría

```bash
# Solo tests unitarios
pytest scm/tests/unit -v

# Solo tests de integración (requiere ALLOW_INTEGRATION_TESTS=true en Linux/Mac)
$env:ALLOW_INTEGRATION_TESTS="true"; pytest scm/tests/integration -v

# Tests específicos por plataforma cloud
pytest -m gcp      # Tests de GCP
pytest -m azdo     # Tests de Azure DevOps
pytest -m aws      # Tests de AWS
pytest -m unit     # Solo tests unitarios
pytest -m "not slow"  # Excluir tests lentos
```

#### 4. Ejecutar tests con cobertura

```bash
# Reporte de cobertura en consola
pytest --cov=scm

# Reporte HTML detallado
pytest --cov=scm --cov-report=html:outcome/coverage_html

# Abrir reporte HTML (Windows)
start outcome/coverage_html/index.html
```

#### 5. Ver resultados detallados

```bash
# Mostrar traceback corto
pytest -v --tb=short

# Mostrar solo errores
pytest --tb=line -q

# Verbose máximo
pytest -vvv
```

### Markers Disponibles

| Marker | Descripción |
|--------|-------------|
| `@pytest.mark.unit` | Tests unitarios (rápidos, sin dependencias externas) |
| `@pytest.mark.integration` | Tests de integración (usan mocks de APIs) |
| `@pytest.mark.e2e` | Tests end-to-end (flujos completos) |
| `@pytest.mark.slow` | Tests que toman más tiempo |
| `@pytest.mark.gcp` | Tests específicos de GCP |
| `@pytest.mark.azdo` | Tests específicos de Azure DevOps |
| `@pytest.mark.aws` | Tests específicos de AWS |

### Fixtures Principales

| Fixture | Descripción |
|---------|-------------|
| `sample_config_data` | Configuración de ejemplo válida |
| `temp_config_file` | Archivo de configuración temporal |
| `mock_azdo_env` | Variables de entorno mock para AZDO |
| `mock_gcp_env` | Variables de entorno mock para GCP |
| `mock_aws_env` | Variables de entorno mock para AWS |
| `clean_env` | Limpieza de variables de entorno |

### Mocks de APIs Cloud

Los mocks están en `tests/mocks/` y proporcionan:

- **GCPMock**: Simula Projects, GKE, Compute, Cloud Run, Service Accounts
- **AZDOMock**: Simula Projects, Repos, PRs, Pipelines, Releases, Policies
- **AWSMock**: Simula STS, IAM, EC2, RDS, Lambda, EKS, S3, ACM

Ejemplo de uso:

```python
from mocks.gcp_mock import GCPMock

def test_gcp_project():
    gcp_mock = GCPMock()
    project = gcp_mock.mock_project_response("my-project")
    assert project["lifecycleState"] == "ACTIVE"
```

---

## 📦 Compilar Distribuible

El proyecto incluye un script PowerShell (`make_dist.ps1`) para generar un ZIP distribuible.

### 📝 Paso a Paso: Crear Distribuible

#### 1. Verificar ubicación

```powershell
# Navegar al directorio raíz del proyecto
cd c:\Users\harold.bolanos\repos-publics\devsecops-toolbox
```

#### 2. Ejecutar script de empaquetado

```powershell
# Empaquetado básico (salida en outcome/)
.\make_dist.ps1

# Empaquetado con nombre personalizado
.\make_dist.ps1 -ZipPrefix "devsecops-toolbox_v1.5.1"

# Empaquetado mostrando archivos excluidos
.\make_dist.ps1 -ShowExcluded

# Empaquetado en directorio alternativo
.\make_dist.ps1 -OutputDir "C:\\entregas"
```

#### 3. Verificar resultado

```powershell
# Listar archivos generados en outcome/
ls outcome\*.zip

# Ver contenido del ZIP (sin extraer)
Expand-Archive -Path "outcome\devsecops-toolbox_dist_*.zip" -DestinationPath "temp_extract" -WhatIf
```

#### 4. Publicar en GitHub (opcional)

```powershell
# Crear release y subir ZIP (requiere token)
.\make_dist.ps1 -GitHubPublish -ReleaseTag "v1.5.1" -ReleaseTitle "Release 1.5.1" -ReleaseNotes "Nueva versión con testing suite"

# Crear como borrador
.\make_dist.ps1 -GitHubPublish -ReleaseTag "v1.5.1" -Draft

# Crear como pre-release
.\make_dist.ps1 -GitHubPublish -ReleaseTag "v1.5.1-beta" -Prerelease
```

### Archivos Excluidos del Distribuible

El ZIP de distribución **NO incluye**:
- `.git/`, `.github/` - Control de versiones
- `tests/`, `__tests__/` - Tests (código de desarrollo)
- `.venv/`, `venv/` - Entornos virtuales
- `outcome/` - Archivos de salida
- `config.json` - Credenciales (solo se distribuye `config.json.template`)
- `make_dist.ps1` - Script de empaquetado
- Archivos temporales: `*.pyc`, `*.log`, `__pycache__/`

### Estructura del ZIP Generado

```
devsecops-toolbox_dist_YYYYMMDD_HHMMSS.zip
├── scm/
│   ├── main.py              # Launcher principal
│   ├── config.json.template # Template de configuración
│   ├── gcp/                 # Herramientas GCP
│   ├── azdo/                # Herramientas AZDO
│   └── aws/                 # Herramientas AWS
├── pyproject.toml           # Metadatos del proyecto
└── pytest.ini              # Configuración de tests
```

---

## 🐳 Docker Container

El proyecto incluye un **Dockerfile** optimizado para crear un contenedor liviano (~400MB vs ~1.5GB con Ubuntu) con todas las herramientas necesarias para operaciones multi-cloud.

### Características

| Característica | Descripción |
|----------------|-------------|
| **Imagen Base** | `python:3.11-slim` (~60MB base) vs Ubuntu 22.04 (~80MB) |
| **Python** | 3.11 pre-instalado con todas las dependencias de `requirements.txt` |
| **Tamaño Final** | ~400-500MB (vs 1.5GB+ con Ubuntu) |
| **Auto-Instalación** | Detecta e instala automáticamente todos los `requirements.txt` de subfolders |

### Herramientas Incluidas

| Herramienta | Versión | Descripción |
|-------------|---------|-------------|
| **Azure CLI** | Latest | Gestión de Azure Portal y Azure DevOps |
| **AWS CLI** | v2 | Gestión de recursos AWS |
| **Google Cloud SDK** | Latest | Gestión de GCP (gcloud) |
| **kubectl** | Latest | Gestión de clusters Kubernetes |
| **Helm** | Latest | Package manager para Kubernetes |
| **Terraform** | 1.6.6 | Infraestructura como código |
| **Netshoot Tools** | - | ping, dig, traceroute, tcpdump, nmap, netcat, socat, iperf3 |

### Dependencias Python Automáticas

El Dockerfile detecta e instala automáticamente todas las dependencias de los siguientes archivos:

```
scm/
├── aws/requirements.txt
├── azdo/requirements.txt
└── gcp/
    ├── requirements.txt
    ├── artifact-registry/requirements.txt
    ├── certificate-manager/requirements.txt
    ├── cloud-armor/requirements.txt
    ├── cloud-sql/requirements.txt
    ├── cluster-gke/requirements.txt
    ├── gateway-services/requirements.txt
    ├── monitoring/requirements.txt
    ├── reports-viewer/requirements.txt
    ├── rolesypermisos/requirements.txt
    ├── secrets-configmaps/requirements.txt
    └── vpc-networks/requirements.txt
```

### Construir la Imagen

```bash
# Construir imagen
docker build -t devsecops-toolbox:latest .

# Construir con tag de versión
docker build -t devsecops-toolbox:$(cat VERSION) .
```

### Ejecutar el Contenedor

```bash
# Ejecutar interactivo
docker run -it --rm devsecops-toolbox:latest

# Ejecutar con volumen para persistir config
docker run -it --rm \
  -v ~/.config:/home/devsecops/.config \
  -v $(pwd)/outcome:/home/devsecops/outcome \
  devsecops-toolbox:latest

# Ejecutar con credenciales de cloud
```

#### Con Azure Service Principal

```bash
docker run -it --rm \
  -e AZURE_CLIENT_ID="<client-id>" \
  -e AZURE_CLIENT_SECRET="<client-secret>" \
  -e AZURE_TENANT_ID="<tenant-id>" \
  devsecops-toolbox:latest
```

#### Con AWS Credentials

```bash
docker run -it --rm \
  -e AWS_ACCESS_KEY_ID="<access-key>" \
  -e AWS_SECRET_ACCESS_KEY="<secret-key>" \
  -e AWS_DEFAULT_REGION="us-east-1" \
  devsecops-toolbox:latest
```

#### Con GCP Service Account

```bash
docker run -it --rm \
  -e GCP_SERVICE_ACCOUNT_KEY="<base64-encoded-key>" \
  devsecops-toolbox:latest
```

#### Con Kubeconfig

```bash
docker run -it --rm \
  -e KUBECONFIG_CONTENT="$(cat ~/.kube/config | base64)" \
  devsecops-toolbox:latest
```

### Ejecutar Herramientas Específicas

```bash
# Verificar Azure CLI
docker run --rm devsecops-toolbox:latest az version

# Verificar AWS CLI
docker run --rm devsecops-toolbox:latest aws --version

# Verificar GCP
docker run --rm devsecops-toolbox:latest gcloud version

# Verificar kubectl
docker run --rm devsecops-toolbox:latest kubectl version --client

# Ejecutar nmap desde netshoot
docker run --rm devsecops-toolbox:latest nmap -sn 192.168.1.0/24

# Ejecutar traceroute
docker run --rm devsecops-toolbox:latest traceroute google.com
```

### Healthcheck

El contenedor incluye un healthcheck que verifica la disponibilidad de todas las herramientas principales:

```bash
# Verificar estado del contenedor
docker ps --filter "ancestor=devsecops-toolbox"
```

### Publicar en Docker Hub (opcional)

```bash
# Tag para Docker Hub
docker tag devsecops-toolbox:latest <usuario>/devsecops-toolbox:latest
docker tag devsecops-toolbox:latest <usuario>/devsecops-toolbox:$(cat VERSION)

# Push a Docker Hub
docker push <usuario>/devsecops-toolbox:latest
docker push <usuario>/devsecops-toolbox:$(cat VERSION)
```

---

## 🐳 Docker Compose

El proyecto incluye un `docker-compose.yml` para facilitar la ejecución del toolbox con configuración de credenciales y persistencia de datos.

### Servicios Disponibles

| Servicio | Descripción | Uso |
|----------|-------------|-----|
| `toolbox` | Servicio principal para uso interactivo | Desarrollo y operaciones |
| `toolbox-dev` | Con código fuente montado (live reload) | Desarrollo del toolbox |
| `toolbox-cmd` | Ejecuta un comando y termina | Automatización CI/CD |

### Configuración Inicial

```bash
# 1. Copiar el archivo de ejemplo de variables de entorno
cp docker/.env.example docker/.env

# 2. Editar .env con tus credenciales (nunca subir este archivo a git)
nano docker/.env
```

### Uso Básico

```bash
# Construir y ejecutar el servicio principal (desde la raíz del proyecto)
docker-compose -f docker/docker-compose.yml up -d toolbox

# Entrar al contenedor interactivo
docker-compose -f docker/docker-compose.yml exec toolbox bash

# Ver logs
docker-compose -f docker/docker-compose.yml logs -f toolbox

# Detener y eliminar contenedores
docker-compose -f docker/docker-compose.yml down
```

### Uso con Credenciales

#### Opción 1: Usando archivo .env (recomendado)

```bash
# Configurar credenciales en .env
echo "AZURE_CLIENT_ID=xxx" >> .env
echo "AWS_ACCESS_KEY_ID=xxx" >> .env

# Ejecutar - las credenciales se cargan automáticamente
docker-compose -f docker/docker-compose.yml up -d toolbox
docker-compose -f docker/docker-compose.yml exec toolbox bash
```

#### Opción 2: Variables de entorno directas

```bash
AZURE_CLIENT_ID=xxx AWS_ACCESS_KEY_ID=yyy docker-compose -f docker/docker-compose.yml up -d toolbox
```

#### Opción 3: Usando credenciales locales (montaje de volúmenes)

```bash
# Si ya tienes configuradas las credenciales en tu máquina local:
# - ~/.azure para Azure CLI
# - ~/.aws para AWS CLI
# - ~/.config/gcloud para GCP
# - ~/.kube para Kubernetes

# El docker-compose.yml monta estos directorios automáticamente
docker-compose -f docker/docker-compose.yml up -d toolbox
docker-compose -f docker/docker-compose.yml exec toolbox az login  # o usa las credenciales existentes
```

### Modo Desarrollo

```bash
# Ejecutar en modo desarrollo (código fuente montado con live reload)
docker-compose -f docker/docker-compose.yml --profile dev up -d toolbox-dev

# Los cambios en el código fuente local se reflejan inmediatamente
docker-compose -f docker/docker-compose.yml exec toolbox-dev bash

# Ejecutar tests
docker-compose -f docker/docker-compose.yml exec toolbox-dev pytest scm/tests/ -v
```

### Ejecutar Comandos Específicos

```bash
# Ejecutar un comando y salir (útil para CI/CD)
docker-compose -f docker/docker-compose.yml --profile cmd run --rm toolbox-cmd az version

# Ejecutar script de GCP
docker-compose -f docker/docker-compose.yml --profile cmd run --rm toolbox-cmd python scm/gcp/tools.py

# Ejecutar kubectl
docker-compose -f docker/docker-compose.yml --profile cmd run --rm toolbox-cmd kubectl get nodes
```

### Persistencia de Datos

Los siguientes directorios se persisten entre ejecuciones:

| Directorio Local | Directorio en Contenedor | Descripción |
|------------------|--------------------------|-------------|
| `./outcome` | `/home/devsecops/outcome` | Resultados de reportes y exports |
| `./workspace` | `/home/devsecops/workspace` | Archivos de trabajo |
| `~/.azure` | `/home/devsecops/.azure` | Credenciales Azure CLI |
| `~/.aws` | `/home/devsecops/.aws` | Credenciales AWS CLI |
| `~/.config/gcloud` | `/home/devsecops/.config/gcloud` | Credenciales GCP |
| `~/.kube` | `/home/devsecops/.kube` | Configuración de Kubernetes |

### Ejemplos de Uso Completo

```bash
# Ejemplo 1: Analizar recursos GCP con reporte exportado
docker-compose -f docker/docker-compose.yml up -d toolbox
docker-compose -f docker/docker-compose.yml exec toolbox bash -c "
  cd scm/gcp &&
  python tools.py &&
  # Seleccionar opción de reporte
"
# El reporte queda en ./outcome/

# Ejemplo 2: Ejecutar checker de pods de Kubernetes
docker-compose -f docker/docker-compose.yml --profile cmd run --rm toolbox-cmd \
  python scm/gcp/connectivity/pod_connectivity_checker.py

# Ejemplo 3: Usar herramientas de red (netshoot)
docker-compose -f docker/docker-compose.yml exec toolbox bash -c "
  ping -c 4 google.com &&
  dig cloud.google.com &&
  traceroute 8.8.8.8
"

# Ejemplo 4: Terraform con credenciales de AWS
docker-compose -f docker/docker-compose.yml exec toolbox bash -c "
  cd workspace/terraform &&
  terraform init &&
  terraform plan
"
```

### Recursos del Contenedor

Por defecto, el contenedor tiene estos límites:

| Recurso | Límite | Reserva |
|---------|--------|---------|
| CPU | 2 cores | 0.5 cores |
| Memoria | 2 GB | 512 MB |

Para modificar, edita el `docker-compose.yml` o usa overrides:

```yaml
# docker-compose.override.yml
services:
  toolbox:
    deploy:
      resources:
        limits:
          cpus: '4'
          memory: 4G
```

---

## 🏷️ Versionado Semántico (SemVer)

Este proyecto sigue [Semantic Versioning 2.0.0](https://semver.org/lang/es/):

```
VERSION = MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]

MAJOR  - Cambios incompatibles con versiones anteriores
MINOR  - Nuevas funcionalidades (compatibles hacia atrás)
PATCH  - Correcciones de bugs (compatibles hacia atrás)
```

### Gestión de Versiones

```bash
# Ver versión actual
python scripts/bump_version.py

# Subir versión
python scripts/bump_version.py patch   # 1.5.1 → 1.5.2
python scripts/bump_version.py minor   # 1.5.2 → 1.6.0
python scripts/bump_version.py major   # 1.6.0 → 2.0.0

# Pre-releases
python scripts/bump_version.py prerelease  # 2.0.0 → 2.0.0-alpha.1
python scripts/bump_version.py finalize      # 2.0.0-alpha.1 → 2.0.0

# Establecer versión explícita
python scripts/bump_version.py 2.1.0

# Validar consistencia
python scripts/bump_version.py --validate
```

### Versiones Sincronizadas

La versión se mantiene consistente en:
- `VERSION` - Archivo fuente de verdad
- `scm/__init__.py` - `__version__`
- `pyproject.toml` - Metadatos del paquete

---

## 🔧 Carga de Configuración desde `config.json`

Los siguientes programas de Azure DevOps cargan configuración centralizada desde `scm/config.json`:

| Programa | Carga `config.json` | Usa `global.output_dir` | Notas |
|----------|---------------------|-------------------------|-------|
| `pipeline_cd_clone` | ✅ | ✅ | Ya funcionaba correctamente |
| `pipeline_cd_update_release` | ✅ (fix 1.7.1) | ✅ (fix 1.7.1) | Path corregido (2→3 niveles), backup_path y reportes usan `output_dir` |
| `health-probe-masive` | ✅ (fix 1.7.1) | ✅ (fix 1.7.1) | `config.py` ahora lee `azdo.*` y `global.output_dir` |
| `pipeline_updater` | ✅ (fix 1.7.1) | ✅ (fix 1.7.1) | `config.py` + `pipeline_updater.py` ahora leen `config.json` para PAT/org/project |
| `tools.py` (launcher) | ✅ (fix 1.7.2) | ✅ (fix 1.7.2) | `_OUTPUT_DIR` resuelto al inicio; defaults de tools 23/24/42/43, `log_command`, listados de backups/snapshots y mensajes usan `output_dir` |

### Submenús con CLI args (1.7.3)

Los siguientes programas ahora pueden ejecutarse con argumentos directos desde el launcher `tools.py`:

| Tool | Programa | Opciones del submenú |
|------|----------|---------------------|
| 40 | `health-probe-masive` | [1] Interactivo, [2] CLI args |
| 41 | `pipeline_updater` | [1] Interactivo, [2] Rollback, [3] Listar snapshots, [4] CLI args |
| 42 | `pipeline_cd_update_release` | [1] Interactivo, [2] Dry-run, [3] Listar backups, [4] CLI args |
| 43 | `pipeline_cd_clone` | [1] Interactivo, [2] CLI args |

### Prioridad de configuración

1. **Variables de entorno** (mayor prioridad)
2. **Argumentos CLI** (`--pat`, `--org`, `--project`, `--output`)
3. **`scm/config.json`** (`azdo.*` y `global.output_dir`)
4. **Valores por defecto** (menor prioridad)

### `global.output_dir`

Definido en `scm/config.json` sección `global.output_dir` (default: `"outcome"`). Se resuelve a ruta absoluta relativa a `scm/`. Todas las herramientas deben usar este valor para sus directorios de salida.

---

## 📜 Historial de Cambios

| Fecha | Versión | Descripción |
|-------|---------|-------------|
| 2026-12-23 | **1.9.148** | **Opción 59: `--chunk-size` particiona `branches_to_delete`** — archivos de máx. N repos (default 100, 0 = único) `branches_to_delete_<ts>_part<N>.json`, cada uno un input válido de la opción 55; el submenú pregunta el tamaño. cleanup v1.0.4, tools v1.8.65. Tests: +4 |
| 2026-12-23 | **1.9.147** | **Opción 59: `--emit-json` escribe 2 JSON** — `branches_to_delete_<ts>.json` (formato puro opción 55, input del procesador) + `release_branch_cleanup_summary_<ts>.json` (reporte completo con conteos y detalle por rama); el summary también se imprime en consola. cleanup v1.0.3. Tests: +4 |
| 2026-12-23 | **1.9.146** | **Opción 59: `--emit-json` reporte completo + summary** — el JSON ahora incluye metadata, `summary` con conteos (repos/ramas encontradas, kept, skipped, to_delete) y `branches_detail` por repo con acción de cada rama; `branches_to_delete` sigue siendo input válido de la opción 55 (test de compat con `normalize_spec`). El modo emit imprime el resumen. cleanup v1.0.2. Tests: +2 |
| 2026-12-23 | **1.9.145** | **Opción 59: submenú + `--emit-json` (formato opción 55)** — la opción 59 ahora tiene submenú en el launcher: [1] dry-run, [2] borrado, [3] generar JSON `branches_to_delete` con el mismo schema de la opción 55 (`--out` custom, `outcome/` default), [4] CLI. Fix: UTF-8 stdout para emojis en cp1252. cleanup v1.0.1, tools v1.8.64. Tests: +3 |
| 2026-12-23 | **1.9.144** | **Nueva opción 59 (azdo): Release Branch Cleanup** — `azdo_release_branch_cleanup.py` conserva las N ramas `release/release-*` más nuevas por repo (orden natural/semver, `--keep` default 2) y elimina las antiguas vía Update Refs API; scope `--repos all` o csv, protege `isLocked`/`defaultBranch`, dry-run por defecto (`--apply`/`--yes`), escaneo paralelo, export JSON+HTML. v1.0.0, tools v1.8.63. Tests: +17 |
| 2026-12-22 | **1.9.143** | **Opción 58: summary + comentario de commit** — al finalizar genera `outcome/ci_yaml_update_<ts>.md` (stats por archivo) e imprime el comentario de commit sugerido listo para copiar (`chore(ci-yaml): ...` + lista de archivos). v1.0.2. Tests: +4 |
| 2026-12-21 | **1.9.142** | **Setup wizard: org vacía y validación de skip** — Enter vacío en "Organization name" generaba `organization_url` roto (`dev.azure.com/` sin org) → ahora re-pregunta y `validate` lo rechaza; el validador ya no marca como error los `<TU_*>` de secciones deshabilitadas/skippeadas, y skip deja `enabled: false` (el resumen ✅ de AWS/Dashboard era engañoso). setup v1.8.34. Tests: +5 |
| 2026-12-21 | **1.9.141** | **Fix azdo: org malformada en config** — `organization_url` sin nombre de org ("https://dev.azure.com/") rompía todas las tools ("no se pudieron obtener repositorios" en opción 55); launcher y `azdo_branches_to_delete` reconstruyen la URL desde `azdo.organization`. tools v1.8.62, branches_to_delete v1.0.1 |
| 2026-12-21 | **1.9.140** | **Opción 58: resolución robusta de paths** — `--repo-root` relativo ahora funciona desde el launcher (cwd `scm/azdo`) y cualquier subcarpeta (fallback a sibling del toolbox por spec y basename); `--files` resuelve nombres de pipeline sin path (`**/*token*.yml`, quita `-CI`). v1.0.1. Tests: +2 |
| 2026-12-21 | **1.9.139** | **Nueva opción 58 (azdo): CI YAML Updater local** — `azdo_ci_yaml_update.py` edita en lote `.yml` de pipelines CI del repo local de definiciones (pide `--repo-root`/`--files` si faltan): remueve lo que está entre `parameters:` y `component:` (condicionales `${{ if/else }}` de scArtifactRegistry, anidados incluidos) y reasigna `harborProject` a `cadena_de_suministros`. Dry-run con diff por default, `--apply` en sitio. v1.0.0. Tests: +18 |
| 2026-12-17 | **1.9.133** | **Opción 57 fase 4: `extends` + `inputs` en perfiles** — herencia de perfiles por `profile.extends` (merge recursivo, override por check.id, ciclos detectados) e inputs parametrizados `$(input.*)` resueltos en args/assert/fix (`--set`/`--inputs` override). Semilla `springboot-generic-gcp.yaml` + ejemplo gate CI. profile_check v1.0.1. Tests: +9 |
| 2026-12-17 | **1.9.132** | **Nueva opción 57 (azdo): Release Profile Check** — `azdo_release_profile_check.py` valida un Release ID contra un `profile_*.yaml` de `scm/azdo/profiles/` (opción 56): match rankea perfiles → menú, require_stages → no-aplicable (exit 3), checks sobre 12 fuentes (vars release/def/env, validator_log, tasks, artifacts, PR, properties, inspection_rules, comparativo, folio), score % + fix por falla, `--fix-template` → yaml opción 42. v1.0.0. Tests: +46 |
| 2026-12-17 | **1.9.131** | **Nueva opción 56 (azdo): Release Profile Generator** — `azdo_release_profile_generate.py` analiza un Release ID golden y emite `profile_<app>.yaml` (match + checks inferidos + fix) en `outcome/`/`scm/azdo/profiles/`; vars vacías/per-env → warnings. Insumo de la futura opción 57 (validador). v1.0.0. Tests: +22 |
| 2026-12-16 | **1.9.130** | **Opción 55 (azdo): Branches To Delete Resolver** — `azdo_branches_to_delete.py` genera el JSON `branches_to_delete` (repo + ramas → `commit_id`/`objectId`) input para borrar ramas vía Update Refs API; `refs?filter=heads/` en una llamada por repo, `--repo`/`--branches`, spec multi-repo `--input`, `--strict`. Tests: +17 |
| 2026-12-16 | **1.9.129** | **Terminal: `healthcheck/test-nettools.sh`** — `kubectl run` pod `jrecord/nettools` (ns `oms`) con loop de 50 peticiones curl inline en el `bash -c` (sin archivos externos): `OK`/`FAIL` + código + latencia por petición y conteo final; vars `URL` y `RESOLVE` (`curl --resolve host:443:ip`, fija IP conservando SNI/Host) |
| 2026-12-08 | **1.9.128** | **Opción 44 (azdo): scope env↔release elegible** — captura: `env:<stg>` coloca el valor scope environment (coma = varios stages), `g` = release; editor (`e`/`v`): `g` mueve a release, `env:<stg>`/`env` mueve a env (validado); `--set VAR=env:STG:VALUE`; `simplify_scope_rules` no consolida vars con scope env explícito. remediator v1.0.7. Tests: +10 |
| 2026-12-08 | **1.9.127** | **main.py: arranque más rápido II — rich lazy + preload de textual en hilo** — `import main` 1.2s→0.18s (rich ya no se importa a nivel módulo: placeholders + `_init_rich()` solo en la ruta clásica); `import tui.app` (textual ~2s) se precarga en hilo daemon solapado con el init. Total hasta UI ~4.2s→~2.6s warm; splash visible en ~0.25s. main v1.8.41 |
| 2026-12-08 | **1.9.126** | **main.py: startup más rápido** — `_wizard_needed()` decide sin cargar `setup.wizard` (~0.8s → ~13ms: `setup/__init__` lo importa eagerly con todos los steps); splash visible antes de `import textual` (el framework ~1-4.5s dominaba el arranque). main v1.8.40 |
| 2026-12-08 | **1.9.125** | **Opción 48 (azdo): stage validador 'Validator'/'Validador'** — mismo fix de la 50: `--validator-stage` lista por coma (default `Validator,Validador`) + `stage_env_any`. (Opción 47 no consulta stage validador — sin cambio). validator v1.0.10. Tests: +3 |
| 2026-12-08 | **1.9.124** | **Opción 50 (azdo): stage validador 'Validator'/'Validador'** — `--validator-stage` acepta lista por coma (default `Validator,Validador`), `stage_env_any` usa el primero que exista; tasks snapshot cubre ambos nombres. diagnostic v1.8.33. Tests: +4 |
| 2026-12-05 | **1.9.123** | **Opción 44 (azdo): fix consolidación env→release exige mismo valor** — stage con la var env a valor DISTINTO ya no cuenta como cubierto (def 3361: QA `*-qa` vs Staging `*-stag` colapsaba con 3 reglas); valor distinto bloquea + nota manual. remediator v1.0.6. Tests: +3 |
| 2026-12-05 | **1.9.122** | **Opción 44 (azdo): reglas con variable nombrada entran a captura** — violaciones como `BRANCH_CONFIG` (`branchConfig` no autorizada) ya no iban solo a manual: entran a `pending` y admiten valor env, `g`/`release:<v>` → regla `scope=release`, `e` eliminar, `i` manual; nivel pipeline → regla release. remediator v1.0.5. Tests: +6 |
| 2026-12-05 | **1.9.121** | **Opción 44 (azdo): captura de valores puede colocar scope release** — comando `g` o sintaxis `release:<valor>` en la captura interactiva → una sola regla `scope=release` (dedupe); `--set VAR=release:valor` no-interactivo; se conserva en rebuilds r/c. remediator v1.0.4. Tests: +3 |
| 2026-12-05 | **1.9.120** | **Opción 44 (azdo): consolidación env→release exige cobertura** — `simplify_scope_rules` solo colapsa si **todo stage funcional** tiene regla colapsable o la var env (env > release); exentos `SCM Inspection`/`Validator`/`Validador`/`Rollback`. Sin cobertura → reglas env se conservan + nota en `manual`. remediator v1.0.3. Tests: +3 |
| 2026-12-05 | **1.9.119** | **Opción 54 (azdo): patrón `GSA`/`KSA`** — vars no-secretas con GSA/KSA en el nombre se seleccionan en todas las sub-opciones con su valor real. secret_yaml_manager v1.0.15 |
| 2026-12-04 | **1.9.118** | **Opción 44 (azdo): consolidación env-scope → scope release** — N reglas `add`/`update` environment con el mismo valor se colapsan en una sola `scope=release` (`simplify_scope_rules`, post-pass en `build_actionables` — cubre paridad, contenido, `--set`, `--tbd` y captura interactiva). No colapsa con valores distintos por stage, cuando la copia env existente necesita cambiar atributos (valor/isSecret/allowOverride), ni `remove`. Var existente a nivel release: mismo valor → env omitidas; otro → `update`. Aplica a `update.variables` (def) y `update.global_vars` (release). remediator v1.0.2. Tests: +10 (125 módulo) |
| 2026-12-04 | **1.9.117** | **Opción 45 (azdo): Comparación 3 — manifiesto vs cluster vivo** — `--live-diff` opt-in difiere el manifiesto del release contra el estado real de GKE (`kubectl get -o yaml` por objeto): `LIVE_MISSING`/`LIVE_NOT_MANAGED` HIGH, `LIVE_SPEC_DIFFERS` MEDIUM, `LIVE_REPLICAS_DIFF`/`LIVE_CHECK_ERROR`/`LIVE_EXTRA_GONE` LOW/INFO. Cluster resuelto por args > pistas en los logs del release (`get-credentials`, `gke_*`) > config.json > `gcloud` (cluster único). Nueva columna Live en tabla de objetos y resumen, bloque Comparación 3 en consola y HTML. manifest_drift v1.0.10, tools v1.8.56. Tests: +17 (118 módulo) |
| 2026-12-04 | **1.9.116** | **GCP opción 1: fix visual de la pestaña 🧪 Shift-Left** — el reporte embebido mostraba un `<h1>` gigante con las 12+ claves `proyecto · cluster`; ahora las etiquetas son compactas `equipo-env` (`cs-wms-dev`, `oms-qa`, con `·NN` solo en colisiones) vía `_shiftleft_label`. En el builder (v1.0.1): `makeChart` usa `Object.keys(D)` en vez de `['dev','qa','stag']` hardcodeado (las gráficas CPU/MEM fallaban con claves arbitrarias) y `filterPods` usa `dataset.env.includes()`. dashboard v1.7.72. Tests: +1 |
| 2026-12-03 | **1.9.115** | **GCP opción 1: pestaña 🧪 Shift-Left en el dashboard HTML** — `generate_gcp_dashboard.py` embebe el reporte completo de la opción 26 (`build_html` del builder cargado por ruta) dentro de un `<iframe srcdoc>` aislado del CSS del dashboard; se alimenta de `data.<proyecto>.shift_left` del JSON exportado (clusters → `proyecto · cluster`). Sin `--shift-left` muestra aviso. dashboard v1.7.71. Tests: +4 |
| 2026-12-03 | **1.9.114** | **GCP opción 1: el launcher ahora ofrece el enriquecimiento Shift-Left** — `--shift-left` se registra en `TOOLS["1"].args` y `tools.py` muestra el prompt `¿Incluir análisis Shift-Left? (pods, eventos K8s, errores Cloud Logging) (s/n) [n]` al ejecutar la opción 1; al activarse también pregunta `--shift-left-hours` (default 6) y `--namespace` (vacío = todos). Antes el flag era opt-in pero el launcher nunca lo pasaba, así que el enriquecimiento no era visible desde el menú. tools v1.8.37 |
| 2026-12-03 | **1.9.113** | **GCP opción 26: selección de proyectos idéntica a la opción 1** — el launcher ahora registra `--project`/`--multi-project` para la opción 26 y muestra el prompt `Equipos disponibles:` **antes** de ejecutar el script (mismo flujo que `gcp_monitor`); dentro del script el listado pasa a formato plano `EQUIPO: p1, p2, ...`, el **sistema se deriva del equipo elegido** (el menú de sistemas solo queda como último recurso) y los ambientes faltantes se autocompletan desde el equipo en `config.json`. Advertencia si se mezclan equipos. shift_left_dashboard v1.0.2, tools v1.8.36. Tests: +4 |
| 2026-12-03 | **1.9.112** | **GCP opción 26: selección de proyectos matricial + fix menú sistema** — el menú ahora acepta el nombre/alias del sistema (no solo 1-4) y la selección de proyectos es una matriz **equipo × ambiente** desde `config.json` al estilo de la opción 1 (equipo del sistema preseleccionado; alias, `manual` o IDs por coma). Fallback de `--config` relativo a `scm/config.json`. shift_left_dashboard v1.0.1. Tests: +6 |
| 2026-12-03 | **1.9.111** | **GCP: opción 26 Shift-Left Multi-Env Dashboard + opción 1 enriquecida** — nuevo folder `gcp/shift-left/` (port a Python del dashboard multi-ambiente, misma spec de reporte) y `--shift-left` opt-in en `gcp_monitor` (severidad por pod, eventos K8s, errores Cloud Logging, eficiencia vs requests, recomendaciones del catálogo → tablas + plan de trabajo). gcp_monitor v1.9.1, tools v1.8.35. Tests: +35 |
| 2026-12-03 | **1.9.110** | **Opción 54 (azdo): patrón `USER` + Excel por defecto** — vars no-secretas con USER en el nombre se seleccionan en todas las sub-opciones; el export ahora emite JSON+HTML+**xlsx** por ejecución. secret_yaml_manager v1.0.14 |
| 2026-12-03 | **1.9.109** | **Opción 54 (azdo): spinner + barra de progreso en fases largas** — `Progress` Rich (spinner+barra+contador+elapsed) en carga de definiciones, escaneo de archivos y coverage (vía `as_completed`); el resumen "Cobertura por dimensión" ya se imprime al final. secret_yaml_manager v1.0.13 |
| 2026-12-03 | **1.9.108** | **Opción 54 (azdo): vars no-secretas por nombre + valores reales** — además de `isSecret`, entran vars con `PASS/PASSWORD/PWD/TOKEN/API/KEY` en el nombre con su valor real (plano en `stringData:`, **base64** en `data:`); las secretas siguen con `''`. secret_yaml_manager v1.0.12. Tests: +3 |
| 2026-12-03 | **1.9.107** | **Opción 54 (azdo): export JSON+HTML por ejecución** — cada opción persiste resultados vía `ExportManager.export_default` → `azdo_secret_yaml_<accion>_<ts>.{json,html}` en `outcome/` con stats y tabla filtrable (patrón de las demás tools). secret_yaml_manager v1.0.11. Tests: +1 |
| 2026-12-03 | **1.9.106** | **Opción 54 (azdo): columna REPOSITORIO + reporte full-project** — REPOSITORIO (repo Git del artifact) en todas las tablas; la opción 4 ya no pide definitionIds — lista todos los pipelines CD del proyecto (paginación `x-ms-continuationtoken`); `load_contexts`/`coverage_report` paralelos (8 workers, >4 defs) y omisiones colapsadas a conteo. secret_yaml_manager v1.0.10. Tests: +2 |
| 2026-12-03 | **1.9.105** | **Opción 54 (azdo): `metadata.namespace` + `data:` en secret.yaml** — el `secret.yaml` toma `metadata.namespace` de la variable `artifact.namespace` del CD (o se pregunta/`--namespace`); vars con `PASS`/`PASSWORD`/`TOKEN` van a `data:` y el resto a `stringData:`; merge sin overwrite en ambas secciones; validación y cobertura cuentan las dos. Fix integrado: repo Git del artifact leído de `definitionReference.definition.name` (export real def 2748) + fallback `alias`. secret_yaml_manager v1.0.9. Tests: +8 |
| 2026-12-02 | **1.9.104** | **Opción 53 (azdo): PR Abandoner** — `azdo_pr_abandoner.py` abandona PRs por `--pr-ids` (csv) vía `PATCH status=abandoned` por repo (AzDO no permite delete; el abandonado es reactivable); skipped/not-found/dry-run/yes + export JSON/HTML. **Opción 1b**: `--branches` default `all`, nueva columna **Días** (antigüedad) y orden descendente; **fix crítico** del paginado `$skip`→`x-ms-continuationtoken` (el endpoint ignoraba `$skip` → bucle infinito) → 101 PRs en 19.1s. analyzer v1.8.34, abandoner v1.0.0, tools v1.8.55. Tests: +11 |
| 2026-12-01 | **1.9.103** | Perf opción 1 azdo (PR Master Checker): escaneo full-project >300s → ~25s — sustituye ~5 llamadas `searchText`/repo + detalle de todos los candidatos (~650 GETs) por 1 listado paginado de defs con `$expand=environments` (~3 llamadas), scoring local, detalle solo top-5/repo y `requests.Session` keep-alive. Validado en vivo (2776 repos, 69 PRs activos). pr_master_checker v1.8.33. Tests: +7 |
| 2026-12-01 | **1.9.102** | Terminal opción 7 (límites GKE): ahora pide proyecto(s) GCP como la opción 1 de GCP — prompt con equipos de `config.json` (`gcp.service_accounts_reporter.projects`), alias equipo/ambiente (`WMS`, `qa`), `ALL` o IDs por coma; vacío = todo `config.env`. El script filtra `CLUSTERS` por el `PROJECT_ID` (2º campo) y proyectos sin entradas se descubren con `gcloud container clusters list` (ya no es obligatorio listar cada clúster en config.env). Helpers reusados vía importlib (sin duplicar). terminal tools v1.8.37, terminal README 1.0.11. Tests: +6 |
| 2026-12-01 | **1.9.101** | Terminal opción 7 (límites GKE): fix `config.env: No such file or directory` — `deployments_info.sh` usaba rutas relativas al CWD pero el launcher corre `bash <path>` desde su propio CWD. Ahora resuelve `SCRIPT_DIR` desde `BASH_SOURCE` (patrón de `inspection_errors.sh`) y las salidas caen en `<outcome>/check_cluster_memory_cpu_limits/` en vez del CWD. terminal README 1.0.10. Tests: +5 |
| 2026-12-01 | **1.9.100** | **Fix "remediators no actualizan el release"** (validado en vivo vs release 64546): el PUT de release sí persiste `variables`/`environments[].variables`/`deployPhasesSnapshot`; el fallo era `update.variable_groups` — la API no admite cambios de VGs en releases ya creados (VS403015/16/23) y una regla VG **tiraba todo el PUT**. Ahora el engine las reporta como error sin meterlas al payload (el resto sí aplica) y la opción 52 ya no las emite en el template release (definition-only → release nuevo). Fix extra: `value: null` → `''` (antes escribía literal `"None"`); `show_changes` render de `key` int. update_release v1.8.35, validator v1.0.1, inspection v1.0.1. Tests: +3 |
| 2026-12-01 | **1.9.99** | **Opción 52 (azdo): SCM Validator Remediator** — `scm_validator_remediator.py` descubre fallos del stage `Validador` desde los logs del último deploy (retrocede a intentos fallidos); parser de `##[error]`/`##vso[task.logissue]`/líneas planas con catálogo de firmas → `update.tasks` (`inputs.secureFile`), `update.variables` y `update.variable_groups` (vincular VG proveedor — soporte `add` nuevo en ambos engines 41/42, antes solo remove). Templates `pipe_cd_validator_fix_*`/`release_validator_fix_*` en outcome/; `--target`, `--redeploy`, `--secure-file`, `--vg`. v1.0.0, pipeline_updater v1.8.37, update_release v1.8.34, tools v1.8.53. Tests: +32 |
| 2026-11-30 | **1.9.98** | Instalador `install-devops-tools.sh` (Terminal 8): nuevo paso que instala el núcleo TUI (`rich`/`textual`/`requests`/`pyyaml`) + **todos** los `requirements*.txt` del repo; detecta PEP 668 (`EXTERNALLY-MANAGED`, Ubuntu ≥23.04) → `--user --break-system-packages`. Causa raíz del "no les carga la TUI": `pip install` plano abortaba vía `set -e` y `_ensure_textual()` fallaba en silencio → menú clásico. `_ensure_textual()` ahora reintenta con esos flags. main.py v1.8.39. Tests: +2 |
| 2026-11-30 | **1.9.97** | Fix CI (12 tests fallando): tests TUI ahora instancian `ToolboxApp(driver_class=HeadlessDriver)` — `App.__init__` resolvía `LinuxDriver` eagerly y su `import tty` top-level no existe en el proceso de tests del runner (ni en Windows); `ToolboxApp.__init__` acepta `driver_class` opcional. Además `test_releases_table_inprogress_amarillo` usaba `createdOn` fijo 2026-10-15 (>30 días → fila `dim` combinaba SGR `2;33` en vez de `33` puro); ahora usa `createdOn` relativo a `now`. tui v1.0.10 |
| 2026-11-30 | **1.9.96** | Tool 41: `when` (condición atómica por regla) y `old_value` (precondición por campo, antes solo documental) en `update.tasks`/`stages`/`artifacts`/`triggers` fields; omitidos en `skipped` sin PUT. Nuevo template `pipe_cd_update_task_kubectl_remove_secret.yaml`. pipeline_updater v1.8.36. Tests: +16 |
| 2026-11-30 | **1.9.95** | **Opción 51 (azdo): CD Variable Audit** — nueva tool `azdo_cd_variable_audit.py`: vars definidas (release/stage/variableGroups) vs usadas (`$(x)`, `#{x}#`, `variables['x']` en inputs/conditions) vs último release efectivo; detecta vars sin uso, refs sin definición, tokens `#{x}#`/`$(x)`/`{{x}}` sin renderizar y `variable not found` en logs de replacetokens. Flags `--stage-name`, `--all-stages`, `--no-logs`. azdo_cd_variable_audit v1.0.0. Tests: 50 |
| 2026-11-30 | **1.9.94** | Tool 41: fix template `pipe_cd_remove_variable_tuSecret.yaml` — `scope: "*"` → `scope: "release"` (cualquier scope ≠ `environment` se trata como `release`); `search.variables` usa el nombre real `tuSecret`. Tests: 4 |
| 2026-11-27 | **1.9.93** | Tool 41: nuevo template `pipe_cd_remove_variable.yaml` — elimina variables de pipelines CD via `action: "remove"` (scope `release` y `environment` con `stage` exacto) |
| 2026-11-27 | **1.9.92** | Tool 41 (pipeline_updater): `replace_agent_pools` con filtro de stages — formato estructurado `mappings` + `stages` (name/wildcards/pattern regex, semántica de `search.stages`); el formato plano sigue aplicando a todos los stages. Templates `pipe_cd_replace_agent_pools_{all,stages}.yaml`. pipeline_updater v1.8.35 |
| 2026-11-25 | **1.9.91** | Opción 15: separación 2-archivos — inventario principal sin `taskContent_*`/`tasksContentPerStage_*` (xlsx ~6k→~150 columnas); detalle por task solo en `cd_detailed_tasks_*` |
| 2026-11-25 | **1.9.90** | Opción 15: fix `PermissionError` en hoja Charts (save a temp+replace con retry, DrvFS); Charts se omite en datasets >2M celdas (evita recargar el workbook entero) |
| 2026-11-25 | **1.9.89** | Fix OOM xlsx (exit -9): `export_excel` escribe en modo write-only sobre 2M celdas — memoria constante, beneficia a todos los tools |
| 2026-11-24 | **1.9.88** | Opción 15: `taskContent_<stage>_<N>` — cada task del stage en columna propia (una fila por pipeline, sin mega-celdas) |
| 2026-11-24 | **1.9.87** | Opción 15: fix "colgado" — xlsx de tasks se omite >20k filas (`--tasks-excel` lo fuerza); CSV/JSON siempre |
| 2026-11-24 | **1.9.86** | Opción 15: fix warning Excel — celdas >32k se truncan con `…[truncated]` solo en xlsx; JSON/CSV completos |
| 2026-11-24 | **1.9.85** | Opción 15: `tasksContentPerStage_<stage>` — cada task del stage como `Nombre@ver{input=valor}` con `$(var)` resueltas |
| 2026-11-24 | **1.9.84** | Opción 15: resuelve `$(var)` de inputs de tasks (groups + def + release + stage) en `inputRes_<key>`/`inputsResolvedJson` |
| 2026-11-24 | **1.9.83** | Opción 15: inventario por task — `cicd_inventory_cd_detailed_tasks_*` con atributos + `input_<key>` de cada workflowTask |
| 2026-11-24 | **1.9.82** | Opción 15: atributos de tasks por stage (`taskNamesPerStage_`, `taskVersionsPerStage_`, `taskDetailPerStage_`) desde `workflowTasks` — marca ` [disabled]` |
| 2026-11-24 | **1.9.81** | Fix TUI ausente en descargas nuevas: `textual` agregado a pyproject deps + `_ensure_textual()` auto-instala en `_try_run_tui()` (antes caía al menú clásico si `rich` ya estaba instalado) |
| 2026-11-23 | **1.9.80** | Terminal opción 11: `gke-failed-pods-scaler.sh` (antes `gestor_pods_diario.sh`) — pods con falla activa → escalar a cero; clústeres descubiertos del kubeconfig, bitácora a outcome |
| 2026-11-09 | **1.9.79** | Opción 15: columnas de agentes por stage (`agents` + `agentPerStage_<stage>`) en CD Detailed Inventory |
| 2026-11-08 | **1.9.78** | Cache de inventories AzDO scoped por proyecto (filename + metadata.project) — evita reusar cache de otro proyecto |
| 2026-11-08 | **1.9.77** | Setup wizard hidrata `azdo.projects` (proyectos adicionales coma-separados) |
| 2026-11-08 | **1.9.76** | Multi-proyecto AzDO: `azdo.projects` (lista) en config.json + selector en launcher + `AZDO_PROJECTS` env; `cicd_inventory` lee proyectos desde config |
| 2026-06-19 | **1.6.12** | Interactive live search with fuzzy matching, real-time filtering, cross-platform support |
| 2026-06-19 | **1.6.11** | Multiple Release IDs support, case-insensitive confirmation, Rich integration |
| 2026-06-18 | **1.6.10** | Azure DevOps Pipeline Updater & Rollback System + Config consolidado |
| 2026-06-09 | **1.6.9** | KPI Analyzer: Sistema completo de análisis DevSecOps con dashboards |
| 2026-06-04 | **1.6.8** | Ver historial completo en [README.version.md](../README.version.md) |
| 2026-09-09 | **1.7.8** | UpdateEngine: soporte para action add/update/remove en variables (scope Release) + template pipe_cd_add_variable_datadogscriptpermision.yaml |
| 2026-09-08 | **1.7.7** | Template pipe_cd_reorder_5: exact_match true para excluir pipelines sin los 5 stages exactos |
| 2026-09-08 | **1.7.6** | Fix dry-run: ParallelExecutor ahora respeta flag dry_run (skip snapshot, skip PUT a AzDO); merge template dry_run option con CLI flag |
| 2026-09-08 | **1.7.5** | pipeline_updater: trigger after_stage en stages existentes (preserva artifact filters) + template pipe_cd_reorder_5_scm_dev_qa_valid_prod_after_scm.yaml |
| 2026-09-08 | **1.7.4** | Eliminar org/project/pat hardcoded de TOOLS defaults y fallbacks; todo proviene de config.json |
| 2026-09-08 | **1.7.3** | Submenús CLI args: health-probe-masive (40), pipeline_cd_clone (43), pipeline_updater (41) ahora aceptan argumentos directos |
| 2026-09-08 | **1.7.2** | Fix tools.py: _OUTPUT_DIR desde config.json para defaults, log_command, backups/snapshots listing y mensajes |
| 2026-09-08 | **1.7.1** | Fix config loading: health-probe-masive, pipeline_cd_update_release, pipeline_updater ahora cargan scm/config.json y usan global.output_dir |

---

## Autor

**Harold Adrian**
