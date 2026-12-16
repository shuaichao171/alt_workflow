# -*- coding: ascii -*-
"""Display vertical displacement of the deformed plate in Abaqus/CAE.
Run from the directory containing SquarePlate.odb.
"""
from abaqus import *
from abaqusConstants import *
from caeModules import *
import visualization
import os

if os.path.exists('SquarePlate_U3.png'):
    raise IOError('Plot already exists, use a fresh directory')
odb = session.openOdb(name='SquarePlate.odb', readOnly=True)
vp = session.viewports[session.currentViewportName]
vp.setValues(displayedObject=odb)
vp.odbDisplay.setFrame(step=0, frame=-1)
vp.odbDisplay.setPrimaryVariable(variableLabel='U',outputPosition=NODAL,
                                refinement=(COMPONENT,'U3'))
vp.odbDisplay.display.setValues(plotState=(CONTOURS_ON_DEF,))
vp.odbDisplay.commonOptions.setValues(deformationScaling=UNIFORM,
    uniformScaleFactor=100.0, visibleEdges=FEATURE)
vp.odbDisplay.contourOptions.setValues(numIntervals=12)
vp.viewportAnnotationOptions.setValues(triad=ON, title=OFF, state=OFF,
    compass=OFF, legend=ON, legendDecimalPlaces=3, legendNumberFormat=FIXED)
vp.view.setValues(session.views['Iso'])
vp.view.setValues(cameraPosition=(185.,-185.,110.),cameraTarget=(50.,50.,-8.0),
                  cameraUpVector=(0.,0.,1.))
vp.view.fitView()
vp.view.zoom(zoomFactor=0.74)
vp.view.pan(xFraction=0.125, yFraction=0.)
session.printOptions.setValues(vpDecorations=OFF, vpBackground=OFF,
    rendition=COLOR, reduceColors=False)
session.pngOptions.setValues(imageSize=(1600,1000))
session.printToFile(fileName='SquarePlate_U3', format=PNG, canvasObjects=(vp,))
