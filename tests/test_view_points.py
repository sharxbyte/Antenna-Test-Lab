"""Points in the 3D view must show. VTK's "points as spheres" draws nothing on this PC's card, which hid the chamber map
and the scan ring of the Small Scale Range tab (user's screens, 2026-12-14)."""
import numpy as np
from PySide6.QtWidgets import QApplication
from vtkmodules.util.numpy_support import vtk_to_numpy
from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter

from rcsrange.ui import theme
from rcsrange.ui.view3d import View3D


def test_points_are_drawn():
    QApplication.instance() or QApplication([])
    v = View3D()
    v.win.SetOffScreenRendering(1)
    v.win.SetSize(300, 300)
    g = np.linspace(-1, 1, 11)
    v.points("p", np.c_[np.repeat(g, 11), np.tile(g, 11), np.zeros(121)], "error", 8)
    v.ren.ResetCamera()
    v.win.Render()
    f = vtkWindowToImageFilter()
    f.SetInput(v.win)
    f.Update()
    img = vtk_to_numpy(f.GetOutput().GetPointData().GetScalars())[:, :3].astype(int)
    want = np.array(theme.rgb("error")) * 255
    drawn = (np.abs(img - want).sum(1) < 60).sum()
    assert drawn > 121 * 20                                    # every point, several pixels each
    v.win.Finalize()
