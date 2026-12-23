import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StrictBool

from app.services import registry, runner

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"

app = FastAPI(title="Astera Onboard Process App")


@app.middleware("http")
async def revalidate_frontend(request, call_next):
    # Make browsers re-check UI files so app updates appear without a hard refresh.
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


class RunRequest(BaseModel):
    inputs: dict[str, str] = {}


class OnboardingRequest(BaseModel):
    source_user: str
    target_user: str
    confirm: StrictBool


def _public_job(job):
    fields = (
        "id", "script_id", "status", "output", "exit_code", "started_at", "finished_at",
        "progress", "phase", "summary", "issues", "changes",
        "jenkins",
    )
    if "steps" in job:
        job = runner.onboarding_snapshot(job)
        fields += ("steps", "group_failures")
    return {k: job[k] for k in fields}


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/scripts")
def list_scripts():
    return [{k: v for k, v in s.items() if k not in ("file", "runner")} for s in registry.SCRIPTS]


@app.post("/api/scripts/{script_id}/run")
def run_script(script_id: str, body: RunRequest):
    script = registry.get_script(script_id)
    if not script:
        raise HTTPException(404, "Unknown script")
    missing = [f["label"] for f in script["inputs"]
               if not body.inputs.get(f["key"], f.get("default", "")).strip()]
    if missing:
        raise HTTPException(422, f"Missing required inputs: {', '.join(missing)}")
    return _public_job(runner.start_job(script, body.inputs))


@app.post("/api/onboarding/run")
def run_onboarding(body: OnboardingRequest):
    if not body.confirm:
        raise HTTPException(422, "Confirm both group updates before starting onboarding.")
    source, target = body.source_user.strip(), body.target_user.strip()
    if not all(re.fullmatch(r"[^@\s\x00/]+@[^@\s\x00/]+", user) for user in (source, target)):
        raise HTTPException(422, "Enter a source and target email valid in both services.")
    if source.casefold() == target.casefold():
        raise HTTPException(422, "Source and target must be different users.")
    return _public_job(runner.start_onboarding(source, target))


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = runner.get_job(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return _public_job(job)


@app.get("/")
def index():
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/", StaticFiles(directory=FRONTEND_DIR), name="frontend")
