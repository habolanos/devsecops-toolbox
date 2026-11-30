#!/bin/bash

set -euo pipefail

echo "============================================================"
echo " DevOps Toolkit Installer - Ubuntu / WSL: devsecops-toolbox"
echo "============================================================"

export DEBIAN_FRONTEND=noninteractive

echo "[1/11] Installing base packages..."

sudo apt-get update
sudo apt --fix-broken install
sudo apt-get install -y \
  ca-certificates \
  curl \
  wget \
  gnupg \
  apt-transport-https \
  software-properties-common \
  git \
  unzip \
  zip \
  jq \
  python3 \
  python3-pip \
  python3-venv \
  pipx \
  nodejs \
  kubectx \
  golang-go \
  rustc \
  cargo

echo "[2/11] Configuring pipx..."

pipx ensurepath || true
export PATH="$HOME/.local/bin:$PATH"

if ! grep -q 'HOME/.local/bin' "$HOME/.bashrc" 2>/dev/null; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
fi

echo "[3/11] Installing Python requirements (TUI + toolbox tools)..."

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

PIP_FLAGS=()
# --user solo fuera de venv (pip lo rechaza dentro de un entorno virtual)
if [ -z "${VIRTUAL_ENV:-}" ]; then
    PIP_FLAGS+=(--user)
fi
# Ubuntu >=23.04 marca el entorno como externally-managed (PEP 668):
# pip rechaza instalar fuera de un venv salvo con --break-system-packages.
if ls /usr/lib/python3*/EXTERNALLY-MANAGED >/dev/null 2>&1; then
    PIP_FLAGS+=(--break-system-packages)
fi

# Núcleo mínimo del launcher y la TUI (garantizado aunque el repo no esté completo)
python3 -m pip install "${PIP_FLAGS[@]}" --upgrade \
  "rich>=13.0.0" "textual>=8.2.0,<9.0" "requests>=2.28.0" "pyyaml>=6.0"

# Todos los requirements*.txt del repo (cada tool puede declarar los suyos)
if [ -d "$REPO_ROOT/scm" ]; then
    while IFS= read -r req_file; do
        echo "  -> ${req_file#"$REPO_ROOT"/}"
        if ! python3 -m pip install "${PIP_FLAGS[@]}" --upgrade -r "$req_file"; then
            echo "  WARN: fallo $req_file (se continua)"
        fi
    done < <(find "$REPO_ROOT" -type f -name "requirements*.txt" | sort)
fi

echo "[4/11] Configuring Google Cloud repository..."

sudo mkdir -p /usr/share/keyrings

curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg \
  | sudo gpg --dearmor --yes \
  -o /usr/share/keyrings/cloud.google.gpg

echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
  | sudo tee /etc/apt/sources.list.d/google-cloud-sdk.list >/dev/null

sudo apt-get update

echo "[5/11] Installing gcloud, kubectl and GKE auth plugin..."

sudo apt-get install -y \
  google-cloud-cli \
  google-cloud-cli-gke-gcloud-auth-plugin \
  kubectl

echo "[6/11] Installing Helm..."

curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash

echo "[7/11] Installing K9s..."

ARCH=$(dpkg --print-architecture)

case "$ARCH" in
  amd64)
    K9S_PACKAGE="k9s_linux_amd64.deb"
    ;;
  arm64)
    K9S_PACKAGE="k9s_linux_arm64.deb"
    ;;
  *)
    echo "Unsupported architecture: $ARCH"
    exit 1
    ;;
esac

curl -fsSL \
  "https://github.com/derailed/k9s/releases/latest/download/${K9S_PACKAGE}" \
  -o "/tmp/${K9S_PACKAGE}"

sudo apt-get install -y "/tmp/${K9S_PACKAGE}"

rm -f "/tmp/${K9S_PACKAGE}"

echo "[8/11] Installing PowerShell..."

source /etc/os-release

curl -fsSL \
  "https://packages.microsoft.com/config/ubuntu/${VERSION_ID}/packages-microsoft-prod.deb" \
  -o /tmp/packages-microsoft-prod.deb

sudo dpkg -i /tmp/packages-microsoft-prod.deb
rm -f /tmp/packages-microsoft-prod.deb

sudo apt-get update
sudo apt-get install -y powershell

echo "[9/11] Installing AWS CLI v2..."

case "$ARCH" in
  amd64)
    AWS_ARCH="x86_64"
    ;;
  arm64)
    AWS_ARCH="aarch64"
    ;;
esac

curl -fsSL \
  "https://awscli.amazonaws.com/awscli-exe-linux-${AWS_ARCH}.zip" \
  -o /tmp/awscliv2.zip

unzip -q -o /tmp/awscliv2.zip -d /tmp
sudo /tmp/aws/install --update
rm -rf /tmp/awscliv2.zip /tmp/aws

echo "[10/11] Installing Azure CLI..."

curl -fsSL https://aka.ms/InstallAzureCLIDeb | sudo bash

echo "[11/11] Validating installations..."

echo
printf "%-25s %s\n" "TOOL" "VERSION"
printf "%-25s %s\n" "------------------------" "----------------------------------------"

printf "%-25s %s\n" "gcloud" "$(gcloud version 2>/dev/null | head -1 || echo FAILED)"
printf "%-25s %s\n" "kubectl" "$(kubectl version --client 2>/dev/null | head -1 || echo FAILED)"
printf "%-25s %s\n" "GKE Auth Plugin" "$(gke-gcloud-auth-plugin --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "kubectx" "$(kubectx --version 2>/dev/null || echo INSTALLED)"
printf "%-25s %s\n" "kubens" "$(command -v kubens 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Helm" "$(helm version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "k9s" "$(k9s version --short 2>/dev/null | head -1 || echo INSTALLED)"
printf "%-25s %s\n" "jq" "$(jq --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Python" "$(python3 --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "pip" "$(python3 -m pip --version 2>/dev/null | cut -d' ' -f1-2 || echo FAILED)"
printf "%-25s %s\n" "pipx" "$(pipx --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Python rich" "$(python3 -c 'import rich; print(rich.__version__)' 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Python textual" "$(python3 -c 'import textual; print(textual.__version__)' 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Node.js" "$(node --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "npm" "$(npm --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Go" "$(go version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Rust" "$(rustc --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Cargo" "$(cargo --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "Git" "$(git --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "PowerShell" "$(pwsh --version 2>/dev/null || echo FAILED)"
printf "%-25s %s\n" "AWS CLI" "$(aws --version 2>/dev/null | cut -d' ' -f1 || echo FAILED)"
printf "%-25s %s\n" "Azure CLI" "$(az --version 2>/dev/null | head -1 || echo FAILED)"

echo
echo "============================================================"
echo " 🚀 DevSecOps Toolbox"
echo "============================================================"
echo
echo "This installer is part of DevSecOps Toolbox:"
echo "A practical collection of DevOps, Cloud, Kubernetes and"
echo "DevSecOps tools, scripts and utilities for engineers."
echo
echo "⭐ If this project is useful to you, consider starring it:"
echo
echo "   https://github.com/habolanos/devsecops-toolbox"
echo
echo "Contributions, feedback and improvements are welcome."
echo
echo "============================================================"
echo " Installation completed successfully"
echo "============================================================"
echo
echo "Run:"
echo "  source ~/.bashrc"
source ~/.bashrc