#!/usr/bin/env bash
set -euo pipefail

# Non-interactive deployment script for Virtual Farm Lab on Azure Container Apps.
# Usage:
#   RESOURCE_GROUP=rg-vfl-scale LOCATION=malaysiawest ACR_NAME=acrvflscale \
#   DATABASE_URL="postgresql://..." REDIS_URL="redis://..." \
#   ./deploy/azure-container-apps/deploy_aca.sh

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-vfl-scale}"
LOCATION="${LOCATION:-malaysiawest}"
ACA_ENV="${ACA_ENV:-env-vfl-scale}"
ACR_NAME="${ACR_NAME:?Set ACR_NAME (globally unique lowercase name)}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
IMAGE_REF="${ACR_NAME}.azurecr.io/vfl-app:${IMAGE_TAG}"
DEPLOY_POSTGRES="${DEPLOY_POSTGRES:-0}"
PG_SERVER_NAME="${PG_SERVER_NAME:-pg-vfl-scale-${RANDOM}}"
PG_ADMIN_USER="${PG_ADMIN_USER:-vfladmin}"
DATABASE_URL="${DATABASE_URL:-}"
REDIS_URL="${REDIS_URL:-}"

echo "[1/5] Creating Resource Group ${RESOURCE_GROUP} in ${LOCATION}..."
az group create --name "${RESOURCE_GROUP}" --location "${LOCATION}" --output none

echo "[2/5] Creating Azure Container Registry ${ACR_NAME} and building image..."
az acr create \
  --resource-group "${RESOURCE_GROUP}" \
  --name "${ACR_NAME}" \
  --sku Basic \
  --admin-enabled true \
  --output none

az acr build \
  --registry "${ACR_NAME}" \
  --image "vfl-app:${IMAGE_TAG}" \
  --file Dockerfile \
  .

ACR_USER="$(az acr credential show --name "${ACR_NAME}" --query username -o tsv)"
ACR_PASS="$(az acr credential show --name "${ACR_NAME}" --query 'passwords[0].value' -o tsv)"

if [[ "${DEPLOY_POSTGRES}" == "1" && -z "${DATABASE_URL}" ]]; then
  echo "[2b] Provisioning Azure Database for PostgreSQL Flexible Server (${PG_SERVER_NAME})..."
  PG_PASSWORD="${PG_PASSWORD:-$(openssl rand -base64 20 | tr -d '/+=')}"
  az postgres flexible-server create \
    --resource-group "${RESOURCE_GROUP}" \
    --name "${PG_SERVER_NAME}" \
    --location "${LOCATION}" \
    --tier Burstable \
    --sku-name Standard_B1ms \
    --storage-size 32 \
    --admin-user "${PG_ADMIN_USER}" \
    --admin-password "${PG_PASSWORD}" \
    --public-access 0.0.0.0 \
    --yes \
    --output none
  az postgres flexible-server db create \
    --resource-group "${RESOURCE_GROUP}" \
    --server-name "${PG_SERVER_NAME}" \
    --database-name vfl \
    --output none
  DATABASE_URL="postgresql://${PG_ADMIN_USER}:${PG_PASSWORD}@${PG_SERVER_NAME}.postgres.database.azure.com:5432/vfl?sslmode=require"
fi

echo "[3/5] Creating Container Apps Environment ${ACA_ENV}..."
az containerapp env create \
  --name "${ACA_ENV}" \
  --resource-group "${RESOURCE_GROUP}" \
  --location "${LOCATION}" \
  --output none

echo "[4/5] Deploying stateless auto-scaling vfl-faas-api (1..10 replicas)..."
az containerapp create \
  --name vfl-faas-api \
  --resource-group "${RESOURCE_GROUP}" \
  --environment "${ACA_ENV}" \
  --image "${IMAGE_REF}" \
  --registry-server "${ACR_NAME}.azurecr.io" \
  --registry-username "${ACR_USER}" \
  --registry-password "${ACR_PASS}" \
  --target-port 8080 \
  --ingress external \
  --cpu 0.5 \
  --memory 1.0Gi \
  --min-replicas 1 \
  --max-replicas 10 \
  --scale-rule-name http-concurrency-rule \
  --scale-rule-type http \
  --scale-rule-http-concurrency 20 \
  --env-vars PYTHONPATH=/app/src VFL_ENABLE_MQTT=0 \
  --command uvicorn api.server:app --host 0.0.0.0 --port 8080 --workers 2 \
  --output none

API_FQDN="$(az containerapp show --name vfl-faas-api --resource-group "${RESOURCE_GROUP}" --query properties.configuration.ingress.fqdn -o tsv)"
API_URL="https://${API_FQDN}"

if [[ -n "${DATABASE_URL}" ]]; then
  echo "[5/5] Deploying scalable vfl-dashboard (1..5 replicas, sticky sessions)..."
  SECRET_ARGS=("database-url=${DATABASE_URL}")
  ENV_ARGS=("PYTHONPATH=/app/src" "VFL_ENABLE_MQTT=0" "DATABASE_URL=secretref:database-url" "FAAS_URL=${API_URL}")
  if [[ -n "${REDIS_URL}" ]]; then
    SECRET_ARGS+=("redis-url=${REDIS_URL}")
    ENV_ARGS+=("REDIS_URL=secretref:redis-url")
  fi
  az containerapp create \
    --name vfl-dashboard \
    --resource-group "${RESOURCE_GROUP}" \
    --environment "${ACA_ENV}" \
    --image "${IMAGE_REF}" \
    --registry-server "${ACR_NAME}.azurecr.io" \
    --registry-username "${ACR_USER}" \
    --registry-password "${ACR_PASS}" \
    --target-port 8501 \
    --ingress external \
    --cpu 1.0 \
    --memory 2.0Gi \
    --min-replicas 1 \
    --max-replicas 5 \
    --scale-rule-name http-concurrency-rule \
    --scale-rule-type http \
    --scale-rule-http-concurrency 15 \
    --secrets "${SECRET_ARGS[@]}" \
    --env-vars "${ENV_ARGS[@]}" \
    --output none

  az containerapp ingress sticky-sessions set \
    --name vfl-dashboard \
    --resource-group "${RESOURCE_GROUP}" \
    --affinity sticky \
    --output none

  DASH_FQDN="$(az containerapp show --name vfl-dashboard --resource-group "${RESOURCE_GROUP}" --query properties.configuration.ingress.fqdn -o tsv)"
  echo "Dashboard URL: https://${DASH_FQDN}"
else
  echo "[5/5] Skipped vfl-dashboard deployment (set DATABASE_URL or DEPLOY_POSTGRES=1 to enable)."
fi

echo "API URL:       ${API_URL}"
echo "Load test cmd: locust -f loadtest/locustfile.py --host ${API_URL} --headless -u 300 -r 30 -t 30s"
