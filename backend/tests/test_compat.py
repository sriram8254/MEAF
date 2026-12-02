from meaf_agents.target_advisor.catalog import match_catalog
from meaf_agents.target_advisor.compat import has_errors, validate_selection
from meaf_agents.target_advisor.models import MigrationTarget
from meaf_agents.version_detection.models import CurrentWorkspaceProfile as P, Dependency, Technology

def daytrader():
    return P(language=['Java'], language_versions=['1.8'], build_system='Maven', technologies=[Technology(name='Java EE', version='7.0'), Technology(name='Servlet', version='3.1'), Technology(name='WebSphere Liberty', version='8.5.5.6+'), Technology(name='Apache Derby', version='10.14.2.0')], dependencies=[Dependency(name='javaee-api', version='7.0'), Dependency(name='JSTL', version='1.1.1')])

def pick(universe, *ids):
    by = {t.id: t for t in universe}
    return [by[i] for i in ids]

def test_daytrader_is_java_ee_7_not_jakarta_7():
    targets, facts = match_catalog(daytrader())
    jak = next((t for t in targets if t.id == 'jakarta-ee-9'))
    assert jak.from_label == 'Java EE 7.0'
    assert 'Java EE 7.0' in facts and 'Java 8' in facts

def test_one_per_technology_is_enforced():
    u, _ = match_catalog(daytrader())
    issues = validate_selection(pick(u, 'java-11', 'java-17'), u)
    assert has_errors(issues) and 'alternatives' in issues[0].message

def test_valid_combination_across_technologies():
    u, _ = match_catalog(daytrader())
    issues = validate_selection(pick(u, 'java-17', 'jakarta-ee-10'), u)
    assert not has_errors(issues)

def test_requirement_checked_against_end_state():
    u, _ = match_catalog(daytrader())
    bad = validate_selection(pick(u, 'jakarta-ee-10'), u)
    assert has_errors(bad) and 'Java 11+' in bad[0].message
    assert not has_errors(validate_selection(pick(u, 'java-11', 'jakarta-ee-10'), u))
    assert has_errors(validate_selection(pick(u, 'java-11', 'jakarta-ee-11'), u))
    assert not has_errors(validate_selection(pick(u, 'java-17', 'jakarta-ee-11'), u))

def test_regression_null_items_in_llm_profile_do_not_fail_the_analysis():
    p = P(language=['Java'], language_versions=['1.8', None, None], runtimes=[None, 'Open Liberty'])
    assert p.language_versions == ['1.8'] and p.runtimes == ['Open Liberty']
    assert 'java-17' in [t.id for t in match_catalog(p)[0]]
