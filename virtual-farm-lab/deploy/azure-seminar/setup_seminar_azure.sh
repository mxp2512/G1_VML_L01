#!/usr/bin/env bash
set -euo pipefail

# Cai dat k3d + Knative Serving + build image local + deploy Seminar len Azure VM.
# Su dung: ./setup_seminar_azure.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VFL_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
CLUSTER_NAME="vfl-seminar"
KNATIVE_VERSION="${KNATIVE_VERSION:-v1.14.0}"
IMAGE="vfl-app:azure-local"

echo "=== [1/6] Kiem tra kubectl va k3d ==="
if ! command -v kubectl >/dev/null 2>&1; then
  KUBECTL_VER="$(curl -L -s https://dl.k8s.io/release/stable.txt)"
  curl -LO "https://dl.k8s.io/release/${KUBECTL_VER}/bin/linux/amd64/kubectl"
  sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl
  rm -f kubectl
fi

if ! command -v k3d >/dev/null 2>&1; then
  curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash
fi

echo "=== [2/6] Tam dung compose.azure.yml (neu dang chay) de danh RAM ==="
if docker compose version >/dev/null 2>&1 && [[ -f "${VFL_DIR}/compose.azure.yml" ]]; then
  docker compose -f "${VFL_DIR}/compose.azure.yml" down >/dev/null 2>&1 || true
fi

echo "=== [3/6] Tao cum k3d '${CLUSTER_NAME}' (cong loopback 127.0.0.1:8088) ==="
if k3d cluster list | grep -qw "$CLUSTER_NAME"; then
  k3d cluster start "$CLUSTER_NAME" >/dev/null 2>&1 || true
else
  k3d cluster create "$CLUSTER_NAME" \
    --port "127.0.0.1:8088:80@loadbalancer" \
    --k3s-arg "--disable=traefik@server:0" \
    --wait
fi
kubectl config use-context "k3d-${CLUSTER_NAME}" >/dev/null

echo "=== [4/6] Cai Knative Serving + Kourier (${KNATIVE_VERSION}) ==="
kubectl apply -f "https://github.com/knative/serving/releases/download/knative-${KNATIVE_VERSION}/serving-crds.yaml"
kubectl wait --for=condition=Established --all crd --timeout=90s
kubectl apply -f "https://github.com/knative/serving/releases/download/knative-${KNATIVE_VERSION}/serving-core.yaml"
kubectl apply -f "https://github.com/knative-sandbox/net-kourier/releases/download/knative-${KNATIVE_VERSION}/kourier.yaml"

kubectl -n knative-serving wait --for=condition=Ready pod --all --timeout=180s
kubectl -n kourier-system wait --for=condition=Ready pod --all --timeout=180s

kubectl patch configmap/config-network -n knative-serving --type merge \
  --patch '{"data":{"ingress-class":"kourier.ingress.networking.knative.dev"}}'
kubectl patch configmap/config-domain -n knative-serving --type merge \
  --patch '{"data":{"127.0.0.1.sslip.io":""}}'
kubectl patch configmap/config-deployment -n knative-serving --type merge \
  --patch '{"data":{"registries-skipping-tag-resolving":"ko.local,dev.local,docker.io,index.docker.io"}}'

echo "=== [5/6] Build Docker image va nap vao k3d ==="
docker build -t "$IMAGE" "$VFL_DIR"
k3d image import "$IMAGE" -c "$CLUSTER_NAME"

echo "=== [6/6] Deploy Knative FaaS & Traditional Always-on ==="
kubectl create namespace virtual-farm-lab --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f "${SCRIPT_DIR}/knative-faas.yaml"
kubectl apply -f "${SCRIPT_DIR}/traditional-worker.yaml"
kubectl -n virtual-farm-lab rollout status deployment/vfl-traditional-worker --timeout=120s

echo ""
echo "Hoan tat! Trang thai hien tai:"
kubectl -n virtual-farm-lab get ksvc,pods,svc
echo ""
echo "Buoc tiep theo: Chay ./benchmark_azure.sh de do du 5 bai Seminar!"
