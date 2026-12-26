"""Public packaging checks. The native license service verifies the signature and entitlement."""
import base64
import hashlib
import io
import json
import re
import stat
import zipfile


COMMERCIAL_CLIENT_IDS = {'professional-project', 'pp-customer', 'pp-leadership'}
BUNDLE_FEATURE = 'bundled-license-core-v1'
CLIENT_LIMIT = 24 << 20
BUNDLE_LIMIT = 96 << 20


def validate_bundle_metadata(item):
    bundled = 'bundledPackage' in item
    assert (BUNDLE_FEATURE in item.get('features', [])) == bundled, 'bundle feature mismatch'
    if not bundled:
        return
    assert item['id'] in COMMERCIAL_CLIENT_IDS and item.get('distribution') == 'public'
    assert item.get('activationRequired') is True and not item.get('resources')
    assert re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', item['version'])
    assert '..' not in item['version']
    bundle = item['bundledPackage']
    assert isinstance(bundle, dict) and set(bundle) == {'package', 'sha256', 'bytes'}
    assert type(bundle['bytes']) is int and item['bytes'] < bundle['bytes'] <= BUNDLE_LIMIT
    assert re.fullmatch('[a-f0-9]{64}', bundle['sha256'])
    assert bundle['package'] != item['package'] and bundle['sha256'] != item['sha256']
    for artifact in (item, bundle):
        assert artifact['package'] == f"packages/{item['id']}/{item['version']}-{artifact['sha256'][:12]}.zip"


def _encoded(value, size):
    assert isinstance(value, str) and len(value) == (size * 8 + 5) // 6
    assert re.fullmatch('[A-Za-z0-9_-]+', value)
    data = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
    assert len(data) == size and base64.urlsafe_b64encode(data).rstrip(b'=') == value.encode()


def _canonical(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode()


def verify_delivery(raw, item):
    # Only the signed public envelope belongs here. Reject additional fields,
    # duplicate keys, plain permits and any device-identifying recipient labels.
    delivery = json.loads(raw)
    assert set(delivery) == {'update', 'signature', 'bundle'} and _canonical(delivery) == raw
    _encoded(delivery['signature'], 64)
    u, b = delivery['update'], delivery['bundle']
    assert set(u) == {'keyId', 'clientVersion', 'clientSHA256', 'product', 'version', 'bundleDigest', 'recipients'}
    assert set(b) == {'schema', 'product', 'version', 'nonce', 'ciphertext'} and type(b['schema']) is int and b['schema'] == 1
    assert re.fullmatch('[A-Za-z0-9_-]{1,64}', u['keyId'])
    assert u['clientVersion'] == item['version'] and u['clientSHA256'] == item['sha256']
    assert u['product'] == b['product'] == item['id']
    # A client-only upgrade may keep a previously signed core version.
    assert u['version'] == b['version'] and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', b['version'])
    assert u['bundleDigest'] == hashlib.sha256(_canonical(b)).hexdigest()
    _encoded(b['nonce'], 12)
    assert isinstance(b['ciphertext'], str) and len(b['ciphertext']) >= 24
    assert re.fullmatch('[A-Za-z0-9_-]+', b['ciphertext']) and len(b['ciphertext']) % 4 != 1
    assert isinstance(u['recipients'], dict)
    for recipient, sealed in u['recipients'].items():
        assert re.fullmatch('[a-f0-9]{64}', recipient)
        assert set(sealed) == {'product', 'version', 'bundleDigest', 'ephemeral', 'salt', 'nonce', 'ciphertext'}
        assert all(sealed[k] == u[k] for k in ('product', 'version', 'bundleDigest'))
        for field, size in [('ephemeral', 65), ('salt', 32), ('nonce', 12), ('ciphertext', 48)]:
            _encoded(sealed[field], size)


def verify_bundled_package(raw, item, verified_client):
    validate_bundle_metadata(item)
    artifact = item['bundledPackage']
    assert len(raw) == artifact['bytes'] and hashlib.sha256(raw).hexdigest() == artifact['sha256']
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert sorted(z.namelist()) == ['client.zip', 'core.ppupdate'] and not z.comment
        # Only ordinary local/central headers and the end-of-directory record.
        # Do not allow unindexed data to hitch a ride inside a published file.
        assert len(raw) == 22 + sum(30 + 46 + 2 * len(x.filename) + x.file_size for x in z.infolist())
        for info in z.infolist():
            assert info.orig_filename == info.filename and not (info.extra or info.comment)
            assert stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
            assert info.compress_type == zipfile.ZIP_STORED and info.flag_bits in (0, 0x800)
            assert 0 < info.file_size == info.compress_size <= len(raw)
        # The standalone client has already passed the normal host and manifest
        # gates. Byte equality also prevents a second unreviewed client in Pages.
        assert z.read('client.zip') == verified_client, 'bundled client differs from standalone package'
        verify_delivery(z.read('core.ppupdate'), item)
