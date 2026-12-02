"""Install crisp MEAF run logging. Project-k stays paused. Run from MEAF/backend."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path


SOURCE = r'''
"""Small, factual run logs. Observe results without changing advisor choices."""
from __future__ import annotations

import inspect
import os
import uuid
from contextvars import ContextVar
from functools import wraps

_FLOW = ContextVar('meaf_log_flow', default=None)


def pick(obj, keys):
    if obj is None:
        return {}
    return {
        k: obj.get(k) if isinstance(obj, dict) else getattr(obj, k, None)
        for k in keys.split()
    }


def targets(rows):
    return [
        pick(
            t,
            'id technology from_version to_version origin '
            'recommended confidence recipe_hint',
        )
        for t in rows or []
    ]


def project(run, name, data, stage, call_id):
    """Keep key events without prompts, source files or API bodies."""
    d = data if isinstance(data, dict) else {}

    if name.startswith('KEY_'):
        result = (name[4:], data)

    elif name == 'RUN_CREATED':
        result = (
            'RUN_STARTED',
            pick(d, 'file_name source_language'),
        )

    elif name == 'DETECTION_PROFILE':
        result = (
            'SOURCE_DISCOVERY_FINAL',
            {
                **pick(
                    d,
                    'project_name build_system build_version runtimes unknowns',
                ),
                'languages': d.get('language_details') or {
                    'language': d.get('language'),
                    'versions': d.get('language_versions'),
                },
                'technologies': [
                    pick(t, 'name version type')
                    for t in d.get('technologies', [])
                ],
                'dependencies': [
                    pick(t, 'name version ecosystem')
                    for t in d.get('dependencies', [])
                ],
                'stack': [
                    pick(t, 'name version role ecosystem package')
                    for t in d.get('stack', [])
                ],
            },
        )

    elif name == 'HTTP_REQUEST':
        pending = run.__dict__.setdefault('_key_http', {})
        pending[call_id] = pick(d, 'url method')
        result = ('API_REQUEST', pending[call_id])

    elif name == 'HTTP_RESPONSE':
        request = (
            run.__dict__
            .setdefault('_key_http', {})
            .pop(call_id, {})
        )
        result = (
            'API_RESULT',
            {
                **request,
                **pick(d.get('result'), 'url status'),
                'seconds': round(d.get('duration_seconds') or 0, 2),
            },
        )

    elif name == 'RELEASE_LOOKUP_REUSED':
        result = (
            'API_DATA_REUSED',
            pick(d, 'url network_request'),
        )

    elif name == 'LAYA_STATUS':
        if run.__dict__.get('_key_laya') == d:
            return None
        run.__dict__['_key_laya'] = dict(d)
        result = (
            'LAYA_STATUS',
            pick(d, 'available enabled error'),
        )

    elif (
        name == 'MCP_TOOL_REQUEST'
        and d.get('tool') == 'search_code'
    ):
        run.__dict__.setdefault('_key_tools', {})[call_id] = True
        result = (
            'GITHUB_SEARCH_STARTED',
            {'query': d.get('inputs')},
        )

    elif name == 'MCP_TOOL_RESPONSE':
        pending = run.__dict__.setdefault('_key_tools', {})
        if not pending.pop(call_id, False):
            return None
        result = (
            'GITHUB_SEARCH_FINISHED',
            {
                'seconds': round(d.get('duration_seconds') or 0, 2),
                'note': (
                    'Search completed; verified recipe IDs '
                    'appear in the recipe result.'
                ),
            },
        )

    elif name in ('STAGE_START', 'STAGE_END'):
        result = (
            name,
            pick(d, 'name duration_seconds'),
        )

    elif name == 'STAGE_RESULT':
        job = d.get('job') or {}
        result_data = {
            'status': pick(job.get(stage), 'status error'),
        }

        if stage == 'recipe_search':
            recipes = job.get('recipe_result') or {}

            result_data['recipes'] = [
                pick(
                    r,
                    'target_id target_label recipe_id recipe_name '
                    'group_id artifact_id version repo',
                )
                for r in recipes.get('artifacts', [])
            ]

            result_data['per_target'] = [
                pick(r, 'target_id target_label status error')
                for r in recipes.get('per_target', [])
            ]

        elif stage == 'apply':
            result_data['apply'] = pick(
                job.get('apply_result'),
                'status success error message',
            )

        result = ('STAGE_STATUS', result_data)

    elif name in ('TARGET_SELECTION', 'TARGET_SELECTION_CHECK'):
        result = (
            name,
            {
                'request': d.get('request'),
                'targets': targets(d.get('targets')),
                'issues': d.get('issues', []),
            },
        )

    elif name == 'DOWNLOAD_PREPARED':
        result = (name, pick(d, 'filename'))

    elif name == 'PROCESS_REQUEST':
        result = (
            'BUILD_STARTED',
            pick(d, 'command cwd'),
        )

    elif name == 'PROCESS_RESPONSE':
        result = (
            'BUILD_FINISHED',
            {
                **pick(d.get('result'), 'return_code'),
                'seconds': round(d.get('duration_seconds') or 0, 2),
            },
        )

    elif name.endswith(('_ERROR', '_EXCEPTION')):
        details = (
            d.get('details')
            if isinstance(d.get('details'), dict)
            else d
        )

        result = (
            name,
            {
                **pick(details, 'type status'),
                'error': str(details.get('error') or '')[:1200],
            },
        )

        if name == 'HTTP_ERROR':
            request = (
                run.__dict__
                .setdefault('_key_http', {})
                .pop(call_id, {})
            )
            result[1].update(request)

    else:
        return None

    flow = _FLOW.get()

    if flow and flow['returned']:
        result = (
            result[0],
            {
                'background_after_advisor_return': True,
                'details': result[1],
            },
        )

    return result


def _emit(name, data, span):
    from meaf_agents.common.run_logging import event
    event('KEY_' + name, data, call_id=span)


def _observe(callback):
    try:
        callback()
    except Exception as exc:
        _emit(
            'LOG_SUMMARY_ERROR',
            {'type': type(exc).__name__},
            None,
        )


def detail(name, data):
    _emit(name, data, None)


def traced(kind):
    def decorate(fn):
        signature = inspect.signature(fn)

        @wraps(fn)
        def wrapped(*args, **kwargs):
            from meaf_agents.common.run_logging import current_run

            if current_run() is None:
                return fn(*args, **kwargs)

            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            a = bound.arguments
            span = uuid.uuid4().hex[:10]
            token = None

            if kind == 'advisor':
                flow = {'returned': False}
                token = _FLOW.set(flow)

            def before():
                if kind == 'releases':
                    _emit(
                        'RELEASE_LOOKUP_STARTED',
                        pick(a, 'technology ecosystem current_version'),
                        span,
                    )

                elif kind == 'recipes':
                    _emit(
                        'RECIPE_CHECK_STARTED',
                        {
                            **pick(a, 'query repo'),
                            'access': (
                                'configured'
                                if os.getenv('GITHUB_PERSONAL_ACCESS_TOKEN')
                                else 'missing_token'
                            ),
                        },
                        span,
                    )

                elif kind == 'decisions':
                    _emit(
                        'MODEL_INPUT',
                        [
                            {
                                'case': i + 1,
                                'context': card,
                                'questions': {
                                    q.id: q.options
                                    for q in questions
                                },
                            }
                            for i, (card, questions)
                            in enumerate(a['cases'])
                        ],
                        span,
                    )

                elif kind == 'fallback':
                    _emit(
                        'ADVISOR_FALLBACK',
                        {'reason': a.get('reason')},
                        span,
                    )

            def after(result):
                if kind == 'catalog':
                    rows, facts = result
                    _emit(
                        'CATALOG_MATCH',
                        {
                            'detected': facts,
                            'targets': targets(rows),
                        },
                        span,
                    )

                elif kind == 'units':
                    units, trace = result
                    _emit(
                        'OUT_OF_CATALOG',
                        {
                            'items': [
                                pick(
                                    u,
                                    'name version role ecosystem package',
                                )
                                for u in units
                            ],
                            'filter_notes': trace,
                        },
                        span,
                    )

                elif kind == 'releases':
                    info, rows = result
                    _emit(
                        'RELEASE_CANDIDATES',
                        {
                            **pick(a, 'technology current_version'),
                            'source': getattr(info, 'source', None),
                            'versions': [
                                pick(r, 'line latest lts supported')
                                for r in rows
                            ],
                            'result': (
                                'candidates_found'
                                if rows
                                else 'no_newer_supported_candidates'
                                if info
                                else 'not_found_or_unavailable'
                            ),
                        },
                        span,
                    )

                elif kind == 'decisions':
                    _emit(
                        'MODEL_DECISIONS',
                        [
                            {
                                'case': i + 1,
                                'answers': {
                                    question: pick(
                                        answer,
                                        'value source detail',
                                    )
                                    for question, answer in row.items()
                                },
                            }
                            for i, row in enumerate(result)
                        ],
                        span,
                    )

                elif kind == 'recipes':
                    status = (
                        'verified_matches'
                        if result
                        else 'no_verified_match'
                    )

                    if (
                        not result
                        and not os.getenv('GITHUB_PERSONAL_ACCESS_TOKEN')
                    ):
                        status = 'not_checked_missing_token'

                    _emit(
                        'RECIPE_CHECK_RESULT',
                        {
                            'query': a.get('query'),
                            'status': status,
                            'matches': result,
                            'note': (
                                'No verified match does not prove '
                                'no recipe exists.'
                            ),
                        },
                        span,
                    )

                elif kind == 'recommend':
                    from meaf_agents.target_advisor.compat import (
                        validate_selection,
                    )

                    rows = a['targets']
                    chosen = [t for t in rows if t.recommended]

                    _emit(
                        'RECOMMENDATION_COMPUTED',
                        {
                            'selected_ids': result,
                            'targets': targets(chosen),
                            'known_compatibility_issues': [
                                pick(issue, 'level message target_ids')
                                for issue in validate_selection(chosen, rows)
                            ] if chosen else [],
                            'note': (
                                'Computed options; FINAL_TARGETS_SENT_TO_UI '
                                'is the returned result.'
                            ),
                        },
                        span,
                    )

                elif kind == 'advisor':
                    _emit(
                        'FINAL_TARGETS_SENT_TO_UI',
                        {
                            'targets': targets(result.targets),
                            'notes': result.notes,
                            'trace': result.trace,
                        },
                        span,
                    )

            try:
                _observe(before)

                try:
                    result = fn(*args, **kwargs)
                except BaseException as exc:
                    _emit(
                        'STEP_ERROR',
                        {
                            'step': kind,
                            'type': type(exc).__name__,
                            'error': str(exc)[:1200],
                        },
                        span,
                    )
                    raise

                _observe(lambda: after(result))
                return result

            finally:
                if token is not None:
                    flow['returned'] = True
                    _FLOW.reset(token)

        return wrapped

    return decorate
'''.lstrip()


def install(check=False):
    root = Path.cwd()

    if not (root / 'pyproject.toml').is_file():
        raise RuntimeError('Run this script from MEAF/backend.')

    logger = root / 'meaf_agents/common/run_logging.py'

    if not logger.is_file():
        raise RuntimeError(
            'The earlier single-run logging update is required.'
        )

    if (
        root / 'meaf_agents/target_advisor/mistral_controller.py'
    ).exists():
        raise RuntimeError(
            'Project-k is installed here. This updater is for '
            'the version before Project-k.'
        )

    originals = {}
    changed = {}

    def read(name):
        path = root / name

        if path not in changed:
            originals[path] = (
                path.read_bytes() if path.exists() else None
            )
            changed[path] = (
                originals[path]
                .decode('utf-8-sig')
                .replace('\r\n', '\n')
                if originals[path] is not None
                else ''
            )

        return changed[path]

    def put(name, text):
        read(name)
        changed[root / name] = text

    def replace(name, old, new):
        text = read(name)

        if new in text:
            return

        if text.count(old) != 1:
            raise RuntimeError(
                f'Unsupported file layout: {name}. '
                'No files were changed.'
            )

        put(name, text.replace(old, new, 1))

    name = 'meaf_agents/common/key_steps.py'

    if read(name) and read(name) != SOURCE:
        raise RuntimeError(
            'A different key_steps.py already exists. '
            'No files were changed.'
        )

    put(name, SOURCE)

    replace(
        'meaf_agents/common/run_logging.py',
        '        try:\n            payload = json.dumps(safe(data),',
        '        try:\n'
        '            from meaf_agents.common.key_steps import project\n'
        '            shown = project(self, name, data, stage or _STAGE.get(), call_id)\n'
        '            if shown is None:\n'
        '                return\n'
        '            name, data = shown\n'
        '            payload = json.dumps(safe(data),',
    )

    hooks = {
        'meaf_agents/target_advisor/catalog.py': [
            ('match_catalog', 'catalog'),
        ],
        'meaf_agents/target_advisor/laya_decider.py': [
            ('build_units', 'units'),
            ('recommend', 'recommend'),
        ],
        'meaf_agents/target_advisor/agent_tools.py': [
            ('lookup_technology_releases', 'releases'),
            ('verify_recipe', 'recipes'),
        ],
        'meaf_agents/target_advisor/advisor.py': [
            ('_catalog_only', 'fallback'),
            ('discover_targets', 'advisor'),
        ],
        'meaf_agents/decisions/engine.py': [
            ('decide_many', 'decisions'),
        ],
    }

    for name, items in hooks.items():
        replace(
            name,
            'from __future__ import annotations\n',
            'from __future__ import annotations\n'
            'from meaf_agents.common.key_steps import traced as _key_trace, detail as _key_detail\n',
        )

        for function, kind in items:
            indent = '    ' if function == 'decide_many' else ''
            old = indent + 'def ' + function + '('

            replace(
                name,
                old,
                indent + '@_key_trace(' + repr(kind) + ')\n' + old,
            )

    name = 'meaf_agents/target_advisor/laya_decider.py'

    replace(
        name,
        '    if not releases.online:\n',
        '    if not releases.online:\n'
        '        _key_detail("RELEASE_LOOKUPS_DISABLED", {"reason": "MEAF_RELEASE_LOOKUP is false."})\n',
    )

    conditions = [
        (
            "if unit.role in GATED + ('build_tool',) and (not unit.version):",
            'Current version is unknown.',
        ),
        (
            'if budget <= 0:',
            'Registry lookup budget reached.',
        ),
        (
            "if unit.role in GATED and verdict['needs_target'].value != 'yes':",
            'Model/default decision did not request a separate target.',
        ),
        (
            'if offered >= limit:',
            'Dynamic target group limit reached.',
        ),
        (
            "if rdec['keep_candidate'].value == 'no':",
            'Recipe review rejected this candidate.',
        ),
    ]

    for condition, reason in conditions:
        indent = (
            '                '
            if 'rdec[' in condition
            else '        '
        )
        old = indent + condition + '\n'
        new = (
            old
            + indent
            + '    _key_detail("TARGET_SKIPPED", {"technology": unit.name, "reason": '
            + repr(reason)
            + '})\n'
        )
        replace(name, old, new)

    replace(
        'meaf_agents/target_advisor/agent_tools.py',
        '    except Exception:\n        return []',
        '    except Exception as exc:\n'
        '        _key_detail("RECIPE_LOOKUP_UNAVAILABLE", {"query": query, "type": type(exc).__name__, "error": str(exc)[:1200]})\n'
        '        return []',
    )

    for path, text in changed.items():
        compile(text, str(path), 'exec')

    changes = {
        path: text
        for path, text in changed.items()
        if originals[path] is None
        or originals[path]
        .decode('utf-8-sig')
        .replace('\r\n', '\n') != text
    }

    if not changes:
        print('Crisp logging is already installed.')
        return

    print(f'Checked: {len(changes)} files to add or update.')

    if check:
        print('Check only. No files changed.')
        return

    backup = (
        root
        / 'crisp_log_backups'
        / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    )

    for path in changes:
        if originals[path] is not None:
            destination = backup / path.relative_to(root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(originals[path])

    written = []

    try:
        for path, text in changes.items():
            fd, temporary_path = tempfile.mkstemp(
                dir=path.parent,
                prefix='meaf-log-',
            )

            try:
                with os.fdopen(
                    fd,
                    'w',
                    encoding='utf-8',
                    newline='\n',
                ) as stream:
                    stream.write(text)

                os.replace(temporary_path, path)

            finally:
                if os.path.exists(temporary_path):
                    os.unlink(temporary_path)

            written.append(path)

    except BaseException:
        for path in reversed(written):
            if originals[path] is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(originals[path])
        raise

    print('Installed. Backup:', backup)
    print(
        'Restart the backend and upload again. '
        'New runs use the same session.txt location.'
    )
    print('Project-k and model settings were not applied or changed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')

    try:
        install(check=parser.parse_args().check)
    except Exception as exc:
        print('Update stopped:', exc, file=sys.stderr)
        raise SystemExit(1)