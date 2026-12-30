"""Generate and verify public mirror parts alongside the catalog on main."""
import hashlib
import json
from pathlib import Path
import re
import tempfile

PART_BYTES = 4 << 20


def large_artifacts(catalog):
    seen = set()
    for plugin in catalog['plugins']:
        if plugin.get('distribution', 'public') != 'public':
            raise ValueError('non-public plugin in public catalog')
        for item in (plugin, plugin.get('bundledPackage')):
            if not item or item['bytes'] <= PART_BYTES:
                continue
            digest = item['sha256']
            if (not re.fullmatch('[0-9a-f]{64}', digest) or item['bytes'] > 96 << 20 or
                    not re.fullmatch(r'packages/[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+\.zip', item['package']) or
                    not item['package'].startswith('packages/' + plugin['id'] + '/')):
                raise ValueError('invalid public artifact')
            if digest not in seen:
                yield item
                seen.add(digest)


def package_files(root, item):
    """The selected public ZIP is the only source of chunk bytes and paths."""
    path = root / item['package']
    if path.is_symlink() or path.stat().st_size != item['bytes']:
        raise ValueError('invalid public ZIP: ' + item['package'])
    base = 'parts/' + item['sha256'] + '/'
    hashes = []
    whole = hashlib.sha256()
    with path.open('rb') as package:
        for offset in range(0, item['bytes'], PART_BYTES):
            size = min(PART_BYTES, item['bytes'] - offset)
            data = package.read(size)
            if len(data) != size:
                raise ValueError('incomplete public ZIP: ' + item['package'])
            whole.update(data)
            yield base + f'{len(hashes):04d}.part', data
            hashes.append(hashlib.sha256(data).hexdigest())
    if whole.hexdigest() != item['sha256']:
        raise ValueError('SHA-256 does not match catalog: ' + item['package'])
    manifest = dict(schemaVersion=1, bytes=item['bytes'], sha256=item['sha256'],
                    partBytes=PART_BYTES, parts=hashes)
    yield base + 'manifest.json', (json.dumps(manifest, separators=(',', ':')) + '\n').encode()


def verify_parts(root, catalog):
    """A clean checkout must already contain all parts; CI must not repair it."""
    folder = root / 'parts'
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError('invalid parts root')
    actual = set()
    for path in folder.rglob('*'):
        if path.is_symlink():
            raise ValueError('unexpected link in parts')
        if not path.is_dir():
            actual.add(path.relative_to(root).as_posix())
    count = 0
    for item in large_artifacts(catalog):
        for name, data in package_files(root, item):
            if name not in actual or (root / name).stat().st_size != len(data) or (root / name).read_bytes() != data:
                raise ValueError('missing or invalid plugin part: ' + name)
            actual.remove(name)
            count += name.endswith('.part')
    if actual:
        raise ValueError('unexpected files in parts: ' + min(actual))
    return count


def build_parts(root, catalog):
    """Prepare a complete snapshot before switching, without deleting local work."""
    state = root / '.agent-state'
    state.mkdir(exist_ok=True)
    parts = root / 'parts'
    if parts.is_symlink() or (parts.exists() and not parts.is_dir()):
        raise ValueError('invalid parts root')
    if parts.exists():
        try:
            verify_parts(root, catalog)
            return
        except ValueError:
            pass  # An updated catalog or incomplete set needs regeneration.
    with tempfile.TemporaryDirectory(dir=state) as temp:
        staged = Path(temp) / 'parts'
        staged.mkdir()
        for item in large_artifacts(catalog):
            for name, data in package_files(root, item):
                target = Path(temp) / name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(data)
        backup = None
        if parts.exists():
            backup = Path(tempfile.mkdtemp(prefix='previous-parts-', dir=state)) / 'parts'
            parts.rename(backup)
            print('Previous parts retained at', backup)
        try:
            staged.rename(parts)
        except OSError:
            if not parts.exists() and backup is not None:
                backup.rename(parts)
            raise
