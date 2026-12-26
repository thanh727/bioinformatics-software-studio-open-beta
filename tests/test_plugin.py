"""Offline Plugin packaging, dry-run and data-preserving installation tests."""
from __future__ import annotations
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))

def module(name:str):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/f'{name}.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class PluginTests(unittest.TestCase):
    def test_manifest_and_skills(self):
        self.assertEqual(module('validate_plugin').validate(ROOT),[])
    def test_local_install_dry_run_apply_refuse_overwrite(self):
        installer=module('install_local_plugin')
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);repo=base/'repo';repo.mkdir();home=base/'home';home.mkdir()
            report=installer.run(ROOT,'repo',repo,home,False)
            self.assertEqual(report['mode'],'DRY_RUN')
            self.assertFalse((repo/'plugins').exists())
            installer.run(ROOT,'repo',repo,home,True)
            path=repo/'.agents/plugins/marketplace.json'
            self.assertEqual(len(json.loads(path.read_text())['plugins']),1)
            self.assertTrue((repo/'plugins/bioinformatics-software-studio/plugin.json').is_file())
            with self.assertRaises(FileExistsError):installer.run(ROOT,'repo',repo,home,True)
    def test_personal_path_is_relative_to_home(self):
        installer=module('install_local_plugin')
        with tempfile.TemporaryDirectory() as d:
            h=Path(d)
            report=installer.run(ROOT,'personal',None,h,False)
            self.assertEqual(report['entry']['source']['path'],'./.codex/plugins/bioinformatics-software-studio')
            self.assertFalse((h/'.codex').exists())
    def test_agent_install_no_overwrite(self):
        installer=module('install_codex_agents')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/'repo';repo.mkdir()
            installer.run(ROOT,'repo',repo,root,False)
            self.assertFalse((repo/'.codex').exists())
            installer.run(ROOT,'repo',repo,root,True)
            self.assertEqual(len(list((repo/'.codex/agents').glob('*.toml'))),5)
            with self.assertRaises(FileExistsError):installer.run(ROOT,'repo',repo,root,True)
    def test_plugin_archive_single_root(self):
        pkg=module('package_plugin')
        with tempfile.TemporaryDirectory() as d:
            archive,digest=pkg.package(ROOT,Path(d))
            self.assertEqual(len(digest),64)
            self.assertTrue((Path(d)/(archive.name+'.sha256')).exists())
            with zipfile.ZipFile(archive) as z:
                names=z.namelist()
                self.assertTrue(all(n.startswith(ROOT.name+'/') for n in names))
                self.assertEqual(sum(n.endswith('/SKILL.md') for n in names),13)
                self.assertIsNone(z.testzip())
            with self.assertRaises(FileExistsError):pkg.package(ROOT,Path(d))
    def test_goal_bootstrap_is_additive(self):
        bootstrap=ROOT/'skills/scientific-studio-orchestrator/scripts/bootstrap_goal.py'
        with tempfile.TemporaryDirectory() as d:
            cmd=[sys.executable,str(bootstrap),'--repo',d,'--slug','example-goal','--title','A new project']
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            self.assertTrue((Path(d)/'.development/bioinformatics-studio/example-goal/STATUS.json').exists())

if __name__=='__main__':unittest.main()

class IntegrityAndPanelTests(unittest.TestCase):
    def test_existing_marketplace_preserved(self):
        installer=module('install_local_plugin')
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);repo=base/'repo';repo.mkdir()
            cat=repo/'.agents/plugins/marketplace.json';cat.parent.mkdir(parents=True)
            original={'name':'existing','interface':{'displayName':'Existing'},'plugins':[{'name':'another-plugin','source':{'source':'local','path':'./plugins/another-plugin'},'policy':{'installation':'AVAILABLE','authentication':'ON_INSTALL'},'category':'Developer Tools'}]}
            cat.write_text(json.dumps(original))
            installer.run(ROOT,'repo',repo,base,True)
            updated=json.loads(cat.read_text())
            self.assertEqual(updated['plugins'][0],original['plugins'][0])
            self.assertEqual(updated['plugins'][1]['name'],'bioinformatics-software-studio')

    def test_five_person_panel_validation_and_honesty(self):
        import csv
        spec=importlib.util.spec_from_file_location('validate_panel',ROOT/'skills/novice-usability-lab/scripts/validate_panel.py')
        panel=importlib.util.module_from_spec(spec);spec.loader.exec_module(panel)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            for n in panel.REQUIRED:
                if n.endswith('.json') or n.endswith('.csv'):continue
                (path/n).write_text('Verified non-empty report',encoding='utf-8')
            (path/'reviews').mkdir()
            for i in range(1,6):(path/'reviews'/f'U{i:02d}.md').write_text('Simulated review',encoding='utf-8')
            manifest={'panel_type':'AI_SIMULATED_UNDERGRAD_NONCODERS','actual_human_participants':0,'local_ai':'OFF','library_isolation':'VERIFIED_COPY','students':[{'id':f'U{i:02d}','pipeline':f'DOMAIN-{i}','domain':'microbial bioinformatics','task':'Run an analysis','session_status':'COMPLETED','review':f'reviews/U{i:02d}.md'} for i in range(1,6)]}
            (path/'panel_manifest.json').write_text(json.dumps(manifest))
            with (path/'findings.csv').open('w',newline='',encoding='utf-8') as fp:csv.writer(fp).writerow(panel.FIELDS)
            self.assertEqual(panel.validate(path)[0],[])
            manifest['actual_human_participants']=5
            (path/'panel_manifest.json').write_text(json.dumps(manifest))
            self.assertTrue(panel.validate(path)[0])

    def test_unrun_handoff_does_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            bootstrap=ROOT/'skills/scientific-studio-orchestrator/scripts/bootstrap_goal.py'
            handoff=ROOT/'skills/scientific-studio-orchestrator/scripts/validate_handoff.py'
            cmd=[sys.executable,str(bootstrap),'--repo',d,'--slug','gate-test','--title','Gate test']
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            check=[sys.executable,str(handoff),'--repo',d,'--goal-dir','.development/bioinformatics-studio/gate-test']
            self.assertNotEqual(subprocess.run(check,capture_output=True).returncode,0)

class UpgradeTests(unittest.TestCase):
    def test_backup_first_upgrade_and_no_downgrade(self):
        install=module('install_local_plugin')
        upgrade=module('upgrade_local_plugin')
        with tempfile.TemporaryDirectory() as d:
            h=Path(d);repo=h/'repo';repo.mkdir()
            install.run(ROOT,'repo',repo,h,True)
            dest=repo/'plugins/bioinformatics-software-studio'
            old=json.loads((dest/'plugin.json').read_text())
            old['version']='0.0.9'
            (dest/'plugin.json').write_text(json.dumps(old))
            dry=upgrade.run(ROOT,'repo',repo,h,False,'test')
            self.assertEqual(dry['old'],'0.0.9')
            self.assertFalse(Path(dry['backup']).exists())
            result=upgrade.run(ROOT,'repo',repo,h,True,'test')
            self.assertTrue(Path(result['backup']).is_dir())
            expected_version = json.loads((ROOT/'plugin.json').read_text())['version']
            self.assertEqual(json.loads((dest/'plugin.json').read_text())['version'], expected_version)
            self.assertEqual(len(json.loads((repo/'.agents/plugins/marketplace.json').read_text())['plugins']),1)
            with self.assertRaises(ValueError):upgrade.run(ROOT,'repo',repo,h,False,'again')

class ArchiveLifecycleTests(unittest.TestCase):
    def archive_case(self, base: Path, kind='example'):
        import hashlib
        guard_path=ROOT/'skills/scientific-data-lifecycle/scripts/validate_archive.py'
        spec=importlib.util.spec_from_file_location('validate_archive',guard_path)
        guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard)
        base = base.resolve(strict=True)
        archive=base/'archive';scratch=base/'scratch'
        (archive/'results').mkdir(parents=True);(scratch/'temp').mkdir(parents=True)
        records=[('meta.json','metadata',b'{}'),('results/summary.tsv','result',b'gene\tvalue\nA\t1\n'),('prov.json','provenance',b'{}')]
        retained=[]
        for rel,role,data in records:
            (archive/rel).write_bytes(data)
            retained.append({'path':rel,'role':role,'sha256':hashlib.sha256(data).hexdigest()})
        (scratch/'temp/work.dat').write_bytes(b'large scratch')
        manifest={
            'schema_version':1,'study_id':'s1','run_id':'r1','study_class':kind,'state':'COMPLETED',
            'archive_root':str(archive),'scratch_root':str(scratch),
            'gates':{k:True for k in guard.GATES},
            'inputs':[{'accession':'REF:0001','sha256':'0'*64}],
            'retained':retained,'viewer_dependencies':['results/summary.tsv'],
            'deletion_candidates':[{'path':'temp/work.dat','classification':'DISPOSABLE','owner':'app_managed','reference_count':0}],
            'user_archive_authorized':False,
        }
        path=base/'manifest.json';path.write_text(json.dumps(manifest))
        return guard,path,manifest

    def test_valid_example_produces_plan_but_never_deletes(self):
        with tempfile.TemporaryDirectory() as d:
            guard,path,m=self.archive_case(Path(d))
            errs,report=guard.validate(path)
            self.assertEqual(errs,[])
            self.assertEqual(report['status'],'SAFE_TO_PLAN')
            self.assertTrue((Path(d)/'scratch/temp/work.dat').exists())
            self.assertGreater(report['total_logical_bytes'],0)

    def test_archive_checksum_and_viewer_dependency_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            guard,path,m=self.archive_case(Path(d))
            (Path(d)/'archive/results/summary.tsv').write_text('altered')
            self.assertTrue(guard.validate(path)[0])
            m['viewer_dependencies']=['raw.fastq'];path.write_text(json.dumps(m))
            self.assertTrue(guard.validate(path)[0])

    def test_external_paths_shared_files_and_user_consent_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            guard,path,m=self.archive_case(Path(d),kind='user')
            self.assertTrue(guard.validate(path)[0])
            m['user_archive_authorized']=True
            m['deletion_candidates'][0]['path']='../archive/results/summary.tsv'
            path.write_text(json.dumps(m));self.assertTrue(guard.validate(path)[0])
            m['deletion_candidates'][0]['path']='temp/work.dat'
            m['deletion_candidates'][0]['reference_count']=1
            path.write_text(json.dumps(m));self.assertTrue(guard.validate(path)[0])
            m['deletion_candidates'][0]['reference_count']=0
            path.write_text(json.dumps(m));self.assertEqual(guard.validate(path)[0],[])
            self.assertTrue((Path(d)/'scratch/temp/work.dat').exists())

    def test_failed_gate_or_symlink_candidate_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            guard,path,m=self.archive_case(Path(d))
            m['gates']['viewer']=False;path.write_text(json.dumps(m));self.assertTrue(guard.validate(path)[0])
            m['gates']['viewer']=True
            p=Path(d)/'scratch/temp/work.dat';p.unlink();p.symlink_to(Path(d)/'archive/results/summary.tsv')
            path.write_text(json.dumps(m));self.assertTrue(guard.validate(path)[0])


class PipelineResearchTests(unittest.TestCase):
    def dossier(self):
        from datetime import date
        today=date.today().isoformat()
        return {
            'schema_version':1,
            'goal':{'id':'research-demo','domain':'plant expression profiling','audience':'non-coding biologist',
                    'mode':'DISCOVER_AND_BUILD','as_of':today,'max_candidates':3,'max_builds':1,
                    'selected_for_build':['sample-pipeline']},
            'registry':{'inspected':True,'snapshot':'docs/tool-registry.json'},
            'sources':[
                {'id':'M1','kind':'METHOD','title':'Illustrative method reference',
                 'url':'https://example.org/method','accessed_on':today,'verification':'DIRECT','evidence_note':'Fixture only'},
                {'id':'B1','kind':'BENCHMARK','title':'Illustrative independent comparison',
                 'url':'https://example.org/benchmark','accessed_on':today,'verification':'DIRECT','evidence_note':'Fixture only'},
                {'id':'D1','kind':'DATASET','title':'Illustrative dataset repository',
                 'url':'https://example.org/dataset','accessed_on':today,'verification':'DIRECT','evidence_note':'Fixture only'},
            ],
            'candidates':[
                {'id':'sample-pipeline','title':'Research candidate','question':'Which samples differ?',
                 'modality':'sequencing','status':'BUILD_READY','method_maturity':'ESTABLISHED',
                 'method_source_ids':['M1'],'independent_evidence_ids':['B1'],
                 'alternatives':[{'name':'Published alternative','source_ids':['M1']}],
                 'reuse_capabilities':['adapter-a'],'missing_capabilities':['adapter-b'],
                 'dataset':{'accession':'DEMO:001','landing_url':'https://example.org/dataset',
                            'rights':'Verified public license in real work','source_ids':['D1'],
                            'sample_design':'Two biological conditions with replicates',
                            'independent_checks':'Externally published expectations'},
                 'science':{'assumptions':['Independent biological replicates'],
                            'limitations':['Fixture is not scientific validation'],
                            'acceptance':['Results consistent with independent known expectations']},
                 'resources':{'estimated_peak_scratch_gb':10,'scratch_budget_gb':20,'estimated_runtime_hours':1},
                 'lifecycle':{'archive_policy':'RESULTS_ONLY','retained_artifacts':['summary table','methods'],
                              'disposable_candidates':['app-managed scratch']},
                 'scores':{'user_value':4,'registry_reuse':4,'evidence':5,
                           'validation_readiness':5,'delivery_feasibility':3,'storage_efficiency':4},
                 'score_rationale':'Only a structural test fixture; no source verified on the Internet.'},
            ]
        }

    def guard(self):
        path=ROOT/'skills/bioinformatics-pipeline-research/scripts/validate_research.py'
        spec=importlib.util.spec_from_file_location('validate_research',path)
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        return mod

    def run_dossier(self,manifest):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'research_manifest.json'
            p.write_text(json.dumps(manifest),encoding='utf-8')
            return self.guard().validate(p)

    def test_research_dossier_selection_with_evidence(self):
        errors,report=self.run_dossier(self.dossier())
        self.assertEqual(errors,[])
        self.assertEqual(report['status'],'BUILD_SELECTION_READY')
        self.assertEqual(report['selected_for_build'],['sample-pipeline'])
        self.assertEqual(report['build_ready_ids'],['sample-pipeline'])
        self.assertGreater(report['ranked'][0]['score'],50)

    def test_unverified_sources_do_not_authorize_ready(self):
        m=self.dossier()
        m['sources'][0]['verification']='ABSTRACT_ONLY'
        errs,_=self.run_dossier(m)
        self.assertTrue(any('method source' in x for x in errs))
        m=self.dossier();m['sources'][1]['verification']='UNVERIFIED'
        errs,_=self.run_dossier(m)
        self.assertTrue(any('independent evidence' in x for x in errs))
        m=self.dossier();m['sources'][2]['verification']='UNVERIFIED'
        errs,_=self.run_dossier(m)
        self.assertTrue(any('dataset source' in x for x in errs))

    def test_scope_selection_guards(self):
        m=self.dossier();m['goal']['max_builds']=0
        self.assertTrue(self.run_dossier(m)[0])
        m=self.dossier();m['goal']['mode']='DISCOVERY_ONLY'
        self.assertTrue(any('DISCOVERY_ONLY forbids' in x for x in self.run_dossier(m)[0]))
        m=self.dossier();m['candidates'][0]['status']='RESEARCH_GAP'
        self.assertTrue(any('not BUILD_READY' in x for x in self.run_dossier(m)[0]))
        m=self.dossier();m['goal']['selected_for_build']=['unknown-pipeline']
        self.assertTrue(any('missing from dossier' in x for x in self.run_dossier(m)[0]))

    def test_over_quota_and_unacceptable_maturity(self):
        m=self.dossier();m['candidates'][0]['resources']['scratch_budget_gb']=1
        errs,_=self.run_dossier(m)
        self.assertTrue(any('exceeds budget' in x for x in errs))
        m=self.dossier();m['candidates'][0]['method_maturity']='EXPERIMENTAL'
        self.assertTrue(any('without established' in x for x in self.run_dossier(m)[0]))
        m=self.dossier();m['candidates'][0]['dataset']['landing_url']='file:///etc/passwd'
        self.assertTrue(any('landing_url invalid' in x for x in self.run_dossier(m)[0]))

    def test_discovery_only_research_gap_is_legal_no_build(self):
        m=self.dossier()
        m['goal']['mode']='DISCOVERY_ONLY';m['goal']['max_builds']=0;m['goal']['selected_for_build']=[]
        m['registry']['inspected']=False
        m['sources'][0]['verification']='ABSTRACT_ONLY'
        m['candidates'][0]['status']='RESEARCH_GAP'
        errs,report=self.run_dossier(m)
        self.assertEqual(errs,[])
        self.assertEqual(report['status'],'RESEARCH_DOSSIER_RECORDED')
        self.assertEqual(report['build_ready_ids'],[])

    def test_no_candidate_or_bad_research_dates_fails(self):
        m=self.dossier();m['candidates']=[]
        self.assertTrue(any('No researched candidates' in x for x in self.run_dossier(m)[0]))
        m=self.dossier();from datetime import date, timedelta; m['sources'][0]['accessed_on']=(date.today()+timedelta(days=1)).isoformat()
        self.assertTrue(any('accessed_on after' in x for x in self.run_dossier(m)[0]))
