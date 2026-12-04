from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.services import registry, runner

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"

app = FastAPI(title="Astera Onboard Process App")


class RunRequest(BaseModel):
    inputs: dict[str, str] = {}


def _public_job(job):
    return {k: job[k] for k in (
        "id", "script_id", "status", "output", "exit_code", "started_at", "finished_at",
        "progress", "phase", "summary", "issues",
        "jenkins",
    )}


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
