"""Common display grid for native SPHEREx Level 2 cutouts.

IRSA cuts each Level 2 image on its own detector grid, so cutouts of the same
region come out rotated differently and with slightly different shapes. A job
resamples them onto the region's north-up TAN grid (``target_wcs``, the grid
mosaics also use) so every epoch has the same size, orientation and scale.

Each grid pixel takes its nearest native pixel: values are never interpolated,
so image, variance, flags and the per-pixel wavelength map stay original
detector samples. Grid pixels outside the native frame are empty (NaN, flags 0).
The derived disk cache keeps the native arrays; calibrated mosaics read those.
"""

from __future__ import annotations

import dataclasses

import numpy as np
from astropy.wcs import WCS

from app.services.fits import DerivedCutout
from app.services.mosaics import PIXEL_SCALE_ARCSEC, target_wcs

GRID_ID = "common_tan_nearest_v1"
# Native Level 2 cutouts. Cube tiles and uploads already have their own grid.
REGRIDDED_SOURCES = ("remote", "s3")


def needs_region_grid(cutout: DerivedCutout) -> bool:
    """Whether ``cutout`` is a native Level 2 cutout not yet on the common grid."""
    metadata = cutout.metadata
    return (
        cutout.source in REGRIDDED_SOURCES
        and metadata.get("grid") != GRID_ID
        and not metadata.get("calibrated")
        and metadata.get("channel") is None
        and bool(metadata.get("wcs_header"))
    )


def regrid_to_region(
    cutout: DerivedCutout, ra_deg: float, dec_deg: float, size_arcmin: float
) -> DerivedCutout:
    """Return ``cutout`` resampled onto the region's common grid.

    Cutouts that are not native Level 2 cutouts, or are already on the grid,
    are returned unchanged. The input cutout is never modified.
    """
    if not needs_region_grid(cutout):
        return cutout

    native = WCS(cutout.metadata["wcs_header"]).celestial
    grid, side = target_wcs(ra_deg, dec_deg, size_arcmin)
    ny, nx = cutout.image.shape

    yy, xx = np.mgrid[0:side, 0:side]
    ra, dec = grid.pixel_to_world_values(xx, yy)
    sx, sy = native.world_to_pixel_values(ra, dec)
    inside = (
        np.isfinite(sx)
        & np.isfinite(sy)
        & (sx >= -0.5)
        & (sy >= -0.5)
        & (sx < nx - 0.5)
        & (sy < ny - 0.5)
    )
    ix = np.clip(np.floor(np.nan_to_num(sx) + 0.5), 0, nx - 1).astype(int)[inside]
    iy = np.clip(np.floor(np.nan_to_num(sy) + 0.5), 0, ny - 1).astype(int)[inside]

    def sample(values: np.ndarray, empty: float | int) -> np.ndarray:
        out = np.full((side, side), empty, dtype=values.dtype)
        out[inside] = values[iy, ix]
        return out

    header = dict(grid.to_header())
    corners_ra, corners_dec = grid.pixel_to_world_values(
        [0, side, side, 0], [0, 0, side, side]
    )
    metadata = {
        **cutout.metadata,
        "wcs_header": header,
        "spatial_header": header,
        "shape": [side, side],
        "pixel_scale_arcsec": PIXEL_SCALE_ARCSEC,
        "footprint": {
            "center": [float(ra_deg), float(dec_deg)],
            "corners": [[float(r), float(d)] for r, d in zip(corners_ra, corners_dec)],
        },
        "grid": GRID_ID,
        "native_shape": [int(ny), int(nx)],
        "native_wcs_header": cutout.metadata["wcs_header"],
    }
    return dataclasses.replace(
        cutout,
        image=sample(cutout.image, np.nan),
        variance=sample(cutout.variance, np.nan),
        flags=sample(cutout.flags, 0),
        wavelength=sample(cutout.wavelength, np.nan),
        bandwidth=sample(cutout.bandwidth, np.nan),
        metadata=metadata,
    )
