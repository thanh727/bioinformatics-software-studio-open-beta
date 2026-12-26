"""Reference storage tests use only synthetic workspaces and explicitly owned files."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/scientific-data-lifecycle/scripts'))
import reference_storage as storage
import storage_inventory as inventory


class ReferenceStorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.campaign = self.root / 'campaign'
        self.campaign.mkdir()
        self.slot = storage.prepare(self.campaign, {'campaign_id': 'test-campaign'}, 'test-candidate')
        self.archive = self.root / 'saved'
        self.archive.mkdir()
        self.manifest = self.archive / 'manifest'
        ledger = storage.read(self.slot / 'ledger.json')
        retained = []
        for role in ('metadata','result','provenance','report','viewer','export'):
            path = self.archive / role
            path.write_text(f'fixture {role}')
            retained.append({'path': role, 'role': role, 'sha256': storage.digest(path)})
        self.document = {'schema_version': 2, 'state': 'RESULTS_ONLY', **storage.context(ledger),
                         'study_id': 'fixture-study', 'run_id': 'fixture-run', 'retained': retained,
                         'gates': dict.fromkeys(storage.GATES, True), 'viewer_dependencies': ['viewer'],
                         'inputs': [{'accession': 'fixture', 'source_url': 'https://example.invalid',
                                     'license': 'fixture', 'sha256': 'a'*64, 'bytes': 1}],
                         'provenance': {'workflow': 'fixture', 'tools': [{'name': 'fixture', 'version': '1'}],
                                        'parameters': {'x': 0}, 'reproduction': 'fixture'}}
        storage.save(self.manifest, self.document)

    def file(self, name='disposable'):
        file = storage.allocate(self.slot, name, 'generated_intermediate', 'test-fixture input')
        file.write_text('build ' + name)
        storage.seal(self.slot, name)
        return file

    def approve(self, plan, **overrides):
        review = {**plan, **dict.fromkeys(storage.REVIEW, True), **overrides}
        return storage.accept(self.root, self.slot, str(self.manifest), review, plan)

    def test_guarded_cleanup_and_idempotent_completion(self):
        file = self.file()
        keep = self.root / 'imported'
        keep.write_text('owner controlled data')
        manifest = storage.plan(self.root, self.slot, str(self.manifest))
        self.assertTrue(file.exists())
        self.assertEqual(manifest['status'], 'DRY_RUN')
        receipt = self.approve(manifest)
        self.assertEqual(receipt, self.approve(manifest))
        self.assertEqual(receipt['status'], 'ACCEPTED')
        self.assertFalse(file.exists())
        self.assertEqual(keep.read_text(), 'owner controlled data')
        self.assertTrue((self.archive/'viewer').exists())

    def test_ineligible_paths_and_identity(self):
        for name in ('../escape','/absolute','nested/here'):
            with self.assertRaises(storage.StoragePending):
                storage.allocate(self.slot,name,'generated_intermediate','fixture')
        file = self.file()
        linked = self.root / 'shared'
        os.link(file,linked)
        with self.assertRaisesRegex(storage.StoragePending,'Shared'):
            storage.plan(self.root,self.slot,str(self.manifest))
        linked.unlink()
        file.unlink()
        file.symlink_to(self.archive/'report')
        with self.assertRaises(OSError):
            storage.plan(self.root,self.slot,str(self.manifest))
        self.assertTrue((self.archive/'report').is_file())

    def test_reference_and_unregistered_files_protected(self):
        file = self.file()
        ledger_path = self.slot/'ledger.json'
        ledger=storage.read(ledger_path)
        ledger['artifacts'][file.name]['references']=['user-project-id']
        storage.save(ledger_path,ledger)
        with self.assertRaisesRegex(storage.StoragePending,'shared artifact'):
            storage.plan(self.root,self.slot,str(self.manifest))
        (file.parent/'unregistered').write_text('unknown')
        with self.assertRaisesRegex(storage.StoragePending,'Untracked'):
            storage.plan(self.root,self.slot,str(self.manifest))
        self.assertTrue(file.exists())

    def test_failed_or_stale_qa_preserves_files(self):
        file=self.file()
        plan=storage.plan(self.root,self.slot,str(self.manifest))
        with self.assertRaisesRegex(storage.StoragePending,'review failed'):
            self.approve(plan,report_reopened=False)
        self.assertTrue(file.exists())
        (self.archive/'report').write_text('changed')
        with self.assertRaises(storage.StoragePending):
            self.approve(plan)
        self.assertTrue(file.exists())

    def test_interrupted_unlink_keeps_active_receipt_pending_and_recovers(self):
        first=self.file('first')
        second=self.file('second')
        plan=storage.plan(self.root,self.slot,str(self.manifest))
        unlink=os.unlink
        def abort(name, *args, **kwargs):
            if name == 'second' and kwargs.get('dir_fd') is not None:
                raise OSError('injected interruption')
            return unlink(name,*args,**kwargs)
        with patch.object(storage.os,'unlink',side_effect=abort):
            with self.assertRaisesRegex(OSError,'injected'):
                self.approve(plan)
        self.assertFalse((self.slot/'storage-acceptance.json').exists())
        self.assertFalse(first.exists())
        self.assertTrue((self.slot/'quarantine'/second.name).exists())
        with self.assertRaises(storage.StoragePending):
            storage.plan(self.root,self.slot,str(self.manifest))
        receipt=self.approve(plan)
        self.assertEqual(set(receipt['deleted']),{'first','second'})
        self.assertFalse(any((self.slot/'quarantine').iterdir()))

    def test_inventory_uses_evidence_and_deduplicates_links(self):
        file = self.file()
        user = self.root/'runtime-like'
        user.mkdir()
        risky_name = user/'user.BAM'
        risky_name.write_text('original')
        unknown = user/'unknown.fastq.gz'
        unknown.write_text('unknown')
        shared = user/'shared'
        shared.write_text('database')
        os.link(shared,user/'another-link')
        evidence = self.root/'evidence.json'
        storage.save(evidence,{'artifacts':[{'path':str(risky_name),'classification':inventory.USER,'owner':'owner',
                                           'references':['dataset-id'],'evidence':'import receipt'}]})
        result=inventory.inventory([user,self.slot/'scratch'],[evidence],[self.slot/'ledger.json'])
        self.assertEqual(result['by_class'][inventory.DISPOSABLE]['paths'],1)
        self.assertEqual(result['by_class'][inventory.USER]['paths'],1)
        self.assertEqual(result['by_class'][inventory.UNKNOWN]['paths'],1)
        self.assertEqual(result['by_class'][inventory.SHARED]['unique_inodes'],1)
        self.assertFalse(result['eligible_deletions_authorized'])
        self.assertTrue(file.exists())
