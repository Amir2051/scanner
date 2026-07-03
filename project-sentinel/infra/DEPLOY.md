# Phase 4 Deployment Guide

## Azure Container Apps (recommended)

1. install azure cli: `curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash`
2. `az login`
3. `gh auth login`
4. `cd deploy && ./deploy-azure.sh`

after deploy, attach custom domain:
```bash
DOMAIN="<your-domain>"
APP="sentinel-api"
RG="rg-sentinel"

# verify ownership via txt record first if needed:
# az containerapp hostname add --name $APP --resource-group $RG --hostname $DOMAIN

# enable https ( managed cert )
az containerapp hostname add --name $APP --resource-group $RG --hostname $DOMAIN --registration-method autoRenew
```

dns (ionis -> azure):
- a record / cname -> <fqdn-from-az-output>
- nameservers stay with your registrar unless you migrate

## github workflow

`.github/workflows/ci.yml` builds frontend on every push to main, runs integration tests, and pushes a container image to ghcr.io.

## custom domain options

1. **azure managed** — easiest: hostname add + auto certificate.
2. **cloudflare** — point domain to azure ingress ip, enable cdn/waf.
3. **keep ionos** — point a/aaaa/cname at the ACA fqdn; no ns migration needed.

## local service map (production-like)

| service | port |
|---|---|
| sentinel backend | 8020 |
| kong proxy | 8010 |
| minio | 9000 |
| postgres | 5432 |
| neo4j | 7474/7687 |
| elasticsearch | 9200 |
| qdrant | 6333/6334 |

## known issues

- kong 3.6 dbless path matching: `/healthz` and `/` return 404 from kong, but `/api/v1/*` routes correctly to flask. use `/api/v1/healthz` for azure health probes.
