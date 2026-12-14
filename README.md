# MEAF — Modernization Engineering Assurance Framework

MEAF has two parts:

* **Guided pipeline** (`/`): answer a short interview or pick a track and get an assurance blueprint (`/api/assess`).
* **Application Migration / code analysis** (`/code-analysis`): upload a Java project as a zip, then MEAF
  1. detects the technologies and versions (Version Detection Agent: MCP filesystem tools + Mistral),
  2. suggests migration targets (Target Advisor: verified catalog, live release data, Mistral decisions, compatibility rules),
  3. finds the OpenRewrite recipe for each chosen target (Recipe Picker Agent: GitHub MCP + Mistral),
  4. applies the recipes and builds the project **inside a Docker container** (Apply & Build),
  5. lets you download the migrated project.

```text
frontend (React + Vite, :5173)  ──HTTP──▶  backend (FastAPI, :8000)
                                             ├─ meaf_agents/        detection, target advisor, recipe picker, decisions (Mistral)
                                             ├─ app/recipe_store/   SQLite cache of recipe YAML files from GitHub
                                             └─ app/code_analysis/  job API, Apply & Build orchestration
                                                   │ docker run (one container per Apply)
                                                   ▼
                                        meaf-runner container
                                          /job   = backend/data/jobs/<job-id>   (bind mount)
                                          /cache = meaf-runner-cache volume     (JDKs + Maven repository, persistent)
```

## Apply & Build in Docker

When you click **Apply recipes**:

1. The backend creates the job folder `backend/data/jobs/<job-id>/` (fresh copy of the uploaded project) and writes `job.json`
   (project location, JDKs, recipes with their artifact coordinates and options, Maven settings, time limits).
2. It decides three JDKs:
   * **source**: the detected Java level, rounded up to an LTS (8, 11, 17, 21, 25); builds the original code;
   * **target**: the Java target you selected, or the highest Java version another target requires (e.g. Spring Boot 3 needs 17);
   * **OpenRewrite**: max(source, target, 17), because `rewrite:run` compiles the code while earlier recipes may already have raised its Java level.
3. It starts one container (`docker run --init`) with the job folder mounted at `/job` and the cache volume at `/cache`.
4. Inside the container (`backend/docker/runner/meaf_runner.py`, standard-library Python):
   * installs each JDK if it is not cached yet: Eclipse Temurin from the Adoptium API, SHA-256 verified, `java -version` verified, reused afterwards;
   * runs the **baseline build** (`mvn clean install -DskipTests`) with the source JDK and stops if it fails;
   * runs **each recipe on its own** (`rewrite-maven-plugin:run`) and stops at the first failure (later recipes are marked *skipped*); recipes with options from the YAML (e.g. `UpgradeJavaVersion: {version: 21}`) are passed through a generated `meaf-recipe-options.yml`;
   * runs the **final build** with the target JDK (compile errors fail the build);
   * writes `result.json` (status, JDK installs, every step, failure, durations) and `execution.log` (full Maven output).
5. The backend streams the progress to the UI and the terminal, reads `result.json`, removes the container and keeps the cache volume.

Job folders are deleted after `MEAF_JOB_RETENTION_HOURS` (default 72). Session logs (`backend/logs/<job-id>/session.txt`) are kept.
Leftover runner containers from an interrupted backend are removed at the next start. The cache volume is never deleted by MEAF
(`docker volume rm meaf-runner-cache` clears it).

The runner image is built automatically from `backend/docker/runner/` on the first Apply (its tag follows the content of that
folder, so a changed runner is rebuilt automatically). Maven and Java are **not** needed on your machine.

## Terminal output

The backend prints what it is doing: a start-up banner (API URL, Docker status, runner image, cache volume), each new job (job ID,
project, status endpoint, log file), every stage (`[VERSION DETECTION]`, `[TARGET ADVISOR]`, `[RECIPE SEARCH]`, `[DOCKER APPLY]`,
`[JDK]`, `[BASELINE BUILD]`, `[RECIPE i/n]`, `[FINAL BUILD]`, `[DOCKER CLEANUP]`) and a final job summary with the duration and log
locations. Status polling requests are not printed. Details go to `backend/logs/<job-id>/session.txt` (one file per job, with the
log tail of a failed step); the full Maven output is in `backend/data/jobs/<job-id>/execution.log` and at
`GET /api/code-analysis/jobs/<job-id>/apply/log`.

## Set up and run (Windows PowerShell)

Prerequisites: Python 3.11+ with [uv](https://docs.astral.sh/uv/), Node.js 18+, Docker Desktop (running).

```powershell
# backend
cd MEAF\backend
uv sync --python 3.11
Copy-Item .env.example .env          # then put MISTRAL_API_KEY and GITHUB_PERSONAL_ACCESS_TOKEN in .env
docker build -t meaf-runner:local docker\runner   # optional: otherwise built on the first Apply
uv run uvicorn app.main:app --reload --port 8000
```

If you build the image yourself under a fixed name, add `MEAF_DOCKER_IMAGE=meaf-runner:local` to `.env` (rebuild it after changing the runner).

```powershell
# frontend (second terminal)
cd MEAF\frontend
npm install
npm run dev                         # open http://localhost:5173/code-analysis
```

## Tests

```powershell
cd MEAF\backend
uv run pytest                                            # backend unit + API tests (no Docker, no network)
$env:MEAF_RUN_DOCKER_E2E = "1"; uv run pytest tests\test_docker_e2e.py -s; Remove-Item Env:MEAF_RUN_DOCKER_E2E
                                                         # real Docker run: builds the image, downloads JDKs, runs OpenRewrite
uv sync --group ui-test; uv run playwright install chromium
uv run pytest ..\frontend\e2e                            # browser tests; needs `npm run dev` running in another terminal
```

`tests/test_meaf_runner.py` exercises the container runner with a fake Maven and a fake JDK server; it is skipped on Windows
because the runner is Linux-only (it always runs inside the Linux container).

## Configuration

All settings are in `backend/.env.example`. Only `MISTRAL_API_KEY` and `GITHUB_PERSONAL_ACCESS_TOKEN` are required.
Behind a corporate proxy or Maven mirror, set `MEAF_MAVEN_SETTINGS` to a `settings.xml` (mounted read-only into the container)
and, if needed, `MEAF_JDK_API_BASE` to an Adoptium-compatible mirror.
