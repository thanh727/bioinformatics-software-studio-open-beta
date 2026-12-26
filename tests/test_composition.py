"""Contract-level tests: declarations only, never real tool or scientific validation."""
from __future__ import annotations
import copy
import importlib.util
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
EXAMPLE=ROOT/'skills/scientific-workflow-composition/assets/composition_plan.example.json'
SPEC=importlib.util.spec_from_file_location('validate_composition',ROOT/'skills/scientific-workflow-composition/scripts/validate_composition.py')
GUARD=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GUARD)

def case():
    return json.loads(EXAMPLE.read_text(encoding='utf-8'))

def compose():
    m=case()
    m['registry_snapshot']['reference_pipelines']=[]
    m['decision']={'route':'COMPOSE_EXISTING','rationale':'No existing template covers this scientific question','selected_pipeline_id':None,'considered_pipelines':[]}
    m['execution']['proposed_validation_status']='UNVALIDATED_COMPOSITION'
    m['graph']={
        'nodes':[{'id':'n1','capability_id':'qc'},{'id':'n2','capability_id':'align'},{'id':'n3','capability_id':'call'}],
        'edges':[{'from_node':'n1','from_port':'clean','to_node':'n2','to_port':'reads'},
                 {'from_node':'n2','from_port':'mapped','to_node':'n3','to_port':'bam'}],
        'external_inputs':[{'node':'n1','port':'reads','type':'paired-reads'}]}
    return m

class CompositionContractTests(unittest.TestCase):
    def test_reuse_matching_validated_reference(self):
        errors, report=GUARD.validate(case())
        self.assertEqual(errors,[])
        self.assertEqual(report['status'],'STRUCTURALLY_ACCEPTABLE')
        self.assertEqual(report['scientific_validation'],'NOT_PERFORMED')
        self.assertEqual(report['zero_new_code_proof'],'NOT_PERFORMED')

    def test_reuse_requires_matching_assay_replicates_and_bounds(self):
        m=case();m['request']['organism']='human'
        self.assertTrue(any('not applicable' in e or 'outside declared' in e for e in GUARD.validate(m)[0]))
        m=case();m['request']['biological_replicates']=0
        self.assertTrue(GUARD.validate(m)[0])
        m=case();m['decision']['parameter_overrides']['min_depth']=120
        self.assertTrue(any('outside validated range' in e for e in GUARD.validate(m)[0]))

    def test_reference_missing_evidence_cannot_be_reused(self):
        m=case();m['registry_snapshot']['reference_pipelines'][0]['validation_evidence_ids']=[]
        self.assertTrue(any('no evidence' in e for e in GUARD.validate(m)[0]))
        m=case();m['registry_snapshot']['reference_pipelines'][0]['status']='NOT_READY'
        self.assertTrue(any('not validated' in e for e in GUARD.validate(m)[0]))

    def test_zero_new_code_composition_plan_and_no_inherited_validation(self):
        m=compose();errors,report=GUARD.validate(m)
        self.assertEqual(errors,[])
        self.assertEqual(report['status'],'STRUCTURALLY_ACCEPTABLE')
        m['execution']['proposed_validation_status']='INHERITED_SCOPE'
        self.assertTrue(any('reset validation' in e for e in GUARD.validate(m)[0]))
        m=compose();m['execution']['new_adapter_written']=True
        self.assertTrue(any('new_adapter_written' in e for e in GUARD.validate(m)[0]))

    def test_type_mismatch_unknown_capability_and_required_port(self):
        m=compose();m['graph']['edges'][0]['to_port']='bam'
        self.assertTrue(any('missing input port' in e for e in GUARD.validate(m)[0]))
        m=compose();m['registry_snapshot']['capabilities'][1]['inputs'][0]['type']='variants'
        self.assertTrue(any('incompatible input type' in e for e in GUARD.validate(m)[0]))
        m=compose();m['graph']['nodes'][1]['capability_id']='not-registered'
        self.assertTrue(any('unknown capability' in e for e in GUARD.validate(m)[0]))
        m=compose();m['graph']['external_inputs']=[]
        self.assertTrue(any('unbound required input' in e for e in GUARD.validate(m)[0]))

    def test_cycle_and_duplicate_incoming_source_blocked(self):
        m=compose()
        m['registry_snapshot']['capabilities'][0]['inputs'].append({'port':'again','type':'variants'})
        m['graph']['edges'].append({'from_node':'n3','from_port':'vcf','to_node':'n1','to_port':'again'})
        self.assertTrue(any('cycle' in e for e in GUARD.validate(m)[0]))
        m=compose();m['graph']['edges'].append(copy.deepcopy(m['graph']['edges'][0]))
        self.assertTrue(any('multiple providers' in e for e in GUARD.validate(m)[0]))

    def test_existing_validated_match_requires_reuse_justification(self):
        m=compose();m['registry_snapshot']['reference_pipelines']=case()['registry_snapshot']['reference_pipelines']
        self.assertTrue(any('justification' in e or 'not considered' in e for e in GUARD.validate(m)[0]))
        m['decision']['considered_pipelines']=[{'id':'example-variants','assessment':'MATCH','reason':'Research needs a different controlled normalization not supported by this recipe'}]
        m['decision']['why_not_reuse']='A specified scientific limitation prevents reuse'
        m['decision']['deviation_evidence_ids']=['METHOD-COMPARISON-01']
        self.assertEqual(GUARD.validate(m)[0],[])

    def test_missing_capability_handoff_is_not_executable(self):
        m=compose();m['decision']={'route':'RESEARCH_MISSING','rationale':'Required method not installed','selected_pipeline_id':None,'considered_pipelines':[], 'missing_capabilities':['new-method']}
        m.pop('graph')
        m['execution']['proposed_validation_status']='NOT_EXECUTABLE'
        errors,report=GUARD.validate(m)
        self.assertEqual(errors,[])
        self.assertEqual(report['status'],'RESEARCH_HANDOFF')
        m['graph']={'nodes':[{'id':'x','capability_id':'qc'}], 'edges':[],'external_inputs':[]}
        self.assertTrue(any('must not include executable' in e for e in GUARD.validate(m)[0]))

    def test_no_canonical_shared_engine_and_overbudget_fail_closed(self):
        m=case();m['execution']['engine']='private_engine'
        self.assertTrue(any('shared_harness' in e for e in GUARD.validate(m)[0]))
        m=case();m['resources']['estimated_peak_scratch_gb']=50
        self.assertTrue(any('exceeds budget' in e for e in GUARD.validate(m)[0]))

    def test_typed_output_and_unsupported_assay_blocked(self):
        m=compose();m['registry_snapshot']['capabilities'][2]['outputs'][0]['type']='unrelated'
        self.assertTrue(any('required outputs' in e for e in GUARD.validate(m)[0]))
        m=compose();m['registry_snapshot']['capabilities'][0]['assays']=['proteomics']
        self.assertTrue(any('assay mismatch' in e for e in GUARD.validate(m)[0]))

class DualTrackResearchCompatibilityTests(unittest.TestCase):
    def research_guard(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('validate_research_v4', ROOT/'skills/bioinformatics-pipeline-research/scripts/validate_research.py')
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        return mod

    def dossier(self):
        from datetime import date
        # Construct a synthetic research contract: external method claims are never validated here.
        t=date.today().isoformat()
        candidate={
            'id':'demo-workflow','title':'Synthetic candidate','question':'Example research question?',
            'modality':'reads','status':'BUILD_READY','method_maturity':'ESTABLISHED',
            'method_source_ids':['M1'],'independent_evidence_ids':['B1'],
            'alternatives':[{'name':'Another method','source_ids':['M1']}],
            'reuse_capabilities':['qc'],'missing_capabilities':['new-annotator'],
            'dataset':{'accession':'DEMO:001','landing_url':'https://example.org/dataset','rights':'Example rights',
                       'source_ids':['D1'],'sample_design':'Replicates','independent_checks':'Known truth'},
            'science':{'assumptions':['Reps independent'],'limitations':['Synthetic fake dossier'],
                       'acceptance':['Check independent outcomes']},
            'resources':{'estimated_peak_scratch_gb':2,'scratch_budget_gb':4,'estimated_runtime_hours':1},
            'lifecycle':{'archive_policy':'RESULTS_ONLY','retained_artifacts':['report'], 'disposable_candidates':[]},
            'scores':{'user_value':5,'registry_reuse':3,'evidence':4,'validation_readiness':4,'delivery_feasibility':4,'storage_efficiency':4},
            'score_rationale':'Fixture only',
            'expansion':{'pipeline':{'coverage_status':'MISSING','priority':5,'rationale':'Manual coverage gap'},
                         'capability':{'coverage_status':'PARTIAL','priority':3,'rationale':'Tool gaps',
                                       'missing_capability_ids':['new-annotator']},
                         'delivery_route':'INTEGRATE_CAPABILITIES'} }
        return {'schema_version':1,
                'goal':{'id':'synthetic','domain':'test','audience':'biologists','mode':'DISCOVER_AND_BUILD',
                        'as_of':t,'max_candidates':1,'max_builds':1,'selected_for_build':['demo-workflow'],
                        'strategy_version':'DUAL_TRACK_V1'},
                'registry':{'inspected':True,'snapshot':'test-snapshot'},
                'sources':[{'id':k,'kind':kind,'title':'Synthetic reference','url':'https://example.org/'+k,
                            'verification':'DIRECT','accessed_on':t,'evidence_note':'Test fixture'}
                           for k,kind in [('M1','METHOD'),('B1','BENCHMARK'),('D1','DATASET')]],
                'candidates':[candidate]}

    def test_dual_track_keeps_both_axes_distinct(self):
        import tempfile
        m=self.dossier()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'dossier.json';p.write_text(json.dumps(m))
            errors,report=self.research_guard().validate(p)
            self.assertEqual(errors,[])
            self.assertEqual(report['ranked_pipeline_coverage'][0]['pipeline_priority'],5)
            self.assertEqual(report['ranked_capability_coverage'][0]['capability_priority'],3)
            m['candidates'][0]['expansion']['capability']['priority']=7
            p.write_text(json.dumps(m))
            self.assertTrue(any('must be 0..5' in e for e in self.research_guard().validate(p)[0]))

    def test_legacy_v03_research_dossier_is_still_accepted(self):
        import tempfile
        m=self.dossier();m['goal'].pop('strategy_version');m['candidates'][0].pop('expansion')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'legacy.json';p.write_text(json.dumps(m))
            errors,report=self.research_guard().validate(p)
            self.assertEqual(errors,[])
            self.assertNotIn('dual_axes',report)

class CoverageLedgerTests(unittest.TestCase):
    def guard(self):
        spec=importlib.util.spec_from_file_location('validate_coverage',ROOT/'skills/scientific-workflow-composition/scripts/validate_coverage.py')
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        return mod

    def ledger(self):
        return {
            'schema_version':1,'scope':{'domain':'synthetic-test','selection_criteria':'Example taxonomy only','inventory_snapshot':'synthetic-commit'},
            'reference_pipelines':[{'id':'p1','status':'SUPPORTED','applicability_profile':'profiles/p1.json',
                                    'manual_execution_receipts':['gui-1'],'science_review_receipts':['qa-1']},
                                   {'id':'p2','status':'MISSING'}],
            'capabilities':[{'id':'c1','status':'VALIDATED_REUSABLE','independent_invocation_receipts':['tool-1'],
                             'cross_pipeline_reuse_receipts':['reuse-1']},
                            {'id':'c2','status':'VALIDATED_REUSABLE','independent_invocation_receipts':['tool-2'],
                             'cross_pipeline_reuse_receipts':['reuse-2']}],
            'compositions':[{'id':'custom-1','status':'REAL_DATA_VALIDATED','capability_ids':['c1','c2'],
                             'manual_execution_receipts':['gui-2'],'science_review_receipts':['qa-2'],
                             'source_diff_receipts':['git-diff-2']}]
        }

    def test_three_coverage_axes_remain_distinct(self):
        errors,report=self.guard().validate(self.ledger())
        self.assertEqual(errors,[])
        self.assertEqual(report['coverage']['reference_pipelines']['fraction'],0.5)
        self.assertEqual(report['coverage']['capabilities']['fraction'],1.0)
        self.assertEqual(report['coverage']['compositions']['fraction'],1.0)

    def test_no_evidence_cannot_claim_supported_coverage(self):
        m=self.ledger();m['reference_pipelines'][0]['manual_execution_receipts']=[]
        self.assertTrue(any('manual execution' in x for x in self.guard().validate(m)[0]))
        m=self.ledger();m['capabilities'][1]['cross_pipeline_reuse_receipts']=[]
        self.assertTrue(any('cross-pipeline' in x for x in self.guard().validate(m)[0]))
        m=self.ledger();m['compositions'][0]['source_diff_receipts']=[]
        self.assertTrue(any('source_diff' in x for x in self.guard().validate(m)[0]))

    def test_zero_denominator_and_unknown_capability(self):
        m=self.ledger();m['reference_pipelines']=[];m['capabilities']=[];m['compositions']=[]
        errors,report=self.guard().validate(m)
        self.assertEqual(errors,[])
        self.assertIsNone(report['coverage']['capabilities']['fraction'])
        m=self.ledger();m['compositions'][0]['capability_ids']=['c1','unknown']
        self.assertTrue(any('unknown capability' in x for x in self.guard().validate(m)[0]))
