#!/usr/bin/env bash
set -euo pipefail

# Cai dat Knative Serving + Kourier Ingress + Magic DNS (sslip.io) len GKE.
# Su dung: ./install_knative_gke.sh

KNATIVE_VERSION="${KNATIVE_VERSION:-v1.14.0}"

echo "[1/5] Cai dat Knative Serving CRDs (${KNATIVE_VERSION})..."
kubectl apply -f "https://github.com/knative/serving/releases/download/knative-${KNATIVE_VERSION}/serving-crds.yaml"
kubectl wait --for=condition=Established --all crd --timeout=90s

echo "[2/5] Cai dat Knative Serving Core..."
kubectl apply -f "https://github.com/knative/serving/releases/download/knative-${KNATIVE_VERSION}/serving-core.yaml"

echo "[3/5] Cai dat Kourier Ingress..."
kubectl apply -f "https://github.com/knative-sandbox/net-kourier/releases/download/knative-${KNATIVE_VERSION}/kourier.yaml"

kubectl patch configmap/config-network \
  --namespace knative-serving \
  --type merge \
  --patch '{"data":{"ingress-class":"kourier.ingress.networking.knative.dev"}}'

echo "[4/5] Cho cac Pod Knative & Kourier san sang..."
kubectl -n knative-serving wait --for=condition=Ready pod --all --timeout=180s
kubectl -n kourier-system wait --for=condition=Ready pod --all --timeout=180s

echo "[5/5] Cho Kourier LoadBalancer EXTERNAL-IP va cau hinh sslip.io..."
KOURIER_IP=""
for _ in $(seq 1 40); do
  KOURIER_IP="$(kubectl -n kourier-system get svc kourier -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)"
  if [[ -n "$KOURIER_IP" ]]; then
    break
  fi
  sleep 3
done

if [[ -z "$KOURIER_IP" ]]; then
  echo "LOI: Het thoi gian cho EXTERNAL-IP cua svc/kourier." >&2
  exit 1
fi

kubectl patch configmap/config-domain \
  --namespace knative-serving \
  --type merge \
  --patch "{\"data\":{\".sslip.io\":null,\"${KOURIER_IP}.sslip.io\":\"\"}}"

echo "Hoan tat! Kourier EXTERNAL-IP = ${KOURIER_IP}"
echo "Domain Knative: <service>.<namespace>.${KOURIER_IP}.sslip.io"
