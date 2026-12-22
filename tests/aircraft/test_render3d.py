"""Views of the 3D model (step spec #143): solids with a known image."""

import numpy
import pytest

from mdo.aircraft.render3d import FRONT, TOP, extent, oblique, overlay, shade


def _rectangle(x0, x1, y0, y1, z=0.0):
    """Two triangles of a horizontal rectangle."""
    a, b, c, d = (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)
    return numpy.array([[a, b, c], [a, c, d]])


def test_square_area():
    """A rectangle 2 m wide (y) and 1 m long (x): its area, its place and square pixels."""
    mesh = _rectangle(1.0, 2.0, 3.0, 5.0)
    frame = (2.0, 6.0, -4.0, 0.0)  # right = y, up = -x
    image = shade(mesh, TOP, frame, 400)
    assert image.shape == (400, 400)
    assert shade(mesh, TOP, (2.0, 6.0, -2.0, 0.0), 400).shape == (200, 400)
    drawn = ~numpy.isnan(image)
    assert drawn.sum() * 0.01**2 == pytest.approx(2.0, rel=0.01)
    rows, columns = numpy.nonzero(drawn)
    # x 1 to 2 m is 1 to 2 m under the top; y 3 to 5 m is 1 to 3 m from the left edge.
    assert (rows.min(), rows.max()) == (100, 199)
    assert (columns.min(), columns.max()) == (100, 299)
    assert drawn[100:200, 100:300].all()  # no gap along the common edge
    values = image[drawn]
    assert numpy.ptp(values) < 1e-12 and 0.0 < values[0] <= 1.0

    assert extent([mesh, _rectangle(0.0, 1.0, 0.0, 1.0)], TOP) == (-0.5, 5.5, -2.5, 0.5)
    assert extent([mesh], TOP, margin_m=0.0) == (3.0, 5.0, -2.0, -1.0)
    # Cut by the frame: only the half with y under 4 m is left.
    half = shade(mesh, TOP, (2.0, 4.0, -4.0, 0.0), 200)
    assert (~numpy.isnan(half)).sum() * 0.01**2 == pytest.approx(1.0, rel=0.01)
    with pytest.raises(ValueError, match="empty image"):
        shade(mesh, TOP, (2.0, 2.0, 0.0, 1.0), 10)


def test_nearest_wins():
    """Of two crossing-free triangles the nearer one is seen, whatever their order."""
    low = numpy.array([[[0.0, 0.0, 0.0], [4.0, 0.0, 0.0], [0.0, 4.0, 0.0]]])
    tilted = numpy.array([[[0.0, 0.0, 1.0], [2.0, 0.0, 2.0], [0.0, 2.0, 1.0]]])
    frame = (0.0, 4.0, -4.0, 0.0)
    alone = shade(tilted, TOP, frame, 80)
    under = shade(low, TOP, frame, 80)
    covered = ~numpy.isnan(alone)
    assert covered.any() and abs(numpy.nanmax(alone) - numpy.nanmax(under)) > 0.01
    for order in ((low, tilted), (tilted, low)):
        image = shade(numpy.concatenate(order), TOP, frame, 80)
        assert numpy.array_equal(image[covered], alone[covered])
        assert numpy.array_equal(image[~covered], under[~covered], equal_nan=True)
    # From below, the other one hides it.
    below = type(TOP)((0.0, -1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, -1.0))
    image = shade(numpy.concatenate((tilted, low)), below, (-4.0, 0.0, -4.0, 0.0), 80)
    assert numpy.unique(image[~numpy.isnan(image)]).size == 1


def test_views():
    """Right-handed unit axes; the nose is up in TOP; the observer moves as the spec says."""
    for view in (TOP, FRONT, oblique(35.0, 28.0), oblique(-120.0, -10.0)):
        axes = numpy.array([view.right, view.up, view.towards])
        assert axes @ axes.T == pytest.approx(numpy.eye(3), abs=1e-12)
        assert numpy.cross(view.right, view.up) == pytest.approx(axes[2], abs=1e-12)

    nose, tail = _rectangle(0.0, 1.0, 0.0, 1.0), _rectangle(9.0, 10.0, 2.0, 3.0)
    frame = extent([nose, tail], TOP)
    rows, columns = (
        [
            numpy.nonzero(~numpy.isnan(shade(mesh, TOP, frame, 100)))[k].mean()
            for mesh in (nose, tail)
        ]
        for k in (0, 1)
    )
    assert rows[0] < rows[1]  # row 0 is the top
    assert columns[0] < columns[1]  # the right wing (y > 0) is to the right

    straight = oblique(0.0, 0.0)
    for name in ("right", "up", "towards"):
        assert getattr(straight, name) == pytest.approx(getattr(FRONT, name), abs=1e-15)
    assert oblique(35.0, 0.0).towards[1] > 0.0  # to the right wing
    assert oblique(35.0, 28.0).towards[2] == pytest.approx(0.4694715628)  # sin 28 deg
    assert oblique(35.0, 28.0).towards[0] < 0.0  # still ahead


def test_overlay_colours():
    """The four cases, by their dominant channel."""
    nan = numpy.nan
    image = overlay(numpy.array([[0.5, nan, 0.9, nan]]), numpy.array([[nan, 0.5, 0.4, nan]]))
    assert image.shape == (1, 4, 3)
    blue, red, grey, white = image[0]
    assert blue[2] > 2 * blue[0] and blue[2] > 2 * blue[1]
    assert red[0] > 2 * red[1] and red[0] > 2 * red[2]
    assert grey[0] == grey[1] == grey[2] and 0.0 < grey[0] < 1.0
    assert white.tolist() == [1.0, 1.0, 1.0]
    with pytest.raises(ValueError, match="different shapes"):
        overlay(numpy.zeros((2, 2)), numpy.zeros((2, 3)))


def test_empty_is_nan():
    """Nothing in the frame, no triangle, or a triangle seen edge-on: all NaN."""
    frame = (0.0, 1.0, 0.0, 1.0)
    for mesh in (numpy.empty((0, 3, 3)), _rectangle(50.0, 51.0, 50.0, 51.0)):
        image = shade(mesh, TOP, frame, 10)
        assert image.shape == (10, 10) and numpy.isnan(image).all()
    edge_on = shade(_rectangle(0.0, 1.0, 0.0, 1.0), FRONT, (-1.0, 0.0, -0.5, 0.5), 10)
    assert numpy.isnan(edge_on).all()
