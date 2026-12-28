#!/usr/bin/env python3

import json

from harness import TestContext, requires, run
from harness.metadata import discover_tests, read_requirements, test_name
from harness.profile import load_profile, merge_profiles, parse_peer_banner
from harness.results import test_fail

@requires(transports={'pipe'}, tags={'harness'})
def test(context: TestContext):
    test_paths = discover_tests(context.repository / 'testsuite' / 'tests')
    requirements = {test_name(path): read_requirements(path) for path in test_paths}
    paths = sorted((context.repository / 'testsuite' / 'profiles').glob('*.json'))
    profiles = [load_profile(path) for path in paths]
    if not any(profile.version for profile in profiles) or not any(profile.unsupported for profile in profiles):
        test_fail('profile set is incomplete')
    features = {feature for values in requirements.values() if values for feature in values['features']}
    structural = {'asan', 'legacy_peer', 'nonroot', 'protocol_30', 'protocol_33', 'root', 'tcp'}
    for profile in profiles:
        unknown = (set(profile.not_applicable) | set(profile.unsupported)) - features
        if unknown:
            test_fail(f'{profile.name} permits unknown capabilities: {", ".join(sorted(unknown))}')
        misplaced = set(profile.unsupported) & structural
        if misplaced:
            test_fail(f'{profile.name} treats structural requirements as unsupported: '
                      f'{", ".join(sorted(misplaced))}')
        merge_profiles([profile])
    peers = {profile.version for profile in profiles if profile.version}
    releases = (context.repository / 'old_versions' / 'releases.txt').read_text().splitlines()
    if peers != {line.split()[0] for line in releases}:
        test_fail('peer profiles do not match the old releases')
    by_name = {profile.name: profile for profile in profiles}
    environment = [by_name[name] for name in ('linux', 'non-asan', 'pipe', 'root', 'self-peer')]
    version, protocol, not_applicable, unsupported = merge_profiles(environment)
    expected_n_a = {'asan', 'darwin', 'darwin_interpose', 'legacy_peer', 'nonroot', 'tcp'}
    if version or protocol or set(not_applicable) != expected_n_a or not unsupported:
        test_fail('platform profile composition failed')
    _, _, not_applicable, unsupported = merge_profiles([by_name['nonroot'], by_name['cygwin']])
    if 'device_nodes' not in not_applicable or 'device_nodes' in unsupported:
        test_fail('N/A did not take precedence over unsupported')
    banners = (
        ('3.5.1-gabc', '3.5.1'),
        ('4.0.0dev-gabc', '4.0.0dev'),
        ('4.0.0pre1-gabc', '4.0.0pre1'),
        ('4.0.0alpha1-gabc', '4.0.0alpha1'),
        ('4.0.0beta1-gabc', '4.0.0beta1'),
        ('4.0.0rc1-gabc', '4.0.0rc1'),
    )
    for banner, version in banners:
        if parse_peer_banner(f'rsync  version {banner}  protocol version 33') != (version, 33):
            test_fail(f'{version} banner was not parsed')

    n_a_path = context.scratch / 'n-a.json'
    n_a_path.write_text(json.dumps({'not_applicable': {'tcp': 'pipe transport'}}))
    n_a = load_profile(n_a_path)
    if n_a.not_applicable != {'tcp': 'pipe transport'}:
        test_fail('N/A requirements were not loaded')
    conflict_path = context.scratch / 'conflict.json'
    conflict_path.write_text(json.dumps({'not_applicable': {'tcp': 'different reason'}}))
    combined = merge_profiles([n_a, load_profile(conflict_path)])[2]
    if combined['tcp'] != ('different reason', 'pipe transport'):
        test_fail('composed N/A reasons were lost')

    def reject(name, data):
        path = context.scratch / name
        path.write_text(json.dumps(data))
        try:
            load_profile(path)
        except ValueError:
            return
        test_fail(f'{name} was accepted')

    reject('field.json', {'unknown': {}})
    reject('object.json', [])
    reject('version.json', {'version': ''})
    reject('version-format.json', {'version': 'current', 'protocol': 33})
    reject('missing-protocol.json', {'version': '3.4.1'})
    reject('wrong-name.json', {'version': '3.4.1', 'protocol': 32})
    reject('protocol.json', {'protocol': True})
    reject('not-applicable.json', {'not_applicable': {'tcp': ''}})
    reject('unsupported.json', {'unsupported': {'acl': ''}})
    duplicate = context.scratch / 'duplicate.json'
    duplicate.write_text('{"unsupported": {}, "unsupported": {}}')
    try:
        load_profile(duplicate)
    except ValueError:
        pass
    else:
        test_fail('a duplicate profile field was accepted')

if __name__ == '__main__':
    run(test)
