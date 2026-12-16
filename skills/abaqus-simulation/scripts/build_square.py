# -*- coding: ascii -*-
"""Abaqus/CAE 2020, N-mm-MPa. Use a fresh process and run directory."""
from abaqus import *
from abaqusConstants import *
from caeModules import *
from mesh import ElemType
import os

length = 100.0
width = 100.0
thickness = 1.0
E, nu = 210000.0, 0.30
force = 1.0
n = int(os.environ.get('SQUARE_DIVISIONS', '20'))
if n < 4 or n % 2:
    raise ValueError('Use an even number of elements per side (>=4).')
jobname = 'SquarePlate'
for ext in ('.cae', '.odb', '.inp', '.lck', '.jnl', '.sta', '.msg', '.dat'):
    if os.path.exists(jobname+ext):
        raise IOError('Use an empty directory to avoid replacing existing work.')

if (mdb.pathName not in ('', '<unnamed>') or len(mdb.models) != 1 or
        'Model-1' not in mdb.models or len(mdb.models['Model-1'].parts)):
    raise RuntimeError('Start a new CAE process before running this demo.')

mdb.models.changeKey(fromName='Model-1', toName='Square')
m = mdb.models['Square']
s = m.ConstrainedSketch(name='Plan', sheetSize=300.0)
s.rectangle(point1=(0.0, 0.0), point2=(length, width))
p = m.Part(name='Plate', dimensionality=THREE_D, type=DEFORMABLE_BODY)
p.BaseShell(sketch=s)
del m.sketches['Plan']
m.Material(name='Elastic').Elastic(table=((E, nu),))
m.HomogeneousShellSection(name='PlateSection', material='Elastic',
    thickness=thickness, integrationRule=SIMPSON, numIntPts=5)
p.Set(name='Shell', faces=p.faces[:])
p.SectionAssignment(region=p.sets['Shell'], sectionName='PlateSection')
p.setMeshControls(regions=p.faces[:], elemShape=QUAD, technique=STRUCTURED)
p.setElementType(regions=(p.faces[:],), elemTypes=(ElemType(elemCode=S4R,
    elemLibrary=STANDARD),))
p.seedEdgeByNumber(edges=p.edges[:], number=n, constraint=FIXED)
p.generateMesh()
if len(p.elements) != n*n or len(p.nodes) != (n+1)**2:
    raise RuntimeError('Unexpected mesh size')

a = m.rootAssembly
a.DatumCsysByDefault(CARTESIAN)
inst = a.Instance(name='Plate-1', part=p, dependent=ON)
a.regenerate()
tol = 1.e-4
def nodes_at(name, condition):
    labels = tuple(nd.label for nd in inst.nodes if condition(*nd.coordinates))
    if not labels:
        raise RuntimeError(name)
    a.Set(name=name, nodes=inst.nodes.sequenceFromLabels(labels=labels))
    return a.sets[name]

clamp = nodes_at('Clamp', lambda x,y,z: abs(x)<tol)
tip = nodes_at('TipMid', lambda x,y,z: abs(x-length)<tol and abs(y-width/2.)<tol)
loaded = nodes_at('LoadedInterior', lambda x,y,z: abs(x-length)<tol and tol<y<width-tol)
corners = nodes_at('LoadedCorners', lambda x,y,z: abs(x-length)<tol and
                   (abs(y)<tol or abs(y-width)<tol))
nodes_at('Midline', lambda x,y,z: abs(y-width/2.)<tol)
if [len(b.nodes) for b in (clamp,tip,loaded,corners)] != [n+1,1,n-1,2]:
    raise RuntimeError('Node set size mismatch')

m.StaticStep(name='Bend', previous='Initial', nlgeom=OFF, timePeriod=1.0,
    initialInc=1.0, maxInc=1.0)
m.EncastreBC(name='Fixed-X0', createStepName='Initial', region=clamp)
# Consistent nodal forces for a uniform transverse load on a straight S4R edge.
m.ConcentratedForce(name='Edge-interior', createStepName='Bend',
    region=loaded, cf3=-force/n)
m.ConcentratedForce(name='Edge-corners', createStepName='Bend',
    region=corners, cf3=-force/(2*n))
m.fieldOutputRequests['F-Output-1'].setValues(variables=('U','RF','CF','S'))
m.HistoryOutputRequest(name='Tip-U3', createStepName='Bend',
    variables=('U3',), region=tip)
job = mdb.Job(name=jobname, model=m.name, type=ANALYSIS,
    description='Square cantilever plate. Total edge force -1 N along Z.',
    numCpus=1, numDomains=1)
job.writeInput(consistencyChecking=ON)
mdb.saveAs(pathName=jobname)
with open('model_ready.txt','w') as out:
    out.write('Nodes: %d; S4R elements: %d; total F3: %.6f N\n' %
        (len(p.nodes),len(p.elements),-force))
