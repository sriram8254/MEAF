from meaf_agents.common.config import load_env

load_env()  # must run before maven_apply reads MAVEN_CMD / JAVA_HOME etc.

from fastapi import BackgroundTasks, FastAPI, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware

from .engine import InvalidAssessment, build_pipeline
from .models import Assessment, PipelineBlueprint
from .code_analysis.routes import router as code_analysis_router  # NEW

app = FastAPI(
    title="MEAF Guided Pipeline API",
    description="Deterministic classification + pipeline assembly engine for the MEAF Guided Pipeline Tool.",
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten to your frontend origin(s) in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(code_analysis_router)  # NEW: /api/code-analysis/*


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