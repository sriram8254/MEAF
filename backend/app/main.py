from meaf_agents.common.config import load_env

load_env()  # must run before any module reads MEAF_* settings

import os  # noqa: E402
import sys  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402

from fastapi import BackgroundTasks, FastAPI, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from . import console  # noqa: E402
from .code_analysis import docker_runner  # noqa: E402
from .code_analysis.routes import active_job_ids, router as code_analysis_router  # noqa: E402
from .engine import InvalidAssessment, build_pipeline  # noqa: E402
from .models import Assessment, PipelineBlueprint  # noqa: E402


def api_base_url() -> str:
    """Where this API is reachable, for the terminal. MEAF_PUBLIC_URL wins; otherwise uvicorn's --host/--port."""
    if os.getenv("MEAF_PUBLIC_URL"):
        return os.environ["MEAF_PUBLIC_URL"].rstrip("/")
    host, port = "localhost", "8000"
    argv = sys.argv
    for i, arg in enumerate(argv):
        if arg in ("--port", "--host") and i + 1 < len(argv):
            value = argv[i + 1]
        elif arg.startswith(("--port=", "--host=")):
            value = arg.split("=", 1)[1]
        else:
            continue
        if arg.startswith("--port"):
            port = value
        elif value not in ("0.0.0.0", "127.0.0.1", "::"):
            host = value
    return f"http://{host}:{port}"


def _startup() -> None:
    console.setup()
    status = docker_runner.docker_status()
    if status["available"]:
        docker_line = f"Available (server {status['server_version']})"
        image_line = f"{status['image']} ({'present' if status['image_present'] else 'not built yet - built automatically on the first Apply'})"
        removed = docker_runner.cleanup_orphans()
    else:
        docker_line = f"NOT AVAILABLE - {status['error']} (Apply & Build needs Docker)"
        image_line = status["image"]
        removed = []
    cleaned = docker_runner.cleanup_old_jobs(active_job_ids())
    console.banner([
        ("Service", "MEAF"),
        ("Status", "Ready"),
        ("API", api_base_url()),
        ("Docker", docker_line),
        ("Runner", image_line),
        ("Cache", f"{status['cache_volume']} ({'exists' if status['cache_volume_present'] else 'created on first Apply'})"),
        ("Jobs dir", str(docker_runner.jobs_root())),
    ])
    if removed:
        console.tag("DOCKER CLEANUP", f"Removed {len(removed)} leftover runner container(s): {', '.join(removed)}")
    if cleaned:
        console.tag("JOB CLEANUP", f"Removed {len(cleaned)} job folder(s) older than MEAF_JOB_RETENTION_HOURS")

    from .recipe_store.sync_job import start_scheduler

    start_scheduler()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _startup()
    yield
    from .recipe_store.sync_job import stop_scheduler

    stop_scheduler()


app = FastAPI(
    title="MEAF Guided Pipeline API",
    description="Deterministic classification + pipeline assembly engine for the MEAF Guided Pipeline Tool.",
    version="3.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten to your frontend origin(s) in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(code_analysis_router)  # /api/code-analysis/*


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "meaf-guided-pipeline", "version": app.version}


@app.get("/api/interview/questions")
def interview_questions():
    """Static metadata describing the 7 interview questions and their branching.

    The frontend also keeps a copy of this branching logic (src/data/questions.js)
    so the wizard works instantly without waiting on a round trip; this endpoint
    lets any other client (or a future admin UI) stay in sync with the same
    single source of truth described in Diagram 1.
    """
    return {
        "questions": [
            {"key": "produces_running_system", "order": 1, "always": True},
            {"key": "mixed_approaches", "order": 2, "condition": "produces_running_system == true"},
            {"key": "existing_system", "order": 3, "condition": "mixed_approaches == false"},
            {"key": "code_strategy", "order": 4, "condition": "existing_system == true"},
            {"key": "primary_change", "order": 5, "condition": "code_strategy == 'reuse'"},
            {"key": "data_changes", "order": 6, "always": True},
            {"key": "ai_assisted", "order": 7, "always": True},
        ]
    }


@app.post("/api/assess", response_model=PipelineBlueprint)
def assess(answers: Assessment):
    try:
        return build_pipeline(answers)
    except InvalidAssessment as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/docker/status")
def docker_status():
    """Docker daemon, runner image and cache volume as the Apply step will see them."""
    return docker_runner.docker_status()


@app.get("/api/recipe-store/status")
def recipe_store_status():
    """What is stored locally + the latest fetch / cache-hit / failure history (read-only)."""
    from .recipe_store.repository import store_status

    return store_status()


@app.get("/api/recipe-store/sync-status")
def recipe_store_sync_status():
    """Scheduler state: interval, last run, next run."""
    from .recipe_store.sync_job import scheduler_status

    return scheduler_status()


@app.post("/api/recipe-store/sync", status_code=202)
def recipe_store_sync_now(background: BackgroundTasks):
    """Run the GitHub -> SQLite sync right now (same job the scheduler runs)."""
    from .recipe_store.sync_job import run_sync, scheduler_status

    if scheduler_status()["running_now"]:
        return {"status": "already_running"}
    background.add_task(run_sync, "manual")
    return {"status": "started"}
