# astera_onboard_process_app

Onboarding automation app: Python backend (scripts exposed as services), frontend (TBD), Jenkins CI/CD.

## Layout
- `backend/` – Python code (`app/scripts` holds the original scripts), tests, Dockerfile
- `frontend/` – UI (placeholder)
- `ci/scripts/` – helper scripts called by the Jenkinsfile
- `deploy/` – CD manifests
- `docs/` – documentation

## Develop
```
cp .env.example .env   # fill in values, never commit .env
make setup
make lint
make test
```
