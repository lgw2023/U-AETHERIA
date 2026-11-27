#!/usr/bin/env python3
"""Read-only review-input checks, separate from art or runtime acceptance.

By default only source JSON fields are checked. Explicit --asset-root directories
are searched by registered basename, without recursion. No original is changed.
Exit 0: requested checks pass (missing assets allowed without --require-assets).
Exit 1: source/file mismatch, conflict, or required missing asset. Exit 2: invalid
input/configuration. A JSON receipt has no absolute source or asset paths.
"""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys


REPO = Path(__file__).resolve().parents[3]
DEFAULT_INDEX = REPO / 'docs/art-direction/qiguang-c03-review-index.json'
SHA256 = re.compile(r'[0-9a-f]{64}\Z')


class InvalidIndex(ValueError):
    """A malformed or unsafe index; messages deliberately omit local paths."""


def require(condition, message):
    if not condition:
        raise InvalidIndex(message)


def pointer(document, path):
    require(isinstance(path, str) and path.startswith('/'), 'invalid JSON Pointer')
    value = document
    for token in path[1:].split('/'):
        token = token.replace('~1', '/').replace('~0', '~')
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def repo_file(repo, relative):
    require(isinstance(relative, str), 'source path must be a string')
    p = PurePosixPath(relative)
    require(not p.is_absolute() and '..' not in p.parts and '\\' not in relative,
            'source path must stay in the repository')
    path = repo / relative
    require(path.resolve().is_relative_to(repo.resolve()), 'source path escapes repository')
    return path


def filename(value):
    require(isinstance(value, str) and value and value not in ('.', '..')
            and '/' not in value and '\\' not in value, 'invalid asset filename')
    return value


def load_index(path, repo=REPO):
    """Validate structure and compare indexed values with their recorded sources."""
    data = json.loads(path.read_text(encoding='utf-8'))
    require(isinstance(data, dict), 'index must be a JSON object')
    require(data.get('schema_version') == 1 and data.get('runtime_manifest') is False,
            'expected review index version 1, runtime_manifest=false')
    require(isinstance(data.get('sources'), dict) and data['sources'], 'missing sources')
    require(isinstance(data.get('assets'), list) and data['assets'], 'missing assets')
    require(isinstance(data.get('groups'), list) and data['groups'], 'missing groups')
    documents, errors = {}, []
    for key, source in data['sources'].items():
        path = repo_file(repo, source['path'])
        require(path.is_file(), 'source record not found: ' + key)
        documents[key] = json.loads(path.read_text(encoding='utf-8'))
        report = repo_file(repo, source['acceptance_report'])
        require(report.is_file(), 'acceptance report not found: ' + key)

    by_id, claimed_names, bindings = {}, {}, 0

    def check_record(record, owner):
        nonlocal bindings
        name = filename(record['filename'])
        require(type(record['bytes']) is int and record['bytes'] > 0,
                'invalid byte count for ' + owner)
        require(isinstance(record['sha256'], str) and SHA256.fullmatch(record['sha256']),
                'invalid SHA-256 for ' + owner)
        expected = (record['bytes'], record['sha256'])
        require(name not in claimed_names or claimed_names[name] == expected,
                'one filename has conflicting indexed identities: ' + name)
        claimed_names[name] = expected
        provenance = record['provenance']
        source = provenance['source']
        require(source in documents, 'unknown source for ' + owner)
        require(set(provenance['fields']) == {'filename', 'bytes', 'sha256'},
                'source field mappings must include filename, bytes, sha256')
        for key, location in provenance['fields'].items():
            try:
                actual = pointer(documents[source], location)
                if key == 'filename':
                    actual = PurePosixPath(actual).name
                if actual != record[key]:
                    errors.append({'id': owner, 'source': source,
                                   'pointer': location, 'field': key,
                                   'reason': 'source_value_mismatch'})
            except (KeyError, IndexError, TypeError, ValueError):
                errors.append({'id': owner, 'source': source,
                               'pointer': location, 'field': key,
                               'reason': 'source_pointer_unresolved'})
            bindings += 1

    for asset in data['assets']:
        aid = asset['id']
        require(isinstance(aid, str) and re.fullmatch(r'[a-z0-9-]+\.[A-Z0-9-]+', aid),
                'invalid semantic asset ID')
        require(aid not in by_id, 'duplicate semantic asset ID: ' + aid)
        by_id[aid] = asset
        check_record(asset, aid)
        for alias in asset.get('aliases', []):
            require((alias['bytes'], alias['sha256']) == (asset['bytes'], asset['sha256']),
                    'alias is not byte-identical: ' + aid)
            check_record(alias, aid)
    for aid, asset in by_id.items():
        other = asset.get('equivalent_to')
        if other is not None:
            require(other in by_id and other != aid, 'invalid equivalent_to: ' + aid)
            require((asset['bytes'], asset['sha256']) ==
                    (by_id[other]['bytes'], by_id[other]['sha256']),
                    'equivalent assets differ: ' + aid)

    counts = {'semantic_assets': len(by_id),
              'unique_sha256': len({a['sha256'] for a in by_id.values()})}
    require(data.get('counts') == counts, 'declared object counts do not match assets')
    groups, covered = {}, set()
    for group in data['groups']:
        gid, members = group['id'], group['assets']
        require(isinstance(gid, str) and re.fullmatch(r'[a-z0-9-]+', gid)
                and gid not in groups, 'invalid or duplicate group ID')
        require(isinstance(members, list) and members and len(set(members)) == len(members)
                and all(a in by_id for a in members), 'invalid group members: ' + gid)
        optional = group.get('optional_assets', [])
        require(isinstance(optional, list) and len(optional) == len(set(optional))
                and set(optional) <= set(members), 'invalid optional assets: ' + gid)
        checks = {'membership_source': sorted(a.split('.')[1] for a in members),
                  'optional_source': [a.split('.')[1] for a in optional],
                  'required_count_source': len(members) - len(optional)}
        for field, expected in checks.items():
            if field not in group:
                continue
            reference = group[field]
            try:
                actual = pointer(documents[reference['source']], reference['pointer'])
                if field == 'membership_source':
                    actual = sorted(actual)
                if field == 'optional_source':
                    actual = [actual] if isinstance(actual, str) else actual
                if actual != expected:
                    errors.append({'group': gid, 'field': field, 'reason': 'source_value_mismatch'})
            except (KeyError, IndexError, TypeError, ValueError):
                errors.append({'group': gid, 'field': field, 'reason': 'source_pointer_unresolved'})
            bindings += 1
        groups[gid] = group
        covered.update(members)
    require(covered == set(by_id), 'assets missing from all review groups')
    return data, {'status': 'passed' if not errors else 'failed',
                  'source_records': len(documents), 'field_bindings': bindings,
                  **counts, 'errors': errors}


def inspect_assets(index, roots, group_ids=None):
    groups = {group['id']: group for group in index['groups']}
    selected = list(dict.fromkeys(group_ids or groups))
    require(all(g in groups for g in selected), 'unknown review group')
    ids = {aid for gid in selected for aid in groups[gid]['assets']}
    required = {aid for gid in selected for aid in groups[gid]['assets']
                if aid not in groups[gid].get('optional_assets', [])}
    by_id = {a['id']: a for a in index['assets']}
    names_by_identity = {}
    for asset in by_id.values():
        names_by_identity.setdefault((asset['bytes'], asset['sha256']), set()).update(
            [asset['filename']] + [a['filename'] for a in asset.get('aliases', [])])
    if not roots:
        return {'status': 'not_run', 'selected_groups': selected,
                'semantic_assets': len(ids), 'required_semantic_assets': len(required),
                'unique_sha256': len({by_id[i]['sha256'] for i in ids}),
                'roots_supplied': 0, 'results': []}
    roots = list(dict.fromkeys(root.resolve() for root in roots))
    require(all(root.is_dir() for root in roots), 'asset roots must be existing directories')
    cache, records = {}, []
    for aid in sorted(ids):
        asset = by_id[aid]
        expected = (asset['bytes'], asset['sha256'])
        matches = []
        for root_number, root in enumerate(roots, 1):
            for name in sorted(names_by_identity[expected]):
                candidate = root / name
                if not candidate.exists() and not candidate.is_symlink():
                    continue
                key = (root_number, name)
                if key not in cache:
                    item = {'root': root_number, 'filename': name}
                    if candidate.is_symlink() or not candidate.is_file():
                        item.update(status='unread', reason='not_a_regular_direct_file')
                    else:
                        try:
                            digest = hashlib.sha256()
                            size = 0
                            with candidate.open('rb') as stream:
                                for block in iter(lambda: stream.read(1024 * 1024), b''):
                                    size += len(block)
                                    digest.update(block)
                            item.update(status='read', bytes=size, sha256=digest.hexdigest())
                        except OSError:
                            item.update(status='unread', reason='read_failed')
                    cache[key] = item
                matches.append(cache[key])
        identities = {(m['bytes'], m['sha256']) for m in matches if m['status'] == 'read'}
        if not matches:
            status = 'missing'
        elif len(identities) > 1:
            status = 'conflict'
        elif any(m['status'] != 'read' for m in matches) or identities != {expected}:
            status = 'mismatch'
        else:
            status = 'verified'
        records.append({'id': aid, 'required': aid in required, 'status': status,
                        'expected': {'bytes': expected[0], 'sha256': expected[1]},
                        'matches': matches})
    counts = {s: sum(r['status'] == s for r in records)
              for s in ['verified', 'missing', 'mismatch', 'conflict']}
    bad = counts['mismatch'] or counts['conflict']
    return {'status': 'failed' if bad else ('partial' if counts['missing'] else 'verified'),
            'selected_groups': selected, 'semantic_assets': len(records),
            'required_semantic_assets': len(required),
            'unique_sha256': len({by_id[i]['sha256'] for i in ids}),
            'roots_supplied': len(roots), 'files_checked': len(cache),
            'files_read': sum(item['status'] == 'read' for item in cache.values()),
            'counts': counts,
            'required_missing': sum(r['required'] and r['status'] == 'missing' for r in records),
            'results': records}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', type=Path, default=DEFAULT_INDEX)
    parser.add_argument('--asset-root', type=Path, action='append', default=[],
                        help='Explicit directory containing registered PNG filenames; no recursion.')
    parser.add_argument('--group', action='append', help='Limit asset checks to a named review group.')
    parser.add_argument('--require-assets', action='store_true',
                        help='Fail on required missing files; requires at least one --asset-root.')
    parser.add_argument('--output', type=Path, help='Create a new JSON receipt; never overwrite a file.')
    args = parser.parse_args(argv)
    if args.require_assets and not args.asset_root:
        parser.error('--require-assets needs at least one --asset-root')
    try:
        index, source_result = load_index(args.index)
        asset_result = inspect_assets(index, args.asset_root, args.group)
        failed = source_result['status'] == 'failed' or asset_result['status'] == 'failed'
        if args.require_assets and asset_result.get('required_missing', 0):
            failed = True
        result = {'record_type': 'art_review_index_verification', 'runtime_manifest': False,
                  'index_sha256': hashlib.sha256(args.index.read_bytes()).hexdigest(),
                  'source_checks': source_result, 'asset_checks': asset_result,
                  'required_assets_enforced': args.require_assets,
                  'art_visual_review_performed': False, 'original_files_modified': False,
                  'exit_code': 1 if failed else 0}
        code = result['exit_code']
    except (InvalidIndex, OSError, ValueError, KeyError, TypeError) as exc:
        # Avoid echoing local filesystem paths from OS exceptions into receipts.
        message = str(exc) if isinstance(exc, InvalidIndex) else 'input could not be read or parsed'
        result, code = {'record_type': 'art_review_index_verification',
                        'error': message, 'exit_code': 2}, 2
    text = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        try:
            with args.output.open('x', encoding='utf-8') as output:
                output.write(text)
        except OSError:
            print('Could not create receipt; output must be a new writable file.', file=sys.stderr)
            return 2
    print(text, end='')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
