import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from market_parts import PART_BYTES, build_parts, verify_parts, large_artifacts


class MarketPartsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'packages/demo').mkdir(parents=True)
        self.small = self.package('small', b'a' * PART_BYTES)
        self.bundle = self.package('bundle', b'b' * PART_BYTES + b'end')
        self.catalog = {'plugins': [dict(self.small, id='demo', bundledPackage=self.bundle)],
                        'privateListings': [{'id': 'private', 'distribution': 'private'}]}

    def package(self, name, data):
        path = f'packages/demo/{name}.zip'
        (self.root / path).write_bytes(data)
        return dict(package=path, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

    def test_split_verify_and_remove_stale(self):
        build_parts(self.root, self.catalog)
        out = self.root
        prefix = 'parts/' + self.bundle['sha256'] + '/'
        self.assertEqual(verify_parts(out, self.catalog), 2)
        files = {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted((out / prefix).iterdir())}
        self.assertEqual(list(files), [prefix + f for f in ('0000.part', '0001.part', 'manifest.json')])
        self.assertEqual(files[prefix + '0001.part'], b'end')
        meta = json.loads(files[prefix + 'manifest.json'])
        self.assertEqual(meta['sha256'], self.bundle['sha256'])
        self.assertEqual(meta['parts'], [hashlib.sha256(b'b' * PART_BYTES).hexdigest(),
                                        hashlib.sha256(b'end').hexdigest()])
        client = self.package('client', b'c' * (PART_BYTES * 2))
        self.catalog['plugins'] = [dict(client, id='demo')]
        build_parts(self.root, self.catalog)
        self.assertFalse((out / prefix).exists())
        self.assertEqual(verify_parts(out, self.catalog), 2)
        rebuilt = {p.name:p.read_bytes() for p in (out / "parts" / client["sha256"]).iterdir()}
        self.assertEqual(len(rebuilt), 3)
        self.assertEqual(sum(len(b) for k,b in rebuilt.items() if k.endswith('.part')), PART_BYTES * 2)

    def test_tampering_rejected_before_publication(self):
        build_parts(self.root, self.catalog)
        out = self.root
        folder = out / 'parts' / self.bundle['sha256']
        (folder / 'manifest.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'manifest'):
            verify_parts(out, self.catalog)
        (folder / '0001.part').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError, '0001.part'):
            verify_parts(out, self.catalog)
        (self.root / self.bundle['package']).write_bytes(b'x' * self.bundle['bytes'])
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            build_parts(self.root, self.catalog)

    def test_private_unsafe_untrusted(self):
        for entry in (dict(self.bundle, distribution='private'), dict(self.bundle, package='../x.zip'),
                      dict(self.bundle, sha256='../x'), dict(self.bundle, package='packages/other/a.zip')):
            with self.assertRaises(ValueError):
                list(large_artifacts({'plugins': [dict(entry, id='demo')]}))

    def test_missing_extra_and_idempotent_generation(self):
        with self.assertRaisesRegex(ValueError, 'missing'):
            verify_parts(self.root, self.catalog)
        build_parts(self.root, self.catalog)
        first = self.root / 'parts' / self.bundle['sha256'] / '0000.part'
        original = first.stat().st_mtime_ns
        build_parts(self.root, self.catalog)
        self.assertEqual(first.stat().st_mtime_ns, original)
        extra = self.root / 'parts' / 'unlisted'
        extra.write_bytes(b'not public')
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            verify_parts(self.root, self.catalog)
        build_parts(self.root, self.catalog)
        self.assertFalse(extra.exists())
        self.assertEqual(next((self.root / '.agent-state').glob('previous-parts-*/parts/unlisted')).read_bytes(), b'not public')
        first.unlink()
        with self.assertRaisesRegex(ValueError, '0000.part'):
            verify_parts(self.root, self.catalog)
