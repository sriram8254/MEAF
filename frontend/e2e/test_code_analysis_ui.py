"""End-to-end UI journeys in a real browser (see conftest.py for how to run them)."""
import re

from playwright.sync_api import expect

LONG = 60_000


def upload_and_analyze(page, project_zip):
    page.set_input_files("input[type=file]", str(project_zip))
    expect(page.get_by_text("spring-petclinic.zip")).to_be_visible()
    page.get_by_role("button", name="Analyze source code").click()
    expect(page.get_by_role("button", name=re.compile("Analyzing source code"))).to_be_visible()


def reach_apply(page, project_zip):
    upload_and_analyze(page, project_zip)
    expect(page.get_by_role("heading", name="Version analysis complete.")).to_be_visible(timeout=LONG)
    expect(page.locator(".ca-hero")).to_contain_text("Java 8")
    expect(page.locator(".ca-hero")).not_to_contain_text("Java Java")          # regression: old "Java Java 8"
    page.get_by_role("button", name="Choose migration target").click()
    expect(page.get_by_role("heading", name="What do you want to migrate to?")).to_be_visible()
    page.get_by_role("radio", name=re.compile("Java 21 \\(LTS\\)")).click(timeout=LONG)
    find = page.get_by_role("button", name="Find recipes for 1 target")
    expect(find).to_be_enabled(timeout=LONG)
    find.click()
    expect(page.get_by_role("heading", name="Finding the right OpenRewrite recipes…")).to_be_visible()
    expect(page.get_by_role("heading", name="Recipes found for 1 of 1 target.")).to_be_visible(timeout=LONG)
    page.get_by_role("button", name="View recipes").click()
    expect(page.get_by_role("heading", name="3 recipes across 1 artifact")).to_be_visible()
    page.get_by_role("button", name="Apply recipes").click()
    expect(page.get_by_role("heading", name="Applying recipes and building the project…")).to_be_visible(timeout=LONG)


def test_successful_migration_journey(ui, project_zip):
    page = ui()
    reach_apply(page, project_zip)
    # live progress: the baseline build and then a recipe in APPLYING state are shown while it runs
    expect(page.locator(".ca-step.active", has_text="Baseline build")).to_be_visible(timeout=LONG)
    expect(page.locator(".ca-status-pill.applying").first).to_be_visible(timeout=LONG)
    expect(page.get_by_text("Java 8 (downloaded) · Java 21 (cached)")).to_be_visible()
    expect(page.get_by_role("heading", name="Recipes applied and the migrated project builds.")).to_be_visible(timeout=LONG)
    expect(page.locator(".ca-status-pill.done")).to_have_count(3)
    expect(page.locator(".ca-tile", has_text="FINAL BUILD")).to_contain_text("SUCCESS")
    expect(page.locator(".ca-failure")).to_have_count(0)
    page.get_by_role("button", name="Continue to download").click()
    expect(page.get_by_role("heading", name="Your migrated project is ready.")).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download zip").click()
    assert download.value.suggested_filename == "spring-petclinic_migrated.zip"


def test_failed_recipe_is_presented_clearly(ui, project_zip):
    page = ui(fail_recipe=2)
    reach_apply(page, project_zip)
    expect(page.get_by_role("heading", name="Recipe 2 failed during OpenRewrite execution.")).to_be_visible(timeout=LONG)
    failure = page.locator(".ca-failure")
    expect(failure).to_contain_text("org.openrewrite.java.migrate.lang.StringRulesRecipes")
    expect(failure).to_contain_text("OpenRewrite execution")
    expect(failure).to_contain_text("The recipe name was not found in the recipe artifact.")
    # raw Maven output stays hidden until asked for
    expect(page.locator(".ca-log")).to_have_count(0)
    expect(page.get_by_text("SomeFrame.java:42")).to_have_count(0)
    page.get_by_role("button", name="Show technical details").click()
    expect(page.locator(".ca-log")).to_contain_text("SomeFrame.java:42")
    expect(page.locator(".ca-status-pill.done")).to_have_count(1)
    expect(page.locator(".ca-status-pill.failed")).to_have_count(1)
    expect(page.locator(".ca-status-pill.skipped")).to_have_count(1)
    expect(page.locator(".ca-step.skipped", has_text="Final build")).to_be_visible()
    expect(page.get_by_role("button", name="Continue to download")).to_have_count(0)
    with page.context.expect_page() as log_page:
        page.get_by_role("link", name="Open the full build log").click()
    expect(log_page.value.locator("body")).to_contain_text("FULL EXECUTION LOG")
    page.get_by_role("button", name="Download the partial result").click()
    expect(page.get_by_role("heading", name="The migration did not complete.")).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download zip").click()
    assert download.value.suggested_filename == "spring-petclinic_partially_migrated.zip"


def test_analysis_error_stays_visible(ui, project_zip):
    page = ui(analysis_error="Version detection agent timed out.")
    upload_and_analyze(page, project_zip)
    alert = page.locator(".ca-error-box")
    expect(alert).to_contain_text("Version detection agent timed out.", timeout=LONG)
    page.wait_for_timeout(6000)                                  # the old toast vanished after 5 s
    expect(alert).to_be_visible()
    expect(page.get_by_role("button", name="Analyze source code")).to_be_enabled()


def test_short_network_outage_is_retried(ui, project_zip):
    page = ui(flaky_polls=2)
    upload_and_analyze(page, project_zip)
    expect(page.locator(".ca-connection")).to_contain_text("retrying", timeout=LONG)
    expect(page.get_by_role("heading", name="Version analysis complete.")).to_be_visible(timeout=LONG)
    expect(page.locator(".ca-connection")).to_have_count(0)


def test_lost_job_after_backend_restart_is_explained(ui, project_zip):
    page = ui(lose_job_after=1)
    upload_and_analyze(page, project_zip)
    expect(page.locator(".ca-error-box")).to_contain_text("no longer exists on the server", timeout=LONG)


def test_guided_pipeline_landing_page_still_renders(ui):
    page = ui(path="/")
    expect(page.get_by_role("heading", name="From Intent to Assurance. Modernize with Evidence.")).to_be_visible()
    page.get_by_role("button", name=re.compile("Begin modernization planning")).click()
    expect(page.locator("main")).to_be_visible()
