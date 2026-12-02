"""Fit and calibrate Laya on CPU using seed_examples.csv."""
from __future__ import annotations
import argparse
import csv
from pathlib import Path
from meaf_agents.common.config import load_env
from meaf_agents.decisions import laya_adapter
from meaf_agents.decisions.questions import ALL, component_card
SEED = Path(__file__).with_name('seed_examples.csv')

def load_rows(path: Path, *, noul_gold: str='yes_no', score_gold: str='label') -> list[dict]:
    rows: list[dict] = []
    with path.open(encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh):
            state = component_card(name=r['name'], ecosystem=r.get('ecosystem') or None, scope=r.get('scope') or None, language=r.get('language') or None, current=r.get('current') or None, latest=r.get('latest') or None)
            gold: dict = {}
            for q in ALL:
                raw = (r.get(q.id) or '').strip()
                if raw not in q.options:
                    raise ValueError(f"{path.name}: '{raw}' is not a valid answer for '{q.id}' (row {r['name']}). Allowed: {', '.join(q.options)}")
                if q.type == 'noul' and noul_gold != 'yes_no':
                    gold[q.id] = raw == 'yes' if noul_gold == 'bool' else int(raw == 'yes')
                elif q.type == 'score' and score_gold == 'index':
                    gold[q.id] = q.options.index(raw)
                else:
                    gold[q.id] = raw
            rows.append({'state': state, 'gold': gold})
    return rows

def main() -> None:
    ap = argparse.ArgumentParser(description="Fit and calibrate Laya on this project's decision questions.")
    ap.add_argument('--examples', default=str(SEED))
    ap.add_argument('--out', default=None)
    ap.add_argument('--noul-gold', choices=['yes_no', 'bool', 'int'], default='yes_no')
    ap.add_argument('--score-gold', choices=['label', 'index'], default='label')
    args = ap.parse_args()
    load_env()
    rows = load_rows(Path(args.examples), noul_gold=args.noul_gold, score_gold=args.score_gold)
    questions = {q.id: q.laya_schema() for q in ALL}
    out = Path(args.out) if args.out else laya_adapter.calibration_dir()
    import os
    os.environ['LAYA_ENABLED'] = 'true'
    os.environ['LAYA_REQUIRE_CALIBRATION'] = 'false'
    adapter = laya_adapter.LayaAdapter()
    agent = adapter.raw_agent()
    try:
        import laya
        needed = laya.VegaAgent.min_rows(questions)
        if len(rows) < needed:
            raise SystemExit(f'Laya needs at least {needed} examples; {args.examples} has {len(rows)}.')
    except AttributeError:
        pass
    report = agent.fit(rows, questions=questions)
    out.mkdir(parents=True, exist_ok=True)
    agent.save_calibration(str(out))
    print(f'Fitted on {len(rows)} examples. Calibration saved to {out}')
    print(report)
if __name__ == '__main__':
    main()
