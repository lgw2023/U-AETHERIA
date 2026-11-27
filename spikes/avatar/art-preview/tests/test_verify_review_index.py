"""Identity and failure-mode checks; synthetic bytes are not art acceptance."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'verify-review-index.py'
spec = importlib.util.spec_from_file_location('review_index', SCRIPT)
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


def minimal_index():
    payload = b'synthetic image identity only'
    sha = hashlib.sha256(payload).hexdigest()
    assets = [{'id': 'fixture.A', 'filename': 'fixture.png', 'bytes': len(payload), 'sha256': sha,
               'aliases': [{'filename': 'alias.png', 'bytes': len(payload), 'sha256': sha}]},
              {'id': 'fixture.B', 'filename': 'optional.png', 'bytes': 4,
               'sha256': hashlib.sha256(b'also').hexdigest()}]
    return {'assets': assets, 'groups': [{'id': 'fixture', 'assets': ['fixture.A', 'fixture.B'],
                                        'optional_assets': ['fixture.B']}]}, payload


class ReviewIndexTests(unittest.TestCase):
    def test_repository_sources_and_namespaced_b02(self):
        index, report = review.load_index(review.DEFAULT_INDEX)
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['semantic_assets'], 51)
        self.assertEqual(report['unique_sha256'], 50)
        assets = {a['id']: a for a in index['assets']}
        self.assertNotEqual(assets['turnaround.B02']['sha256'], assets['book.B02']['sha256'])
        check = review.inspect_assets(index, [], ['cycle-r02'])
        self.assertEqual(check['status'], 'not_run')
        self.assertEqual((check['semantic_assets'], check['required_semantic_assets']), (28, 27))

    def test_source_field_drift_is_reported(self):
        data = json.loads(review.DEFAULT_INDEX.read_text())
        data['assets'][0]['sha256'] = '0' * 64
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'index.json'
            path.write_text(json.dumps(data))
            _, report = review.load_index(path)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['errors'][0]['field'], 'sha256')

    def test_alias_satisfies_identity_and_optional_missing_is_distinct(self):
        index, payload = minimal_index()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'alias.png').write_bytes(payload)
            report = review.inspect_assets(index, [root])
        self.assertEqual(report['counts'], {'verified': 1, 'missing': 1, 'mismatch': 0, 'conflict': 0})
        self.assertEqual(report['required_missing'], 0)
        self.assertEqual(report['results'][0]['matches'][0]['filename'], 'alias.png')
        self.assertNotIn(temp, json.dumps(report))

    def test_same_size_wrong_hash_and_wrong_size_both_fail(self):
        index, payload = minimal_index()
        for wrong in [b'X' * len(payload), b'wrong size']:
            with self.subTest(size=len(wrong)), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'fixture.png').write_bytes(wrong)
                before = (root / 'fixture.png').read_bytes()
                report = review.inspect_assets(index, [root])
                self.assertEqual(report['results'][0]['status'], 'mismatch')
                self.assertEqual((root / 'fixture.png').read_bytes(), before)

    def test_same_named_conflicting_sources_are_not_silently_selected(self):
        index, payload = minimal_index()
        with tempfile.TemporaryDirectory() as temp:
            roots = [Path(temp) / name for name in ['first', 'second']]
            for root in roots:
                root.mkdir()
            (roots[0] / 'fixture.png').write_bytes(payload)
            (roots[1] / 'fixture.png').write_bytes(b'conflict')
            report = review.inspect_assets(index, roots)
        self.assertEqual(report['results'][0]['status'], 'conflict')
        self.assertEqual(report['status'], 'failed')

    def test_no_recursive_search_or_symlink_following(self):
        index, payload = minimal_index()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'nested').mkdir()
            (root / 'nested/fixture.png').write_bytes(payload)
            report = review.inspect_assets(index, [root])
            self.assertEqual(report['results'][0]['status'], 'missing')
            self.assertEqual((report['files_checked'], report['files_read']), (0, 0))
            (root / 'fixture.png').symlink_to(root / 'nested/fixture.png')
            report = review.inspect_assets(index, [root])
            self.assertEqual(report['results'][0]['status'], 'mismatch')
            self.assertEqual(report['results'][0]['matches'][0]['status'], 'unread')
            self.assertEqual((report['files_checked'], report['files_read']), (1, 0))

    def test_cli_required_assets_and_receipt_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / 'receipt.json'
            args = [sys.executable, '-B', str(SCRIPT), '--asset-root', str(root),
                    '--group', 'cycle-r02', '--require-assets', '--output', str(output)]
            result = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            report = json.loads(output.read_text())
            self.assertEqual(report['asset_checks']['required_missing'], 27)
            self.assertNotIn(temp, output.read_text())
            original = output.read_bytes()
            again = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(again.returncode, 2)
            self.assertEqual(output.read_bytes(), original)

    def test_cli_invalid_json_shape_is_controlled(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'bad.json'
            path.write_text('[]')
            result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--index', str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)['error'], 'index must be a JSON object')


if __name__ == '__main__':
    unittest.main()
