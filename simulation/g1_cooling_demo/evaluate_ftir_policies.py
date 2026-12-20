"""Record and independently replay one episode per policy on a shared FTIR task."""
import argparse
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

import native_chain_replay
from native_chain_replay import episode_budget_steps, replay, sha
from run_ftir_policy import private_cache, run


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2) + '\n', encoding='utf8')
    tmp.replace(path)


def score(result, archive_sha, steps):
    task = result['physical']['task_outcome']
    if (result['source_sha256'] != archive_sha or result['steps'] != steps
            or result['device_updates'] != steps or result['native_replay_exact'] is not True):
        raise ValueError('Replay does not cover this recording')
    checks = task.get('checks', {})
    failed = [k for k, v in checks.items() if v is not True]
    complete = (task['incomplete'] is False and task.get('native_steps') == steps
                and bool(checks) and isinstance(task['passed'], bool))
    passed = complete and task['passed'] and not failed and task['failure'] is None
    return dict(scored=complete, passed=passed, native_steps=steps, failed_checks=failed,
                failure=None if passed else task.get('failure') or
                (', '.join(failed) if failed else 'incomplete task evidence'))


def episode(directory, policy, args, config):
    archive = directory/'native_chain.zip'
    report = directory/'result.json'
    record = directory/'policy_record.json'
    if not directory.exists():
        directory.mkdir(parents=True)
        for name in ('world.xml', 'contract.json'):
            (directory/name).symlink_to(args.prepared/name)
        try:
            receipt = run(directory, policy, args.public, args.budget_s, args.response_timeout_s,
                          model_cache=args.model_cache)
        except Exception as exc:
            receipt = dict(recorded=False, error=type(exc).__name__, detail=str(exc)[:512])
        save(record, receipt)
    if not record.exists():
        raise ValueError('Interrupted recording. Preserve this directory and start a fresh comparison.')
    receipt = json.loads(record.read_bytes())
    if not receipt['recorded']:
        return dict(scored=False, passed=False, failure=receipt['error']+': '+receipt['detail'])
    with ZipFile(archive) as z:
        meta = json.loads(z.read('metadata.json'))
    if (meta['contract_sha256'] != config['contract'] or meta['world_sha256'] != config['world']
            or meta['episode_budget_steps'] != config['steps'] or meta['steps'] != receipt['native_steps']
            or meta['policy_interface']['entry_sha256'] != sha(policy/'main.py')
            or meta['policy_interface']['public_xml_sha256'] != config['public_xml']
            or meta['mjb_sha256'] != receipt['mjb_sha256']):
        raise ValueError('Recording differs from the declared comparison')
    digest = sha(archive)
    if report.exists():
        previous = score(json.loads(report.read_bytes()), digest, meta['steps'])
        if previous['scored']:
            return dict(previous, termination=receipt['termination'])
    tmp = report.with_suffix('.pending')
    tmp.unlink(missing_ok=True)
    # Native replay writes its report before exiting 1 on a task failure.
    try:
        replay(archive, tmp, evidence=args.prepared, model_cache=args.model_cache,
               budget_s=args.budget_s, instrument_contract=args.instrument_contract, setup=args.setup)
    except SystemExit as exc:
        if exc.code != 1 or not tmp.is_file():
            raise RuntimeError(f'Replay exited {exc.code} without a task result') from exc
    outcome = score(json.loads(tmp.read_bytes()), digest, meta['steps'])
    tmp.replace(report)
    return dict(outcome, termination=receipt['termination'])


def compare(args, policies):
    stage = args.instrument_contract or args.prepared/'placement/stage78/contract.json'
    setup = args.setup or stage.parent/'prepared_setup_review.json'
    contract = args.prepared/'contract.json'
    config = dict(steps=episode_budget_steps(json.loads(contract.read_bytes()), args.budget_s),
                  budget_s=args.budget_s, model_cache=str(args.model_cache),
                  response_timeout_s=args.response_timeout_s, prepared=str(args.prepared),
                  contract=sha(contract), world=sha(args.prepared/'world.xml'),
                  laboratory=sha(args.prepared/'laboratory_import.json'), instrument=sha(stage),
                  setup=sha(setup), public=str(args.public), public_xml=sha(args.public/'world.xml'),
                  isolation=sha(args.public.parents[1]/'actor_isolation.json'),
                  replay_source=sha(Path(native_chain_replay.__file__)),
                  policies={k: [str(v), sha(v/'main.py')] for k,v in policies.items()})
    path = args.output/'comparison.json'
    if path.exists():
        if json.loads(path.read_bytes()) != config:
            raise ValueError('Inputs changed. Use a new output directory.')
    elif (args.output/'episodes').exists():
        raise ValueError('Existing episodes without comparison metadata')
    else:
        save(path, config)
    rows = {}
    for label, policy in policies.items():
        try:
            rows[label] = episode(args.output/'episodes'/label, policy, args, config)
        except Exception as exc:
            rows[label] = dict(scored=False, passed=False, failure=f'{type(exc).__name__}: {exc}'[:512])
        save(args.output/'summary.json', dict(requested=len(policies), processed=len(rows),
             scored=sum(r['scored'] for r in rows.values()), passed=sum(r['passed'] for r in rows.values()),
             policies=rows))
        print(label, json.dumps(rows[label]), flush=True)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('prepared','public','output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--policy', nargs=2, metavar=('LABEL','DIRECTORY'), action='append', required=True)
    parser.add_argument('--budget-s', type=float, required=True)
    parser.add_argument('--response-timeout-s', type=float, default=10.)
    for key in ('model-cache','instrument-contract','setup'):
        parser.add_argument('--'+key, type=Path)
    args = parser.parse_args(argv)
    if not math.isfinite(args.response_timeout_s) or args.response_timeout_s <= 0:
        parser.error('Expected a finite positive response timeout')
    args.prepared, args.public, args.output = (p.resolve() for p in (args.prepared,args.public,args.output))
    args.model_cache = (args.model_cache or args.prepared.parent/'native_models').resolve()
    policies = {}
    for label, path in args.policy:
        if label in policies or not re.fullmatch(r'[a-zA-Z0-9][\w.-]*', label):
            parser.error('Use unique policy labels without path separators')
        policy = policies[label] = Path(path).resolve()
        private_cache(args.output, policy, args.public, args.model_cache)
        private_cache(args.prepared, policy, args.public, args.model_cache)
        for override in (args.instrument_contract, args.setup):
            if override:
                private_cache(override.resolve(), policy, args.public, args.model_cache)
    import fcntl  # Linux host. An interrupted launcher releases its lock automatically.
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output/'.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = compare(args, policies)
    if not all(row['scored'] for row in rows.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
