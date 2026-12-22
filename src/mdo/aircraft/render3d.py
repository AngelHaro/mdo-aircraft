"""Orthographic images of triangle meshes, with numpy only.

Draws the views of the 3D model (step spec #143) from the triangles that OpenVSP exports: a
z-buffer keeps the nearest triangle at each pixel. Axes as in :mod:`mdo.aircraft.model3d`: x aft,
y to the right, z up; lengths in m.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy

# Flat shading, for legibility and not for physics: a light over the left shoulder of the observer
# (right, up, towards) and a floor so that no drawn face is black.
_LIGHT = numpy.array([-0.35, 0.45, 0.82])
_AMBIENT = 0.35
_EDGE_TOLERANCE = 1e-9  # share of a triangle: the common edge of two triangles leaves no gap
_BATCH_PIXELS = 1_000_000
# overlay: only in first, only in second, in both, in none
_BLUE, _RED, _GREY, _WHITE = (
    (0.12, 0.38, 0.80),
    (0.84, 0.15, 0.16),
    (0.72, 0.72, 0.72),
    (1.0, 1.0, 1.0),
)


@dataclass(frozen=True)
class View:
    """Axes of the image, unit vectors in the axes of the aircraft: right x up = towards."""

    right: tuple[float, float, float]
    up: tuple[float, float, float]
    towards: tuple[float, float, float]  # to the observer


TOP = View((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))  # nose up, right wing to the right
FRONT = View((0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (-1.0, 0.0, 0.0))  # seen from ahead


def oblique(azimuth_deg: float, elevation_deg: float) -> View:
    """View from ahead, turned to the right wing and raised.

    Parameters
    ----------
    azimuth_deg : float
        0 from ahead; positive moves the observer to the right wing.
    elevation_deg : float
        Positive moves the observer upwards.

    Returns
    -------
    View
        ``oblique(0, 0)`` equals :data:`FRONT`.
    """
    azimuth, elevation = math.radians(azimuth_deg), math.radians(elevation_deg)
    sin_a, cos_a = math.sin(azimuth), math.cos(azimuth)
    sin_e, cos_e = math.sin(elevation), math.cos(elevation)
    return View(
        right=(-sin_a, -cos_a, 0.0),
        up=(sin_e * cos_a, -sin_e * sin_a, cos_e),  # towards x right
        towards=(-cos_e * cos_a, cos_e * sin_a, sin_e),
    )


def _projected(triangles: numpy.ndarray, view: View) -> numpy.ndarray:
    """Coordinates (right, up, towards) of the vertices, m."""
    return triangles @ numpy.array([view.right, view.up, view.towards]).T


def extent(
    triangles: Sequence[numpy.ndarray], view: View, margin_m: float = 0.5
) -> tuple[float, float, float, float]:
    """Frame that holds several meshes in a view.

    Parameters
    ----------
    triangles : Sequence[numpy.ndarray]
        Meshes (n, 3, 3), m.
    view : View
    margin_m : float
        Added on the four sides.

    Returns
    -------
    tuple[float, float, float, float]
        right min, right max, up min, up max, m: the order of matplotlib.
    """
    points = numpy.concatenate([_projected(mesh, view).reshape(-1, 3) for mesh in triangles])
    low, high = points.min(axis=0) - margin_m, points.max(axis=0) + margin_m
    return float(low[0]), float(high[0]), float(low[1]), float(high[1])


def shade(
    triangles: numpy.ndarray,
    view: View,
    extent_m: tuple[float, float, float, float],
    width_px: int,
) -> numpy.ndarray:
    """Orthographic z-buffer image: flat shade in (0, 1], NaN where nothing is drawn.

    Parameters
    ----------
    triangles : numpy.ndarray
        Mesh (n, 3, 3), m; the order of the vertices does not matter.
    view : View
    extent_m : tuple[float, float, float, float]
        Frame of :func:`extent`; what falls outside is cut.
    width_px : int
        Columns; the pixels are square, so the rows follow from the frame.

    Returns
    -------
    numpy.ndarray
        Image (rows, columns); row 0 is the top.

    Raises
    ------
    ValueError
        An empty frame or ``width_px`` below 1.
    """
    left, right, bottom, top = extent_m
    if not (right > left and top > bottom and width_px >= 1):
        raise ValueError(f"empty image: extent {extent_m!r} m, {width_px!r} px")
    pixel_m = (right - left) / width_px
    height_px = max(1, round((top - bottom) / pixel_m))
    image = numpy.full((height_px, width_px), numpy.nan)
    nearest = numpy.full((height_px, width_px), -numpy.inf)

    points = _projected(numpy.asarray(triangles, dtype=float), view)
    normals = numpy.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    # Edge-on and empty triangles cover no pixel; twice the projected area is normal[2].
    drawn = numpy.abs(normals[:, 2]) > 0.0
    points, normals = points[drawn], normals[drawn]
    # Both faces look at the observer: the mirrored halves of a mesh have the opposite order.
    normals *= numpy.sign(normals[:, 2:]) / numpy.linalg.norm(normals, axis=1, keepdims=True)
    light = _LIGHT / numpy.linalg.norm(_LIGHT)
    shades = _AMBIENT + (1.0 - _AMBIENT) * numpy.clip(normals @ light, 0.0, 1.0)

    # Pixel coordinates: the centre of pixel (row, column) is at the integers (column, row).
    columns = (points[..., 0] - left) / pixel_m - 0.5
    rows = (top - points[..., 1]) / pixel_m - 0.5
    first_column = numpy.maximum(numpy.ceil(columns.min(axis=1)), 0).astype(int)
    last_column = numpy.minimum(numpy.floor(columns.max(axis=1)), width_px - 1).astype(int)
    first_row = numpy.maximum(numpy.ceil(rows.min(axis=1)), 0).astype(int)
    last_row = numpy.minimum(numpy.floor(rows.max(axis=1)), height_px - 1).astype(int)
    across = numpy.maximum(last_column - first_column + 1, 0)
    down = numpy.maximum(last_row - first_row + 1, 0)
    pixels = across * down  # of the window of each triangle
    # Triangles in batches of about _BATCH_PIXELS window pixels, so that the memory is bounded.
    batch = (numpy.cumsum(pixels) - pixels) // _BATCH_PIXELS
    for members in numpy.split(numpy.arange(len(pixels)), numpy.flatnonzero(numpy.diff(batch)) + 1):
        i = numpy.repeat(members, pixels[members])  # triangle of each pixel
        starts = numpy.cumsum(pixels[members]) - pixels[members]
        order = numpy.arange(len(i)) - numpy.repeat(starts, pixels[members])
        column = first_column[i] + order % across[i]
        row = first_row[i] + order // across[i]
        # Barycentric coordinates of the pixel centres; the first is 1 minus the other two.
        (c0, c1, c2), (r0, r1, r2) = columns[i].T, rows[i].T
        area = (c1 - c0) * (r2 - r0) - (c2 - c0) * (r1 - r0)
        second = ((column - c0) * (r2 - r0) - (row - r0) * (c2 - c0)) / area
        third = ((row - r0) * (c1 - c0) - (column - c0) * (r1 - r0)) / area
        z0, z1, z2 = points[i, :, 2].T
        depth = z0 + second * (z1 - z0) + third * (z2 - z0)
        seen = numpy.flatnonzero(
            (second >= -_EDGE_TOLERANCE)
            & (third >= -_EDGE_TOLERANCE)
            & (second + third <= 1.0 + _EDGE_TOLERANCE)
            & (depth > nearest[row, column])
        )
        seen = seen[numpy.argsort(depth[seen], kind="stable")]  # the nearest is written last
        nearest[row[seen], column[seen]] = depth[seen]
        image[row[seen], column[seen]] = shades[i[seen]]
    return image


def overlay(first: numpy.ndarray, second: numpy.ndarray) -> numpy.ndarray:
    """RGB: blue only in first, red only in second, grey in both, white in none.

    Parameters
    ----------
    first, second : numpy.ndarray
        Images of :func:`shade` with the same frame.

    Returns
    -------
    numpy.ndarray
        Image (rows, columns, 3) in [0, 1].

    Raises
    ------
    ValueError
        Images of different shapes.
    """
    if first.shape != second.shape:
        raise ValueError(f"images of different shapes: {first.shape} and {second.shape}")
    in_first, in_second = ~numpy.isnan(first), ~numpy.isnan(second)
    image = numpy.empty((*first.shape, 3))
    image[~in_first & ~in_second] = _WHITE
    image[in_first & ~in_second] = _BLUE
    image[~in_first & in_second] = _RED
    image[in_first & in_second] = _GREY
    return image
