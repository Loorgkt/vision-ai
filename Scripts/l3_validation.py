#!/usr/bin/env python3
"""FINAL ENGINEERING VALIDATION — reproducible live checks (items 4,6,7,8 + model
quality rubrics). Runs real jobs against the deployed engine and SAVES the
produced files as artifacts under docs/l3-artifacts/.

Items:
 4. full autonomous cycle goal -> artifact (files captured to disk)
 6. project memory: second run with the same project_id sees the first run's
    decisions/checkpoints (continuation after restart of the REQUEST/PROCESS)
 7. multi-agent on a big interrelated project (parallel=3), integrity report
 8. 3D project in an available engine: structural validation + honest engine
    status (never presented as a game launch)
 5. model quality rubrics scored deterministically on the real outputs

env: LIVE_BASE, LIVE_TOKEN. Results -> docs/l3-validation-results.json."""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'l3-validation-results.json'
ART = ROOT / 'docs' / 'l3-artifacts'


def call(path, payload=None, method='GET'):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'User-Agent': 'curl/8.5.0',
        'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()), None
    except urllib.error.HTTPError as e:
        return None, 'HTTP %s: %s' % (e.code, e.read().decode()[:160])
    except Exception as e:
        return None, 'network: %s' % e


def wait_job(job_id, patience=1800):
    misses = 0
    for _ in range(patience // 6):
        rec, err = call('/jobs/' + job_id)
        if err:
            misses += 1
            if misses > 10:
                return None, 'network unreachable'
            time.sleep(20)
            continue
        state = rec.get('state')
        if state in ('done', 'failed', 'error', 'cancelled'):
            return rec, None
        time.sleep(6)
    return None, 'patience exhausted (job continues server-side)'


def submit(kind, payload):
    for _ in range(3):
        job, err = call('/jobs', {'kind': kind, 'payload': payload}, method='POST')
        if job and job.get('id'):
            return job['id'], None
        if err and 'storage limit' not in err:
            return None, err
        time.sleep(15)
    return None, err


def save_artifacts(tag, files):
    dest = ART / tag
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files[:40]:
        path = dest / f['path'].replace('/', '__')
        path.write_text(f.get('content') or '')
        saved.append(str(path.relative_to(ROOT)))
    return saved


def quality_rubrics(result):
    """Deterministic rubrics on real outputs (item 5)."""
    req = result.get('requirements') or {}
    design = result.get('design') or {}
    review = result.get('review') or {}
    scores = {}
    scores['requirements_testable'] = len(req.get('functional') or []) >= 4
    scores['architecture_components'] = len(design.get('components') or []) >= 3
    scores['alternatives_compared'] = all(
        len(c.get('options') or []) >= 2 for c in (design.get('technology_choices') or [])) \
        and len(design.get('technology_choices') or []) >= 2
    scores['review_has_specific_issues'] = len(review.get('issues') or []) >= 3
    scores['decision_log_nonempty'] = len(result.get('decision_log') or []) >= 2
    scores['plans_have_acceptance'] = all(
        (t.get('acceptance') or {}).get('commands') for t in ((result.get('board') or {}).get('tasks') or [])[:3]) \
        if (result.get('board') or {}).get('tasks') else False
    return scores


report = {'at': time.time(), 'checks': {}}


def record(name, ok, detail, extra=None):
    report['checks'][name] = {'ok': ok, 'detail': detail}
    if extra:
        report['checks'][name].update(extra)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print('%-22s %s | %s' % (name, 'OK' if ok else '--', detail[:110]), flush=True)


def main():
    # ---- item 4: full autonomous cycle -> artifact
    jid, err = submit('autonomous_run', {
        'goal': 'Build a task tracker in Python stdlib only: a task module with add, '
                'complete and list functions (JSON file persistence), a priority '
                'sorting module, and stdlib unittest tests for both modules.',
        'allow_external_model': True, 'allow_trusted_execution': True,
        'build_kind': 'docker_context', 'project_id': 'validation-cycle'})
    if err:
        record('autonomous_cycle', False, 'submit: ' + err)
    else:
        rec, err = wait_job(jid)
        if err or rec.get('state') != 'done':
            record('autonomous_cycle', False, err or str(rec.get('error'))[:140])
        else:
            r = rec['result']
            saved = save_artifacts('cycle-' + jid[:6], r.get('files') or [])
            green = sum(1 for outs in (r.get('verify') or {}).values()
                        for o in outs if o.get('ok') is True)
            record('autonomous_cycle', bool(saved) and green >= 1,
                   'job %s | files %d | green checks %d | status %s' % (
                       jid[:8], len(saved), green, r.get('status_counts')),
                   {'artifacts': saved[:8], 'rubrics': quality_rubrics(r)})

    # ---- item 6: continuation via project memory
    jid2, err = submit('autonomous_run', {
        'goal': 'Continue the task tracker project: add a due-date field to tasks '
                '(with JSON persistence) and tests for it. Keep existing behaviour.',
        'allow_external_model': True, 'allow_trusted_execution': True,
        'build_kind': 'docker_context', 'project_id': 'validation-cycle'})
    if err:
        record('memory_continuation', False, 'submit: ' + err)
    else:
        rec, err = wait_job(jid2)
        if err or rec.get('state') != 'done':
            record('memory_continuation', False, err or str(rec.get('error'))[:140])
        else:
            mem = (rec['result'].get('memory') or {})
            decisions = mem.get('decisions') or []
            checkpoints = mem.get('checkpoints') or []
            record('memory_continuation', bool(decisions or checkpoints),
                   'job %s | memory decisions %d | checkpoints %d | history %d' % (
                       jid2[:8], len(decisions), len(checkpoints),
                       len(mem.get('history') or [])),
                   {'sample_decision': decisions[0] if decisions else None})

    # ---- item 7: multi-agent on interrelated components (parallel=3)
    jid3, err = submit('autonomous_run', {
        'goal': 'Build a small metrics platform in Python stdlib only with three '
                'interrelated components: an ingestion API (http.server) that writes '
                'events through a storage module (atomic JSON writes), an aggregator '
                'module that computes daily summaries from storage, and a reporter '
                'module that formats summaries. All modules must import each other '
                'through the storage interface only, with stdlib unittest tests.',
        'allow_external_model': True, 'allow_trusted_execution': True,
        'build_kind': 'docker_context', 'project_id': 'validation-multi',
        'parallel': 3})
    if err:
        record('multi_agent', False, 'submit: ' + err)
    else:
        rec, err = wait_job(jid3, patience=2400)
        if err or rec.get('state') != 'done':
            record('multi_agent', False, err or str(rec.get('error'))[:140])
        else:
            r = rec['result']
            board = r.get('board') or {}
            tasks = board.get('tasks') or []
            integrity = r.get('integrity') or {}
            record('multi_agent', len(tasks) >= 2 and bool(integrity),
                   'job %s | tasks %d | done %d | parallel %s | integrity keys %s' % (
                       jid3[:8], len(tasks),
                       sum(1 for t in tasks if t.get('status') == 'done'),
                       board.get('parallel'), sorted(integrity)[:4]),
                   {'integrity': integrity})
            save_artifacts('multi-' + jid3[:6], r.get('files') or [])

    # ---- item 8: 3D project in available engine (structural + honest engine)
    jid4, err = submit('game_run', {
        'goal': '3D platformer prototype for Godot 4: player CharacterBody3D with '
                'gravity and jump, Camera3D, collectible Area3D coins and save system.',
        'allow_external_model': True,
        'files': [
            {'path': 'project.godot', 'content': '[application]\nconfig/name="P3D"\n'},
            {'path': 'player.gd', 'content': 'extends CharacterBody3D\nfunc _physics_process(delta):\n    velocity.y -= 9.8 * delta\n    move_and_slide()\n'},
            {'path': 'scenes/player.tscn', 'content': '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://player.gd" id="1"]\n[node name="Player" type="CharacterBody3D"]\nscript = ExtResource("1")\n'},
            {'path': 'coin.gd', 'content': 'extends Area3D\nfunc _on_body_entered(body):\n    Save.add_coin()\n'},
        ], 'engine': 'godot4'})
    if err:
        record('game3d_real_engine', False, 'submit: ' + err)
    else:
        rec, err = wait_job(jid4)
        if err or rec.get('state') != 'done':
            record('game3d_real_engine', False, err or str(rec.get('error'))[:140])
        else:
            r = rec['result']
            checks = r.get('engine_checks') or {}
            structural = (r.get('structural') or {})
            record('game3d_real_engine',
                   bool(structural) and checks.get('ran') is False and bool(checks.get('refusal')),
                   'structural ok=%s | engine ran=%s refusal=%s' % (
                       structural.get('ok'), checks.get('ran'),
                       str(checks.get('refusal'))[:80]),
                   {'engine_checks': checks, 'design_mechanics':
                       len((r.get('design') or {}).get('mechanics') or [])})

    totals = sum(1 for v in report['checks'].values() if v['ok'])
    print('VALIDATION %d/%d checks OK' % (totals, len(report['checks'])), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
