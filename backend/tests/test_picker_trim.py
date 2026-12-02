import json
from meaf_agents.recipe_picker.agent import _trim_search_repositories_result as trim
PAYLOAD = json.dumps({'items': [{'id': 1, 'name': 'a', 'owner': {'huge': 1}, 'stargazers_count': 9}]})
BLOCK = [{'type': 'text', 'text': PAYLOAD}]

def test_trim_handles_str_list_and_tuple_results():
    for raw in (PAYLOAD, BLOCK, [BLOCK, None], (BLOCK, None)):
        out = json.dumps(trim(raw), default=str)
        assert 'huge' not in out and 'stargazers_count' not in out
        assert 'name' in out and 'id' in out
