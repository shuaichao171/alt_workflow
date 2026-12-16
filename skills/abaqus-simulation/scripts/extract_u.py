# -*- coding: ascii -*-
"""Abaqus Python 2.7/3: export real, time-domain nodal U. Keep model units."""
from __future__ import print_function

import argparse
import csv
import math
import os
import sys

from abaqusConstants import DOUBLE_PRECISION, NODAL, ON, TIME
from odbAccess import openOdb


def series(odb, args):
    assembly = odb.rootAssembly
    if args.instance is not None:
        if args.instance not in assembly.instances:
            raise ValueError('Unknown instance: %s' % args.instance)
        owner = assembly.instances[args.instance]
    else:
        owner = assembly
    if args.set_name not in owner.nodeSets:
        raise ValueError('Unknown node set: %s (check case and --instance)' % args.set_name)
    region = owner.nodeSets[args.set_name]
    # Assembly sets contain one node array per instance. Local sets are flat.
    groups = region.nodes if args.instance is None else (region.nodes,)
    expected = set((node.instanceName, node.label) for group in groups for node in group)
    if not expected:
        raise ValueError('Empty node set')
    if len(expected) > 1 and not args.all_nodes:
        raise ValueError('%d nodes found. Use --all-nodes to export each separately.' % len(expected))

    names = [args.step] if args.step is not None else odb.steps.keys()
    if not names:
        raise ValueError('No steps in ODB')
    for name in names:
        if name not in odb.steps:
            raise ValueError('Unknown step: %s' % name)
        step = odb.steps[name]
        if step.domain != TIME or not len(step.frames):
            raise ValueError('Expected a time-domain step with frames: %s' % name)
        for frame in step.frames:
            where = '%s, frame %d' % (name, frame.frameId)
            if 'U' not in frame.fieldOutputs:
                raise ValueError('Missing U field output at ' + where)
            field = frame.fieldOutputs['U']
            if field.isComplex == ON or args.component not in field.componentLabels:
                raise ValueError('Missing or complex %s at %s' % (args.component, where))
            axis = field.componentLabels.index(args.component)
            found = {}
            for value in field.getSubset(region=region).values:
                key = (value.instance.name, value.nodeLabel)
                if value.position != NODAL or key in found:
                    raise ValueError('Expected one nodal U per node at ' + where)
                data = value.dataDouble if value.precision == DOUBLE_PRECISION else value.data
                u = float(data[axis])
                if math.isnan(u) or math.isinf(u):
                    raise ValueError('Non-finite U at ' + where)
                found[key] = u
            if set(found) != expected:
                raise ValueError('U does not cover the exact node set at ' + where)
            for instance, label in sorted(found):
                u = found[(instance, label)]
                yield (name, frame.frameId, float(frame.frameValue), instance, label,
                       args.component, u, -u if args.down_negative else u)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--odb', required=True)
    parser.add_argument('--set', required=True, dest='set_name', help='Exact node set name')
    parser.add_argument('--instance', help='Use instance node sets instead of assembly sets')
    parser.add_argument('--component', required=True, choices=('U1', 'U2', 'U3'))
    parser.add_argument('--step', help='Exact step name. Default: all time steps, reject other domains')
    parser.add_argument('--down-negative', action='store_true', help='signed_u = -raw_u')
    parser.add_argument('--all-nodes', action='store_true', help='Allow multi-node sets without averaging')
    parser.add_argument('--out', required=True, help='New CSV path')
    args = parser.parse_args()
    if not args.out.lower().endswith('.csv') or os.path.lexists(args.out):
        parser.error('--out must be a new .csv file')

    odb = openOdb(path=args.odb, readOnly=True)
    try:
        # Exclusive mode prevents races. On validation failure discard our partial CSV.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
        fd = os.open(args.out, flags)
        try:
            stream = (os.fdopen(fd, 'wb') if sys.version_info[0] == 2 else
                      os.fdopen(fd, 'w', newline='', encoding='utf-8'))
            with stream:
                writer = csv.writer(stream)
                writer.writerow(('step', 'frame', 'step_time', 'instance', 'node',
                                 'component', 'raw_u', 'signed_u'))
                for count, row in enumerate(series(odb, args), 1):
                    writer.writerow(row)
        except BaseException:
            os.remove(args.out)
            raise
    finally:
        odb.close()
    # Some Abaqus launchers return zero even on script errors.
    print('EXTRACT_U_OK rows=%d' % count)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit('extract_u: %s' % error)
