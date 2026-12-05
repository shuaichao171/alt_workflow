#!/usr/bin/env python3
"""Temporarily set one AVD's http_proxy and restore its exact recorded state.

Only the explicit serial/AVD is used. Settings reads and writes are not an
Android-side compare-and-swap transaction: do not run concurrent proxy writers.
Snapshots can contain private network information; do not print their contents.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile


class ProxyError(Exception):
    """A safe diagnostic that must not contain proxy values or raw ADB output."""


def _text(value, allow_empty=False):
    return (isinstance(value, str) and (allow_empty or bool(value.strip()))
            and not any(char in value for char in '\r\n\0'))


class Device:
    def __init__(self, adb, serial, avd):
        if not all(_text(value) for value in (adb, serial, avd)):
            raise ProxyError('ADB executable, serial and AVD name must be explicit.')
        self.adb, self.serial, self.avd = adb, serial, avd

    def shell(self, *args):
        try:
            result = subprocess.run(
                [self.adb, '-s', self.serial, 'shell', shlex.join(args)],
                capture_output=True, text=True, encoding='utf-8', errors='strict',
                timeout=20, check=False)
        except (OSError, subprocess.TimeoutExpired, UnicodeError):
            raise ProxyError('ADB command failed; device state is unconfirmed.') from None
        if result.returncode != 0 or result.stderr.strip():
            raise ProxyError('ADB command failed; device state is unconfirmed.')
        return result.stdout

    def identify(self):
        actual = self.shell('getprop', 'ro.boot.qemu.avd_name').rstrip('\r\n')
        if not actual or actual != self.avd:
            raise ProxyError('AVD identity mismatch; refusing to change settings.')

    def read_proxy(self):
        # `settings get` prints "null" for absence AND for a literal value "null".
        result = {'present': False, 'value': None}
        valid_settings = 0
        for line in self.shell('settings', 'list', 'global').splitlines():
            if not line:
                continue
            key, separator, value = line.partition('=')
            if not separator or not key or key != key.strip():
                raise ProxyError('Global settings output is invalid; absence is not established.')
            valid_settings += 1
            if key == 'http_proxy':
                if result['present'] or not _text(value, allow_empty=True):
                    raise ProxyError('Proxy setting output is ambiguous or invalid.')
                result = {'present': True, 'value': value}
        if not valid_settings:
            raise ProxyError('Global settings output is empty; the read is unconfirmed.')
        return result

    def write_proxy(self, value):
        if value['present']:
            self.shell('settings', 'put', 'global', 'http_proxy', value['value'])
        else:
            self.shell('settings', 'delete', 'global', 'http_proxy')


def _validate_value(value):
    return (isinstance(value, dict) and set(value) == {'present', 'value'}
            and type(value['present']) is bool
            and (_text(value['value'], allow_empty=True) if value['present'] else value['value'] is None))


def _read_state(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
            or info.st_size > 65536):
        raise ProxyError('Recovery snapshot is not a small regular file.')
    state = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(state, dict) or state.get('schema') != 1
            or not _text(state.get('serial')) or not _text(state.get('avd'))
            or not _validate_value(state.get('original')) or not _validate_value(state.get('applied'))
            or not state['applied']['present']
            or state.get('state') not in ('prepared', 'applied', 'restoring', 'restored')):
        raise ProxyError('Recovery snapshot has an unsupported or invalid schema.')
    return state


def _write_json(stream, state):
    json.dump(state, stream, ensure_ascii=False, indent=2)
    stream.flush()
    os.fsync(stream.fileno())


def _create_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    # CreateNew: an earlier task's recovery evidence must never be replaced.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        _write_json(stream, state)


def _save_state(path, state, phase):
    updated = {**state, 'state': phase}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.' + path.name + '.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            _write_json(stream, updated)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    state['state'] = phase


def apply(device, state_path, proxy):
    state_path = Path(state_path)
    if state_path.exists() or state_path.is_symlink():
        raise ProxyError('Recovery snapshot already exists; use a new task path or restore it.')
    if not _text(proxy, allow_empty=True):
        raise ProxyError('Temporary proxy must be a single setting value.')
    device.identify()
    original = device.read_proxy()
    state = {'schema': 1, 'serial': device.serial, 'avd': device.avd,
             'original': original, 'applied': {'present': True, 'value': proxy}, 'state': 'prepared'}
    _create_state(state_path, state)  # Durable recovery evidence precedes any settings write.
    device.identify()
    if device.read_proxy() != original:
        raise ProxyError('Proxy changed during preparation; refusing to overwrite another setting.')
    if original != state['applied']:
        device.write_proxy(state['applied'])
    device.identify()
    if device.read_proxy() != state['applied']:
        raise ProxyError('Temporary proxy was not verified; retain the snapshot for recovery.')
    _save_state(state_path, state, 'applied')


def restore(device, state_path):
    state_path = Path(state_path)
    state = _read_state(state_path)
    if state['serial'] != device.serial or state['avd'] != device.avd:
        raise ProxyError('Snapshot belongs to a different serial or AVD; refusing restoration.')
    device.identify()
    current = device.read_proxy()
    if current == state['original']:
        if state['state'] != 'restored':
            _save_state(state_path, state, 'restored')
        return
    # A completed snapshot cannot authorize another write after someone changes it.
    if state['state'] == 'restored' or current != state['applied']:
        raise ProxyError('Proxy differs from this task state; refusing to overwrite another setting.')
    _save_state(state_path, state, 'restoring')
    device.identify()
    current = device.read_proxy()
    if current not in (state['applied'], state['original']):
        raise ProxyError('Proxy changed before restoration; refusing to overwrite another setting.')
    if current != state['original']:
        device.write_proxy(state['original'])
    device.identify()
    if device.read_proxy() != state['original']:
        raise ProxyError('Restoration was not verified; keep the AVD and recovery snapshot.')
    _save_state(state_path, state, 'restored')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('apply', 'restore'))
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--serial', required=True)
    parser.add_argument('--avd', required=True)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--proxy', help='temporary proxy value, required for apply')
    args = parser.parse_args(argv)
    if args.operation == 'apply' and args.proxy is None:
        parser.error('apply requires --proxy')
    if args.operation == 'restore' and args.proxy is not None:
        parser.error('restore uses the recorded original; omit --proxy')
    try:
        device = Device(args.adb, args.serial, args.avd)
        if args.operation == 'apply':
            apply(device, args.state, args.proxy)
            print('Temporary proxy applied and verified; recovery snapshot retained.')
        else:
            restore(device, args.state)
            print('Proxy restored and verified; recovery snapshot retained.')
        return 0
    except ProxyError as error:
        print('proxy_state: ' + str(error), file=sys.stderr)
    except (OSError, ValueError, TypeError):
        # No raw command output, proxy value, JSON content or private path in diagnostics.
        print('proxy_state: snapshot or command processing failed; retain recovery evidence.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
