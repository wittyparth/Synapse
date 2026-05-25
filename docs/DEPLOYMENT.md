# Deployment Guide

This document covers production deployment and operational considerations for Synapse.

## Production Docker (recommended)

Synapse ships with a full production Compose stack including Traefik, the API, frontend,
Celery workers, PostgreSQL, Redis, Qdrant, Prometheus, and Grafana.

### 1) Configure environment

```bash
cp .env.prod.example .env.prod
```

Fill in:
- `DOMAIN`
- `ACME_EMAIL`
- `POSTGRES_PASSWORD`
- `REDIS_PASSWORD`
- `SECRET_KEY`
- `FLOWER_PASSWORD`
- `GRAFANA_PASSWORD`
- `TRAEFIK_DASHBOARD_AUTH`

### 2) Launch the stack

```bash
docker-compose -f docker-compose.prod.yml up -d
```

### 3) Endpoints

| Service | URL |
|---|---|
| Frontend | https://<DOMAIN>/ |
| API | https://api.<DOMAIN>/ |
| Grafana | https://grafana.<DOMAIN>/ |
| Flower | https://flower.<DOMAIN>/ |
| Traefik | https://traefik.<DOMAIN>/ |

## Health checks

Verify backend health:

```bash
curl -f https://api.<DOMAIN>/api/v1/health
```

## Observability

Prometheus scrapes `http://app:8000/metrics` internally. Grafana is provisioned with
`ops/grafana/synapse-dashboard.json` and the Prometheus datasource.

## Backups

- PostgreSQL: snapshot `postgres_data` volume
- Redis: snapshot `redis_data` (optional for cache)
- Qdrant: snapshot `qdrant_data`

## Security Checklist

- Ensure `SECRET_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, and `GRAFANA_PASSWORD` are set
- Enable HTTPS only (Traefik config already redirects HTTP → HTTPS)
- Set `TRAEFIK_DASHBOARD_AUTH` and restrict access to `traefik.<DOMAIN>`
- Keep `/metrics` protected by network isolation (only internal service access)
- Use distinct `FLOWER_PASSWORD` and ensure `flower.<DOMAIN>` is not public unless required

## Rollback

Redeploy the previous Docker images (GHCR tags are immutable). Roll back by pinning
`synapse-backend:<sha>` and `synapse-frontend:<sha>` images in `docker-compose.prod.yml`.
