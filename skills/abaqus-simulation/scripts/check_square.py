# -*- coding: ascii -*-
"""Read the single-instance square demo, not a general-purpose ODB reader."""
from odbAccess import openOdb
import json
import os
from math import sqrt

for filename in ('checks.json', 'nodes.csv', 'midline.csv'):
    if os.path.exists(filename):
        raise IOError('Output already exists: ' + filename)

odb = openOdb(path='SquarePlate.odb', readOnly=True)
try:
    a = odb.rootAssembly
    if len(a.instances) != 1:
        raise ValueError('This check expects exactly one plate instance')
    inst = a.instances['PLATE-1']
    step = odb.steps['Bend']
    frame = step.frames[-1]
    fields = frame.fieldOutputs
    def series(key, region=None):
        val = fields[key]
        if region is not None:
            val = val.getSubset(region=a.nodeSets[region])
        return dict((v.nodeLabel, tuple(float(q) for q in v.data)) for v in val.values)
    def norm(v):
        return sqrt(sum(i*i for i in v))
    def total(values):
        return [sum(v[k] for v in values.values()) for k in range(3)]
    xyz = dict((nd.label, tuple(float(q) for q in nd.coordinates)) for nd in inst.nodes)
    u = series('U')
    rf = series('RF', 'CLAMP')
    rm = series('RM', 'CLAMP')
    cf = series('CF')
    tip, = series('U', 'TIPMID')
    edge = sorted((k for k in xyz if abs(xyz[k][0]-100.)<0.001), key=lambda k: xyz[k][1])
    mid = sorted(series('U','MIDLINE'), key=lambda k: xyz[k][0])
    moment_y = sum(v[1] for v in rm.values()) - sum(xyz[k][0]*v[2] for k,v in rf.items())
    max_fix = max(norm(u[k]) for k in rf)
    minnode = min(u, key=lambda k:u[k][2])
    energy = 0.5*sum(sum(u[k][i]*f[i] for i in range(3)) for k,f in cf.items())
    sym = max(abs(u[k][2]-u[j][2]) for k,j in zip(edge,reversed(edge)))
    d = dict(nodes=len(xyz), elements=len(inst.elements), step_time=frame.frameValue,
             U3_mid_mm=u[tip][2], U3_corners_mm=[u[k][2] for k in (edge[0],edge[-1])],
             U3_min_mm=u[minnode][2], U3_min_point_mm=xyz[minnode],
             mean_edge_U3_mm=sum((u[i][2]+u[j][2])/2 for i,j in zip(edge[:-1],edge[1:]))/(len(edge)-1),
             reaction_N=total(rf), force_N=total(cf), clamp_My_Nmm=moment_y,
             max_fixed_U_mm=max_fix, max_symmetry_difference_mm=sym, half_F_dot_U_Nmm=energy)
    n = int(round(sqrt(len(inst.elements))))
    ok = (n*n == len(inst.elements) and len(xyz) == (n+1)**2 and
          len(mid) == len(edge) == len(rf) == n+1 and tip == edge[n//2] and
          abs(frame.frameValue-1.)<1.e-6 and abs(d['reaction_N'][2]-1)<1.e-4 and
          abs(d['force_N'][2]+1)<1.e-4 and abs(moment_y+100.)<0.01 and
          max_fix<1.e-8 and sym<1.e-6 and -0.19<u[tip][2]<-0.17 and
          abs(u[minnode][2]-u[tip][2])<1.e-6 and energy>0)
    d['passed'] = ok
    with open('checks.json','w') as f:
        json.dump(d, f, indent=2, sort_keys=True, allow_nan=False)
    for filename, labels in [('midline.csv',mid),('nodes.csv',sorted(xyz))]:
        with open(filename,'w') as f:
            f.write('Node,X_mm,Y_mm,Z_mm,U1_mm,U2_mm,U3_mm,Downward_mm\n')
            for k in labels:
                f.write('%d,%.5f,%.5f,%.5f,%.10g,%.10g,%.10g,%.10g\n' %
                        ((k,) + xyz[k] + u[k] + (-u[k][2],)))
    print(json.dumps(d, indent=2, sort_keys=True))
    if not ok:
        raise RuntimeError('Check force balance, symmetry and the displacement range')
finally:
    odb.close()
