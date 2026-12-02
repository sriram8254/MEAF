# Formatted Gemini version — recovery notes

This is Gemini's implementation, restored from the uploaded Markdown. Its migration
and decision logic is retained. It is separate from the earlier assistant version.

Recovery changes:

- Removed Markdown escapes, code fences around Python, and Google redirect links inside code strings.
- Restored indentation, Python special names, file names, regex escapes, TOML and YAML layout.
- Included 47 unchanged files from your original MEAF_Code.txt, because Gemini omitted the app,
  frontend, recipe-picker and other base files. No code was borrowed from the assistant's update.
- Added a missing Path import in Gemini's detection test and an empty tests package initializer.
- Restored the unchanged local mock MCP server from your original test fixture.
- Made unpack_meaf.py portable; it writes to a separate Gemini_Run folder by default.

Run with Python 3.11 or newer. Gemini uses asyncio.Runner and tomllib, although its
original pyproject.toml says Python 3.10. The commands below select Python 3.11.

## Extract the single text dump on Windows

Save MEAF_Gemini_Formatted_Code.txt in a folder. Open PowerShell in that folder:

```powershell
$dumpText = Get-Content .\MEAF_Gemini_Formatted_Code.txt -Raw -Encoding UTF8
$unpackText = [regex]::Match($dumpText, '(?ms)^###FilePath: unpack_meaf.py\r?\n(.*?)(?=^###FilePath:|\z)').Groups[1].Value
Set-Content .\unpack_meaf.py -Value $unpackText -Encoding UTF8
uv run --no-project python .\unpack_meaf.py
```

If you already have a working unpacker, the project sections use the normal
`###FilePath: MEAF/...` markers. The first section is the optional unpacker itself.
Do not run this over the earlier assistant version; use a separate folder.

## Install, test and run

Install uv and Node.js 18+ first. Maven and Java are needed only to apply recipes.
From the folder containing the downloaded text file:

```powershell
cd .\Gemini_Run\MEAF\backend
uv sync --python 3.11 --group dev
Copy-Item .env.example .env
```

Edit .env to set MISTRAL_API_KEY and GITHUB_PERSONAL_ACCESS_TOKEN. Then:

```powershell
uv run pytest
uv run uvicorn app.main:app --reload --port 8000
```

In another terminal, from Gemini_Run/MEAF/frontend:

```powershell
npm install
npm run build
npm run dev
```

Open http://localhost:5173/code-analysis.

Optional Laya installation and calibration, from the backend folder:

```powershell
uv sync --python 3.11 --group dev --extra laya
uv run --extra laya python -m meaf_agents.decisions.calibrate
```

Enable LAYA_ENABLED in .env after calibration. This retains Gemini's calibration
code; it has not been checked against a real installed Laya model.

## Checks and limits

All delivered Python files parse and compile. pyproject.toml, both YAML files,
and all 97 seed calibration rows were checked. Local checks passed for Java
normalization, unresolved version handling, .NET framework parsing, technology
aliases and paired-language catalog matching.

Full dependency installation and pytest execution were blocked by HTTP 403 from
the Python package registry in this environment. No real Mistral, Laya, GitHub,
release-service or frontend build run is claimed. Formatting does not fix the
functional issues identified in the comparison: Gemini retains local filesystem
tools, fallback source parsers, its original recommendation rules, and recipe
verification limitations. This is a testable recovery, not a claim of production readiness.

---

## Original Gemini README

# MEAF Guided Pipeline Tool — v6

## v6 Changes: Original MCP Agents + Mistral + Laya + Live Release & Recipe Tools (No SHA-256 Cache)

```text
upload .zip
   │
   ▼  STEP 1: Source / Version Detection Agent (backend/meaf_agents/version_detection)
   │   • MCP Filesystem Agent + Mistral (temp=0.0, seed=42) explores the workspace freely
   │   • Extracts into an unambiguous Pydantic schema (LanguageVersion pairs each language
   │     with its own version; XML schema headers like <modelVersion>4.0.0</modelVersion>
   │     are never treated as build tool versions)
   │   • Logs the entire investigation to backend/logs/session.txt
   ▼
profile
   │
   ▼  STEP 2: Target Advisor Agent (backend/meaf_agents/target_advisor)
   │   1. Stage 1 — Catalog Match + Umbrella Sub-Spec Suppression (catalog.py)
   │      Matches known stacks in targets_catalog.yaml and hides sub-specs already covered
   │      by a parent upgrade (JPA, JMS, JSF, EJB, CDI, WebSocket, Bean Validation ⊂ Jakarta EE)
   │   2. Stage 2 — Out-of-YAML Discovery (laya_decider.py + agent_tools.py)
   │      • Laya Gate 1 (`noul`): decides whether an out-of-YAML tech needs a standalone target
   │      • Mistral + Tools: calls `lookup_technology_releases` (endoflife.date / deps.dev)
   │        and `verify_recipe` (GitHub MCP search in org:openrewrite)
   │      • Laya Gate 2 (`choice` + `score` + `noul`): picks the best matching recipe,
   │        rates recipe quality, and confirms keeping the candidate
   │   3. Stage 3 — Laya Final Group Controller (laya_decider.py)
   │      • Laya `choice`: picks the single RECOMMENDED target per group using full runtime
   │        context (e.g., Open Liberty 8.5.5.6+ -> Java 11 + Jakarta EE 10)
   │      • Laya `score`: assigns consistent HIGH / MEDIUM / LOW confidence
   ▼
targets ─▶ recipe picker ─▶ apply ─▶ download

```

## Run (v6 with `uv`)

```bash
# 1. Install uv (once)
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows PowerShell: powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Backend setup & offline tests
cd backend
uv sync
cp .env.example .env   # fill in MISTRAL_API_KEY and GITHUB_PERSONAL_ACCESS_TOKEN
uv run pytest

# 3. Optional: Install & calibrate Laya on CPU
uv sync --extra laya
uv run python -m meaf_agents.decisions.calibrate
# Then set LAYA_ENABLED=true in backend/.env

# 4. Start Backend & Frontend
uv run uvicorn app.main:app --reload --port 8000
cd ../frontend && npm install && npm run dev
# Open http://localhost:5173/code-analysis

```
