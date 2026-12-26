"""Offline campaign supervisor tests: fake Codex CLI only; no model calls or science claims."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/scientific-campaign-orchestrator/scripts/campaign.py'
spec = importlib.util.spec_from_file_location('campaign_module', SCRIPT)
campaign = importlib.util.module_from_spec(spec)
spec.loader.exec_module(campaign)

FAKE = r'''#!/usr/bin/env python3
import hashlib, json, os, re, subprocess, sys
from pathlib import Path
args=sys.argv
output=Path(args[args.index('--output-last-message')+1])
prompt=sys.stdin.read()
phase=re.search(r'STUDIO_PHASE=(RESEARCH|BUILD|QA)',prompt).group(1)
assert args[1:6] == ['--ask-for-approval', 'never', 'exec', '--sandbox',
                     'read-only' if phase == 'QA' else 'workspace-write']
project=Path.cwd()
folder=project/'.development/bioinformatics-studio/continuous-campaign'
if 'STUDIO_PHASE=RESEARCH' in prompt:
    n=int(os.getenv('FAKE_CANDIDATES','25'))
    state=json.loads((folder/'state.json').read_text())
    count=len(state['candidates'])
    candidates=[{'id':f'candidate-{i+count:03d}','title':f'Scientific pipeline {i+count}',
      'priority':5,'domain':'microbial','evidence_note':'Synthetic test fixture; not real science'} for i in range(n)]
    path=Path(re.search(r'Write JSON to (.*?) with schema:',prompt).group(1).strip())
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps({'candidates':candidates,'evidence_index':''}))
    response={'step':'RESEARCH','status':'READY' if n else 'NO_CANDIDATES','backlog_path':str(path),'summary':'fixture'}
elif 'STUDIO_PHASE=BUILD' in prompt:
    obj=json.loads(re.search(r'Candidate: ({.*})',prompt).group(1))
    cid=obj['id']
    if os.getenv('FAKE_SLEEP_BUILD') == '1':
        import time
        time.sleep(30)
    run=Path(re.search(r'Development run directory: (.*)',prompt).group(1).strip())
    run.mkdir(parents=True,exist_ok=True)
    evidence={}
    for name in ('scientific','manual_gui','regression','archive'):
        file=run/(name+'.txt')
        file.write_text('Synthetic test fixture only: '+name)
        evidence[name]=str(file)
    slot=Path(re.search(r'Reference build storage: (.*)',prompt).group(1))
    ledger=json.loads((slot/'ledger.json').read_text())
    archive_root=run/'published'
    archive_root.mkdir()
    kept=[]
    for role in ('metadata','result','provenance','report','viewer','export'):
        if os.getenv('FAKE_STORAGE_FAILURE')=='missing_report' and role=='report':
            continue
        item=archive_root/(role+'.txt')
        item.write_text('Synthetic '+role)
        kept.append({'path':item.name,'role':role,'sha256':hashlib.sha256(item.read_bytes()).hexdigest()})
    archive={'schema_version':2,'state':'RESULTS_ONLY','study_id':'synthetic','run_id':'synthetic',
       **{k:ledger[k] for k in ('campaign_id','candidate_id','build_id')},
       'gates':{k:True for k in ('scientific','persistence','viewer','export','provenance')},
       'retained':kept,'viewer_dependencies':['viewer.txt'],
       'inputs':[{'accession':'fixture','source_url':'https://example.invalid','license':'fixture','sha256':'a'*64,'bytes':1}],
       'provenance':{'workflow':'fixture','tools':[{'name':'fixture','version':'1'}],'parameters':{'x':1},'reproduction':'fixture'}}
    fault=os.getenv('FAKE_REFERENCE_FAILURE','')
    asset_sha=lambda data:hashlib.sha256(data.encode()).hexdigest()
    def keep(name, data, role='provenance'):
        content=json.dumps(data) if isinstance(data,dict) else data
        (archive_root/name).write_text(content)
        kept.append({'path':name,'role':role,'sha256':asset_sha(content)})
        return asset_sha(content)
    entry={'id':'fixture-tool','version':'1'}
    descriptor={**entry,'inputs':{'source':{'format':'tsv'}},'outputs':{'summary':{'format':'json'}}}
    descriptor_sha=keep('descriptor.json',descriptor)
    result=next(row['sha256'] for row in kept if row['role']=='result')
    execution_sha={'workflow':keep('workflow.txt','synthetic executable definition'),
                   'configuration':keep('config.json',{'parameters':{'x':1}} if fault!='configuration' else {}),
                   'trace':keep('trace.txt','synthetic trace'),'result':result}
    identity={'study_id':'synthetic','run_id':'synthetic'}
    execution={**identity,'status':'succeeded' if fault!='execution' else 'failed',
               'shared_engine':fault!='engine','engine':{'id':'fixture-engine','version':'1'},
               'tools':[entry], 'sha256':execution_sha}
    keep('execution.json',execution)
    keep('registry.json',{'capabilities':[{**entry,'sha256':descriptor_sha}] if fault!='registry' else []})
    keep('science.json',{'status':'PASS' if fault!='science' else 'FAIL',
                         'run_id':'synthetic','result_sha256':result,'checks':['fixture check']})
    if fault!='missing_receipt':
        keep('reference-build.json',{'schema_version':1,**identity,
             'files':{'workflow':'workflow.txt','configuration':'config.json','trace':'trace.txt',
                      'result':'result.txt','execution':'execution.json','registry':'registry.json','science':'science.json'},
             'capabilities':[{**entry,'mode':'reused','descriptor':'descriptor.json'}]})
    if os.getenv('FAKE_STORAGE_FAILURE')=='not_archived':
        archive['state']='COMPLETED'
    if os.getenv('FAKE_STORAGE_FAILURE')=='provenance':
        archive['provenance'].pop('workflow')
    if os.getenv('FAKE_STORAGE_FAILURE')=='untracked':
        (slot/'scratch'/'unknown').write_text('protected until identified')
    if os.getenv('FAKE_STORAGE_ARTIFACT')=='1':
        cli=[sys.executable,os.environ['FIXTURE_STORAGE_SCRIPT'],'--slot',str(slot)]
        item=Path(subprocess.check_output([*cli,'allocate','input','--origin','downloaded_benchmark','--source','fixture'],
                                         text=True).strip())
        item.write_text('disposable fixture')
        subprocess.run([*cli,'seal','input'],check=True,capture_output=True)
    receipt=archive_root/'manifest.json'
    receipt.write_text(json.dumps(archive))
    evidence['archive']=str(receipt)
    response={'step':'BUILD','candidate_id':cid,'status':'READY_FOR_QA','evidence':evidence,'summary':'fixture'}
    if os.getenv('FAKE_STOP_AFTER_BUILD') == '1':
        (folder/'stop.json').write_text(json.dumps({'mode':'graceful'}))
elif 'STUDIO_PHASE=QA' in prompt:
    cid=re.search(r'Candidate ID: ([a-z0-9-]+)',prompt).group(1)
    evidence=json.loads(re.search(r'Build summary and claimed evidence: ({.*})',prompt).group(1))['evidence']
    reject=os.getenv('FAKE_REJECT_ID','')==cid
    plan=json.loads(re.search(r'Storage dry run: ({.*})',prompt).group(1))
    review={k:plan[k] for k in ('campaign_id','candidate_id','build_id','archive_sha256','ledger_sha256')}
    review.update({k:True for k in ('raw_unavailable','archive_reopened','viewer_reopened','report_reopened',
                    'export_verified','provenance_verified','no_remaining_input_references','no_active_or_incomplete_runs')})
    failure=os.getenv('FAKE_STORAGE_FAILURE')
    if failure in ('viewer_reopened','report_reopened','export_verified','no_active_or_incomplete_runs'):
        review[failure]=False
    reference=json.loads(re.search(r'Reference evidence identity: ({.*})',prompt).group(1))
    ref_review={k:reference[k] for k in ('study_id','run_id','reference_sha256')}
    checks=('scientific_execution_verified','shared_engine_verified','registered_capabilities_verified',
            'workflow_reproducible','existing_evidence_preserved','campaign_artifacts_accounted_for')
    ref_review.update({key:os.getenv('FAKE_REFERENCE_FAILURE')!=key for key in checks})
    if os.getenv('FAKE_REFERENCE_FAILURE')=='altered_after_qa':
        (Path(plan['archive']).parent/'trace.txt').write_text('changed after independent QA')
    response={'step':'QA','candidate_id':cid,'status':'REJECT' if reject else 'ACCEPT',
      'summary':'Synthetic fixture; not actual QA','verified_evidence':list(evidence.values()),
      'storage_review':review,'reference_review':ref_review}
else:
    raise RuntimeError('Unknown test phase')
output.write_text(json.dumps(response))
'''


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name) / 'science-project'
        self.project.mkdir()
        self.bin = Path(self.tmp.name) / 'fake-codex'
        self.bin.write_text(FAKE)
        self.bin.chmod(0o755)
        self.state_path = self.project / campaign.REL / 'state.json'

    def command(self, *args, env=None, expect=0):
        e = dict(os.environ, FIXTURE_STORAGE_SCRIPT=str(Path(campaign.storage.__file__)))
        if env:
            e.update(env)
        cmd = [sys.executable, str(SCRIPT), '--project', str(self.project), *args]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=e, timeout=35)
        if expect is not None:
            self.assertEqual(proc.returncode, expect, (proc.stdout, proc.stderr))
        return proc

    def initialize(self, mode='batch20', daily=80, edrp=False):
        self.command('init', '--mode', mode, '--disk-floor-gb', '1',
                     '--scratch-budget-gb', '1', '--daily-call-limit', str(daily))
        if not edrp:
            data = self.state()
            data.pop('edrp_required')
            campaign.save_state(self.state_path, data)

    def test_edrp_accept_holds_without_journal_and_reuses_qa_after_resume(self):
        self.initialize(edrp=True)
        self.seed_near_milestone(completed=0)
        self.command('run', '--codex-bin', str(self.bin), '--max-completions', '1')
        state = self.state()
        self.assertEqual(state['status'], campaign.REFERENCE_PAUSE)
        self.assertEqual(state['completed_ids'], [])
        self.assertIn('edrp_qa_cache', state['candidates'][0])
        calls = state['calls_total']
        self.command('resume')
        self.command('run', '--codex-bin', str(self.bin), '--max-completions', '1')
        self.assertEqual(self.state()['calls_total'], calls)

    def state(self):
        return json.loads(self.state_path.read_text())

    def seed_near_milestone(self, completed=19):
        state = self.state()
        state['research_seeded'] = True
        state['research_rounds'] = 1
        state['completed_ids'] = [f'candidate-{i:03d}' for i in range(completed)]
        state['completed_this_cycle'] = completed
        state['candidates'] = ([{'id': cid, 'title': cid, 'status': 'VALIDATED', 'priority': 5,
                                 'attempts': 0, 'evidence': {}} for cid in state['completed_ids']] +
                               [{'id': f'candidate-{i:03d}', 'title': f'candidate-{i:03d}',
                                 'status': 'QUEUED', 'priority': 5, 'attempts': 0,
                                 'domain': 'microbial', 'evidence_note': 'fixture', 'evidence': {}}
                                for i in range(completed, completed + 6)])
        campaign.save_state(self.state_path, state)

    def test_initialize_and_status_does_not_run_codex(self):
        self.initialize()
        state = self.state()
        self.assertEqual(state['mode'], 'batch20')
        self.assertEqual(state['completed_ids'], [])
        self.assertEqual(self.command('status').returncode, 0)
        self.assertEqual(state['calls_total'], 0)
        self.command('init', expect=2)

    def test_batch20_pauses_only_after_20_independent_acceptances(self):
        self.initialize()
        self.seed_near_milestone()
        self.command('run', '--codex-bin', str(self.bin))
        state = self.state()
        self.assertEqual(state['status'], 'PAUSED_AT_20')
        self.assertEqual(len(state['completed_ids']), 20)
        self.assertEqual(state['completed_this_cycle'], 20)
        self.assertEqual(state['research_rounds'], 1)
        self.assertEqual(state['calls_total'], 2)
        self.assertEqual(len(list((self.state_path.parent / 'milestones').glob('*.json'))), 1)
        self.assertEqual(len([x for x in state['candidates'] if x['status']=='QUEUED']), 5)
        self.command('run', '--codex-bin', str(self.bin), expect=2)
        self.command('resume')
        self.assertEqual(self.state()['cycle'], 2)
        self.assertEqual(self.state()['completed_this_cycle'], 0)
        self.command('run', '--codex-bin', str(self.bin), '--max-completions', '1')
        self.assertEqual(len(self.state()['completed_ids']), 21)

    def test_continuous_does_not_pause_at_20(self):
        self.initialize('continuous')
        self.seed_near_milestone()
        self.command('run', '--codex-bin', str(self.bin), '--max-completions', '3')
        state = self.state()
        self.assertEqual(state['status'], 'READY')
        self.assertEqual(len(state['completed_ids']), 22)
        self.assertTrue(any('MILESTONE_20' in x for x in (self.state_path.parent/'events.jsonl').read_text().splitlines()))

    def test_stop_after_build_resumes_at_qa_without_duplicate_build(self):
        self.initialize()
        self.command('run', '--codex-bin', str(self.bin), env={'FAKE_STOP_AFTER_BUILD': '1'})
        s = self.state()
        self.assertEqual(s['status'], 'STOPPED')
        self.assertEqual(s['completed_ids'], [])
        self.assertEqual(s['active'], 'candidate-000')
        self.assertEqual(s['candidates'][0]['phase'], 'QA')
        before = s['calls_total']
        self.command('resume')
        self.command('run', '--codex-bin', str(self.bin), '--max-completions', '1')
        s = self.state()
        self.assertEqual(len(s['completed_ids']), 1)
        self.assertEqual(s['calls_total'], before+1)  # QA only

    def test_qa_rejection_never_counts_failed_candidate(self):
        self.initialize()
        self.command('run', '--codex-bin', str(self.bin), '--max-completions', '1',
                     env={'FAKE_REJECT_ID': 'candidate-000'})
        state = self.state()
        self.assertEqual(state['completed_ids'], [])
        self.assertEqual(state['status'], campaign.REFERENCE_PAUSE)
        self.assertEqual(state['candidates'][0]['status'], 'IN_PROGRESS')
        self.assertEqual(state['candidates'][0]['attempts'], 2)
        self.assertEqual(state['candidates'][1]['status'], 'QUEUED')

    def test_storage_acceptance_pauses_before_count_or_advancement(self):
        for reason in ('not_archived','missing_report','provenance','untracked',
                       'viewer_reopened','report_reopened','export_verified','no_active_or_incomplete_runs'):
            with self.subTest(reason=reason):
                if self.state_path.exists():
                    self.project = self.project.parent / reason
                    self.project.mkdir()
                    self.state_path = self.project / campaign.REL / 'state.json'
                self.initialize()
                env = {'FAKE_STORAGE_FAILURE':reason, 'FAKE_CANDIDATES':'2'}
                reviewed = reason in ('viewer_reopened', 'report_reopened', 'export_verified',
                                      'no_active_or_incomplete_runs')
                self.command('run','--codex-bin',str(self.bin),env=env)
                data=self.state()
                self.assertEqual(data['status'],campaign.STORAGE_PAUSE)
                self.assertEqual(data['candidates'][0]['status'],'IN_PROGRESS')
                self.assertEqual(data['candidates'][1]['status'],'QUEUED')
                self.assertFalse(data['completed_ids'])
                self.assertEqual(data['calls_total'],3 if reviewed else 2)

    def test_reference_gates_hold_candidate_and_protect_ledger(self):
        fixtures = ('missing_receipt', 'execution', 'engine', 'registry', 'science', 'configuration',
                    'scientific_execution_verified', 'shared_engine_verified', 'registered_capabilities_verified',
                    'workflow_reproducible', 'existing_evidence_preserved', 'campaign_artifacts_accounted_for',
                    'altered_after_qa')
        for fault in fixtures:
            with self.subTest(fault=fault):
                if self.state_path.exists():
                    self.project = self.project.parent / fault
                    self.project.mkdir()
                    self.state_path = self.project / campaign.REL / 'state.json'
                self.initialize()
                self.command('run','--codex-bin',str(self.bin),
                             env={'FAKE_REFERENCE_FAILURE':fault, 'FAKE_CANDIDATES':'2', 'FAKE_STORAGE_ARTIFACT':'1'})
                state=self.state()
                self.assertEqual(state['status'],campaign.REFERENCE_PAUSE)
                self.assertEqual(state['candidates'][0]['status'],'IN_PROGRESS')
                self.assertEqual(state['candidates'][1]['status'],'QUEUED')
                self.assertFalse(state['completed_ids'])
                slot=self.state_path.parent/'reference-storage'/'candidate-000'
                self.assertTrue((slot/'scratch'/'input').exists())
                self.assertFalse((slot/'reference-acceptance.json').exists())

    def test_legacy_storage_checkpoint_requires_review_without_counting_twice(self):
        self.initialize()
        self.command('run','--codex-bin',str(self.bin),env={'FAKE_STOP_AFTER_BUILD':'1','FAKE_CANDIDATES':'2'})
        state=self.state()
        state['completed_ids']=['legacy-accepted']
        state['completed_this_cycle']=1
        state['candidates'][0]['phase']='STORAGE'
        self.state_path.write_text(json.dumps(state))
        self.command('resume')
        self.command('run','--codex-bin',str(self.bin),'--max-completions','1')
        self.assertEqual(self.state()['status'],campaign.REFERENCE_PAUSE)
        self.assertEqual(self.state()['completed_ids'],['legacy-accepted'])
        self.command('resume')
        self.command('run','--codex-bin',str(self.bin),'--max-completions','1')
        self.assertEqual(self.state()['completed_ids'],['legacy-accepted','candidate-000'])

    def test_owned_data_removed_before_acceptance(self):
        self.initialize()
        self.command('run','--codex-bin',str(self.bin),'--max-completions','1',
                     env={'FAKE_STORAGE_ARTIFACT':'1'})
        data=self.state()
        self.assertEqual(data['completed_ids'],['candidate-000'])
        path=Path(data['candidates'][0]['storage_receipt'])
        receipt=json.loads(path.read_text())
        self.assertEqual(receipt['logical_bytes_deleted'],len('disposable fixture'))
        self.assertEqual(list((path.parent/'scratch').iterdir()),[])
        self.assertEqual(list((path.parent/'quarantine').iterdir()),[])

    def test_nonfinite_storage_limits_are_rejected(self):
        for option in ('--disk-floor-gb', '--scratch-budget-gb'):
            for value in ('nan', 'inf'):
                with self.subTest(option=option, value=value):
                    self.command('init', option, value, expect=2)
                    self.assertFalse(self.state_path.exists())

    def test_daily_budget_requires_resume_explicitly(self):
        self.initialize(daily=2)
        self.command('run', '--codex-bin', str(self.bin))
        s = self.state()
        self.assertEqual(s['status'], 'PAUSED_CALL_BUDGET')
        self.assertEqual(s['calls_total'], 2)
        self.command('resume')
        self.command('run', '--codex-bin', str(self.bin))
        self.assertEqual(self.state()['status'], 'PAUSED_CALL_BUDGET')

    def test_unsafe_receipt_path_and_science_gate_fail_closed(self):
        self.initialize()
        outside = Path(self.tmp.name) / 'forbidden.txt'
        outside.write_text('outside')
        with self.assertRaises(ValueError):
            campaign.check_within(self.project, str(outside))
        with self.assertRaises(ValueError):
            campaign.check_within(self.project, '../forbidden.txt')
        with self.assertRaises(ValueError):
            campaign.validate_evidence(self.project, {'scientific':str(outside)})

    def test_immediate_stop_interrupts_live_codex_subprocess(self):
        self.initialize()
        cmd = [sys.executable, str(SCRIPT), '--project', str(self.project),
               'run', '--codex-bin', str(self.bin)]
        env = dict(os.environ, FAKE_SLEEP_BUILD='1')
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        try:
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                state = self.state()
                if state['active'] is not None and state['calls_total'] >= 2:
                    break
                time.sleep(.15)
            else:
                self.fail('Fake subprocess did not start a build')
            self.command('stop', '--immediate')
            proc.communicate(timeout=15)
            state = self.state()
            self.assertEqual(state['status'], 'STOPPED')
            self.assertEqual(state['completed_ids'], [])
            self.assertEqual(state['active'], 'candidate-000')
            self.assertFalse((self.state_path.parent / 'worker.lock').exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_stale_lock_recovers_only_when_worker_pid_is_dead(self):
        self.initialize()
        lock = self.state_path.parent / 'worker.lock'
        lock.write_text(json.dumps({'pid': 99999999, 'created_at': 'fixture'}))
        self.command('resume')
        self.assertFalse(lock.exists())
        lock.write_text(json.dumps({'pid': os.getpid(), 'created_at': 'fixture'}))
        self.command('resume', expect=2)
        self.assertTrue(lock.exists())

    def test_stop_marker_and_restart_state(self):
        self.initialize()
        self.command('stop')
        self.command('run', '--codex-bin', str(self.bin), expect=2)
        self.command('resume')
        self.command('run', '--codex-bin', str(self.bin), '--max-completions','1')
        self.assertEqual(len(self.state()['completed_ids']), 1)


if __name__ == '__main__':
    unittest.main()
