"""A scripted stand-in for the MEAF backend API, used by the browser tests through Playwright request
interception. Each GET /jobs/<id> advances the job one step, so the UI goes through the same states it sees
from the real backend (analysis -> targets -> recipe search -> Apply & Build). Response shapes follow
backend/app/code_analysis/routes.py::_public and apply_service.py."""
from __future__ import annotations

import copy
import io
import json
import re
import zipfile

JOB = "job0123abcd"
PROFILE = {
    "project_name": "spring-petclinic", "language": ["Java"], "language_versions": ["Java 8"], "build_system": "Maven",
    "technologies": [{"name": "Spring Boot", "version": "2.7.5"}], "dependencies": [], "modules": [], "warnings": [],
}
ROWS = [{"group": "Overview", "key": "project_name", "value": "spring-petclinic"},
        {"group": "Language & build", "key": "language_versions", "value": "Java 8"},
        {"group": "Technologies", "key": "Spring Boot", "value": "2.7.5"}]
TARGETS = [
    {"id": "java-17", "category": "Language runtime", "technology": "Java", "label": "Java 17 (LTS)", "from_version": "8", "from_label": "Java 8",
     "to_version": "17", "description": "Upgrade to Java 17.", "rationale": "Java 8 detected in language_versions; Java 17 (LTS) is newer.",
     "confidence": "high", "origin": "catalog", "lts": False, "recommended": False, "requires": [], "includes": []},
    {"id": "java-21", "category": "Language runtime", "technology": "Java", "label": "Java 21 (LTS)", "from_version": "8", "from_label": "Java 8",
     "to_version": "21", "description": "Upgrade to Java 21.", "rationale": "Java 8 detected in language_versions; Java 21 (LTS) is newer.",
     "confidence": "high", "origin": "catalog", "lts": False, "recommended": True, "requires": [], "includes": []},
]
RECIPES = ["org.openrewrite.java.migrate.UpgradeJavaVersion", "org.openrewrite.java.migrate.lang.StringRulesRecipes",
           "org.openrewrite.java.migrate.util.SequencedCollection"]
LOG_TAIL = "\n".join(["[INFO] Scanning for projects..."] + ["[ERROR] at org.openrewrite.SomeFrame.method(SomeFrame.java:42)"] * 30
                     + ["[ERROR] Failed to execute goal org.openrewrite.maven:rewrite-maven-plugin:6.39.0:run: Recipe(s) not found", "[INFO] BUILD FAILURE"])


def _stage(status, error=None, elapsed=None):
    return {"status": status, "error": error, "elapsed_seconds": elapsed}


class MockBackend:
    def __init__(self, *, fail_recipe: int | None = None, analysis_error: str | None = None, flaky_polls: int = 0, lose_job_after: int | None = None):
        self.fail_recipe, self.analysis_error = fail_recipe, analysis_error
        self.flaky_polls, self.lose_job_after = flaky_polls, lose_job_after
        self.polls = 0
        self.phase = None           # analysis | targets | search | apply
        self.tick = 0
        self.calls: list[str] = []
        self.job = None

    # ------------------------------------------------------------------ job state
    def _base(self):
        return {"job_id": JOB, "source_language": "Java", "file_name": "spring-petclinic.zip", "log_file": f"/logs/{JOB}/session.txt",
                "log_error": None, "analysis": _stage("running"), "detected_source_version": None, "rows": [], "profile": None,
                "targets": _stage("idle"), "target_suggestions": None, "selected_targets": [],
                "recipe_search": {**_stage("idle"), "items": []}, "recipe_result": None, "apply": _stage("idle"), "apply_result": None}

    def _advance(self):
        j, self.tick = self.job, self.tick + 1
        if self.phase == "analysis":
            if self.tick >= 2:
                if self.analysis_error:
                    j["analysis"] = _stage("failed", self.analysis_error, 3.0)
                else:
                    j.update(analysis=_stage("done", None, 3.0), detected_source_version="8", rows=ROWS, profile=PROFILE,
                             targets=_stage("running"))
                    self.phase, self.tick = "targets", 0
        elif self.phase == "targets" and self.tick >= 1:
            j.update(targets=_stage("done", None, 1.0), target_suggestions={"targets": copy.deepcopy(TARGETS), "detected": ["Java 8"], "notes": "",
                     "used_llm": False, "trace": [], "apply_supported": True, "apply_warning": None, "fingerprint": None})
            self.phase = None
        elif self.phase == "search":
            items = j["recipe_search"]["items"]
            if self.tick == 1:
                items[0]["status"] = "running"
            elif self.tick >= 2:
                items[0].update(status="done", elapsed_seconds=12.5)
                j["recipe_search"].update(status="done", elapsed_seconds=12.5)
                j["recipe_result"] = {"artifacts": [{"recipe_id": "org.openrewrite.java.migrate.UpgradeToJava21", "artifact_path": "src/main/resources/META-INF/rewrite/java-version-21.yml",
                                                     "artifact_link": "https://github.com/openrewrite/rewrite-migrate-java/blob/main/src/main/resources/META-INF/rewrite/java-version-21.yml",
                                                     "reason": "Exact match.", "match": "exact", "confidence": "high", "target_id": "java-21", "target_label": "Java 21 (LTS)", "primary": True}],
                                       "per_target": [{"target_id": "java-21", "target_label": "Java 21 (LTS)", "status": "done", "error": None, "notes": "", "elapsed_seconds": 12.5}],
                                       "token_usage": {}, "elapsed_seconds": 12.5, "notes": ""}
                self.phase = None
        elif self.phase == "apply":
            self._advance_apply()

    def _advance_apply(self):
        j, s, t = self.job, self.job["apply_result"], self.tick
        n = len(s["recipes"])
        if t == 1:
            s.update(stage="jdk", stage_label="Installing the required JDKs", container={"name": "meaf-apply-x", "image": "meaf-runner:abc", "cache_volume": "meaf-runner-cache", "removed": False})
        elif t == 2:
            s["jdks"]["installs"] = [{"feature": 8, "status": "downloaded", "version": "1.8.0_432"}, {"feature": 21, "status": "cache_hit", "version": "21.0.5"}]
            s.update(stage="baseline", stage_label="Baseline build (original code)")
            s["install"] = {"status": "running", "success": None, "jdk": 8}
        elif t == 3:
            s["install"] = {"status": "done", "success": True, "duration_seconds": 40.2, "log_tail": "[INFO] BUILD SUCCESS", "jdk": 8}
            s.update(stage="recipes", stage_label="Applying OpenRewrite recipes")
            s["recipes"][0]["status"] = "applying"
        elif 4 <= t < 4 + n:
            i = t - 4
            r = s["recipes"][i]
            if self.fail_recipe == r["index"]:
                r.update(status="failed", duration_seconds=8.0, log_tail=LOG_TAIL, summary="Failed to execute goal org.openrewrite.maven:rewrite-maven-plugin:6.39.0:run: Recipe(s) not found",
                         explanation="The recipe name was not found in the recipe artifact. The artifact version may not contain it.")
                for later in s["recipes"][i + 1:]:
                    later["status"] = "skipped"
                s["build"] = {"status": "skipped", "build_success": None, "total_errors": 0, "total_warnings": 0, "build_time_seconds": None, "raw_output_tail": ""}
                s.update(status="failed", stage="finished", stage_label="Finished", recipes_failed=True, duration_seconds=95.0, download_available=i > 0,
                         failure={"stage": "recipe", "title": f"Recipe {r['index']} failed during OpenRewrite execution.", "summary": r["summary"],
                                  "explanation": r["explanation"], "errors": [r["summary"]], "recipe_index": r["index"], "recipe_name": r["name"]})
                s["container"]["removed"] = True
                j["apply"] = _stage("failed", f"Recipe {r['index']} failed during OpenRewrite execution. {r['summary']}", 95.0)
                self.phase = None
                return
            r.update(status="done", duration_seconds=12.0, changed_files=2, log_tail="[INFO] BUILD SUCCESS")
            if i + 1 < n:
                s["recipes"][i + 1]["status"] = "applying"
            else:
                s.update(stage="final_build", stage_label="Final build (migrated code)")
                s["build"] = {"status": "running", "build_success": None, "jdk": 21}
        elif t == 4 + n:
            s["build"] = {"status": "done", "build_success": True, "total_errors": 0, "total_warnings": 3, "total_deprecations": 0, "errors": [], "warnings": [],
                          "build_time_seconds": 55.0, "raw_output_tail": "[INFO] BUILD SUCCESS", "jdk": 21}
            s.update(status="success", stage="finished", stage_label="Finished", duration_seconds=180.0, download_available=True)
            s["container"]["removed"] = True
            j["apply"] = _stage("done", None, 180.0)
            self.phase = None

    # ------------------------------------------------------------------ HTTP
    def handle(self, route, request):
        url, method = request.url, request.method
        path = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
        self.calls.append(f"{method} {path}")
        if method == "OPTIONS":
            return route.fulfill(status=204, headers=self._cors())
        if path == "/api/code-analysis/jobs" and method == "POST":
            self.job, self.phase, self.tick = self._base(), "analysis", 0
            return self._json(route, {"job_id": JOB, "log_file": f"/logs/{JOB}/session.txt", "log_error": None})
        if path == f"/api/code-analysis/jobs/{JOB}" and method == "GET":
            self.polls += 1
            if self.lose_job_after is not None and self.polls > self.lose_job_after:
                return self._json(route, {"detail": "Unknown job id."}, 404)
            if self.flaky_polls and self.polls in range(2, 2 + self.flaky_polls):
                return route.abort("connectionrefused")
            self._advance()
            return self._json(route, self.job)
        if path.endswith("/targets/validate"):
            body = json.loads(request.post_data or "{}")
            return self._json(route, {"ok": bool(body.get("target_ids") or body.get("custom_targets")), "issues": []})
        if path.endswith("/recipe-search"):
            self.job["selected_targets"] = [t for t in TARGETS if t["id"] in json.loads(request.post_data)["target_ids"]]
            self.job["recipe_search"] = {**_stage("running"), "items": [{"target_id": t["id"], "label": t["label"], "status": "pending", "error": None, "elapsed_seconds": None} for t in self.job["selected_targets"]]}
            self.job["recipe_result"], self.phase, self.tick = None, "search", 0
            return self._json(route, {"job_id": JOB, "status": "running", "issues": []})
        if path.endswith("/recipes"):
            return self._json(route, {"groups": [{"name": "org.openrewrite.java.migrate.UpgradeToJava21", "display_name": "Migrate to Java 21", "description": None,
                                                  "matched_recipe_id": True, "recipes": [{"name": r, "options": {"version": 21} if i == 0 else None} for i, r in enumerate(RECIPES)],
                                                  "other_recipes_in_file": [], "artifact": self.job["recipe_result"]["artifacts"][0],
                                                  "target_ids": ["java-21"], "target_labels": ["Java 21 (LTS)"]}]})
        if path.endswith("/apply") and method == "POST":
            self.job["apply"] = _stage("running")
            self.job["apply_result"] = {
                "status": "running", "stage": "queued", "stage_label": "Waiting for another Apply job to finish",
                "jdks": {"source": 8, "rewrite": 21, "target": 21, "reasons": {}, "installs": []},
                "install": {"status": "pending", "success": None},
                "recipes": [{"index": i + 1, "name": r, "artifact": "org.openrewrite.recipe:rewrite-migrate-java:LATEST", "options": None,
                             "target_label": "Java 21 (LTS)", "status": "pending", "duration_seconds": None, "log_tail": None, "summary": None,
                             "explanation": None, "changed_files": None} for i, r in enumerate(RECIPES)],
                "recipes_failed": False, "build": None, "failure": None, "container": None, "duration_seconds": None,
                "log_file": f"/logs/{JOB}/session.txt", "execution_log": f"/jobs/{JOB}/execution.log", "download_available": False}
            self.phase, self.tick = "apply", 0
            return self._json(route, {"job_id": JOB, "status": "running"})
        if path.endswith("/apply/log"):
            return route.fulfill(status=200, body="FULL EXECUTION LOG\n" + LOG_TAIL, headers={**self._cors(), "Content-Type": "text/plain"})
        if path.endswith("/download"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("pom.xml", "<project/>")
            name = "spring-petclinic_migrated.zip" if self.job["apply"]["status"] == "done" else "spring-petclinic_partially_migrated.zip"
            return route.fulfill(status=200, body=buf.getvalue(), headers={**self._cors(), "Content-Type": "application/zip",
                                                                          "Content-Disposition": f'attachment; filename="{name}"'})
        return self._json(route, {"detail": f"mock: unhandled {method} {path}"}, 404)

    @staticmethod
    def _cors():
        return {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*", "Access-Control-Allow-Methods": "*"}

    def _json(self, route, body, status=200):
        return route.fulfill(status=status, body=json.dumps(body), headers={**self._cors(), "Content-Type": "application/json"})
