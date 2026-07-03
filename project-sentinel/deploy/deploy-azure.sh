#!/usr/bin/env bash
# deploy-to-azure.sh — Azure Container Apps deploy script
set -euo pipefail

# ---- config ----
RG="rg-sentinel"
ENV="sentinel-env"
APP="sentinel-api"
LOCATION="eastus"
IMAGE="ghcr.io/${GITHUB_REPOSITORY_OWNER:-ronzoro}/project-sentinel:latest"
DB_HOST="<azure-postgres-host>"
DB_NAME="sentinel_main"
DB_USER="<db_user>"
DB_PASS="<db_pass>"
MINIO_ENDPOINT="<minio-host>:9000"
MINIO_KEY="<minio_key>"
JWT_SECRET="<jwt_secret>"
OLLAMA_URL="http://ollama:11434"

# ---- prereqs ----
# 1. az login
# 2. gh auth login
# 3. ARM client id/secret in env or use `az account get-access-token`

if [[ -z "${AZURE_CLIENT_ID:-}" || -z "${AZURE_TENANT_ID:-}" || -z "${AZURE_SUBSCRIPTION_ID:-}" ]]; then
  echo "set AZURE_CLIENT_ID AZURE_TENANT_ID AZURE_SUBSCRIPTION_ID (or run 'az login')"
  exit 1
fi

az account set --subscription "${AZURE_SUBSCRIPTION_ID}"

az group create -n "$RG" -l "$LOCATION"

az deployment group create \
  -g "$RG" \
  -n "sentinel-deploy-$(date +%s)" \
  --template-file infra/main.bicep \
  --parameters \
    containerAppName="$APP" \
    envName="$ENV" \
    imageName="$IMAGE" \
    databaseConnectionString="postgresql://${DB_USER}:***${DB_PASS}***@${DB_HOST}:5432/${DB_NAME}" \
    minioEndpoint="$MINIO_ENDPOINT" \
    minioAccessKey="$MINIO_KEY" \
    jwtSecret="$JWT_SECRET" \
    ollamaUrl="$OLLAMA_URL" \
    --query "properties.outputs" \
    -o table

echo "app deployed. fqdn in outputs above."
echo "next: map custom domain via:"
echo "  az containerapp hostname add --name $APP --resource-group $RG --hostname <your-domain>"
echo "  az containerapp update --name $APP --resource-group $RG --set properties.configuration.ingress.external=true --query properties.configuration.ingress.fqdn"
