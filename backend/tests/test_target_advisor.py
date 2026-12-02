import pytest
from meaf_agents.common.aio import run_async
from meaf_agents.target_advisor import advisor
from meaf_agents.target_advisor.catalog import match_catalog, normalize_java, parse_version
from meaf_agents.version_detection.models import CurrentWorkspaceProfile as P, Dependency, Technology

def legacy_profile():
    return P(language=['Java'], language_versions=['1.8'], build_system='Maven', technologies=[Technology(name='Spring Boot', version='2.7.5')], dependencies=[Dependency(name='junit:junit', version='4.13.2'), Dependency(name='javax.servlet:javax.servlet-api', version='4.0.1'), Dependency(name='log4j:log4j', version='1.2.17')], testing_frameworks=['JUnit 4.13.2'])

def ids(ts):
    return [t.id for t in ts]

def test_version_parsing_and_java_zero_fix():
    assert parse_version('Log4j 1.2.17') == (1, 2, 17)
    assert parse_version('log4j') is None
    assert normalize_java(parse_version('1.8.0_292')) == (8, 0)
    assert normalize_java(parse_version('1.0')) == (1, 0)

def test_legacy_project_gets_dynamic_targets():
    targets, facts = match_catalog(legacy_profile())
    got = ids(targets)
    assert got[:4] == ['java-11', 'java-17', 'java-21', 'java-25']
    assert 'spring-boot-3.5' in got and 'junit-4-to-5' in got and ('log4j-1-to-2' in got)
    assert 'Java 8' in facts and 'Spring Boot 2.7.5' in facts

def test_repeated_runs_are_identical():
    runs = {advisor.discover_targets(legacy_profile().model_dump()).model_dump_json() for _ in range(4)}
    assert len(runs) == 1

def test_run_async_in_thread_and_timeout():
    import asyncio
    import threading

    async def work(x):
        await asyncio.sleep(0.01)
        return x * 2
    box = {}
    t = threading.Thread(target=lambda: box.setdefault('r', run_async(work(21))))
    t.start()
    t.join()
    assert box['r'] == 42
    with pytest.raises(TimeoutError):
        run_async(asyncio.sleep(5), timeout=0.05)
