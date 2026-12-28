from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .results import EXECUTABLE_VERSION_PATTERN, unique_object

@dataclass(frozen=True)
class Profile:
    name: str
    version: Optional[str]
    protocol: Optional[int]
    not_applicable: dict
    unsupported: dict

def _mapping(path, field, values):
    if not isinstance(values, dict):
        raise ValueError(f'{path}: invalid {field}')
    if not all(isinstance(key, str) and key and isinstance(value, str) and value
               for key, value in values.items()):
        raise ValueError(f'{path}: invalid {field}')
    return dict(values)

def load_profile(path):
    path = Path(path)
    data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object)
    if not isinstance(data, dict):
        raise ValueError(f'{path}: profile must be an object')
    if set(data) - {'version', 'protocol', 'not_applicable', 'unsupported'}:
        raise ValueError(f'{path}: unknown profile field')
    version = data.get('version')
    if version is not None and (not isinstance(version, str)
                                or not re.fullmatch(r'\d+(?:\.\d+)+', version)):
        raise ValueError(f'{path}: invalid version')
    protocol = data.get('protocol')
    if protocol is not None and (type(protocol) is not int or protocol <= 0):
        raise ValueError(f'{path}: invalid protocol')
    if version is not None and protocol is None:
        raise ValueError(f'{path}: version profile requires protocol')
    if version is not None and path.stem != f'peer-{version}':
        raise ValueError(f'{path}: version does not match profile name')
    not_applicable = _mapping(path, 'not_applicable', data.get('not_applicable', {}))
    unsupported = _mapping(path, 'unsupported', data.get('unsupported', {}))
    return Profile(path.stem, version, protocol, not_applicable, unsupported)

def parse_peer_banner(text):
    match = re.search(rf'^rsync\s+version\s+({EXECUTABLE_VERSION_PATTERN})(?:-\S+)?'
                      r'\s+protocol\s+version\s+(\d+)\s*$',
                      text, re.MULTILINE)
    if not match:
        raise ValueError('invalid rsync version banner')
    return match.group(1), int(match.group(2))

def merge_profiles(profiles):
    version = None
    protocol = None
    not_applicable = {}
    unsupported = set()
    for profile in profiles:
        if profile.version:
            if version and version != profile.version:
                raise ValueError(f'conflicting versions: {version}, {profile.version}')
            version = profile.version
        if profile.protocol:
            if protocol and protocol != profile.protocol:
                raise ValueError(f'conflicting protocols: {protocol}, {profile.protocol}')
            protocol = profile.protocol
        for capability, reason in profile.not_applicable.items():
            not_applicable.setdefault(capability, set()).add(reason)
        unsupported.update(profile.unsupported)
    unsupported.difference_update(not_applicable)
    reasons = {capability: tuple(sorted(values))
               for capability, values in not_applicable.items()}
    return version, protocol, reasons, unsupported
