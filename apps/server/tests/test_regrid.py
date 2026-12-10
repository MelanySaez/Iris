"""Native IRSA cutouts are shown on one common north-up grid per region."""

from __future__ import annotations

import math

import numpy as np
import pytest
from astropy.wcs import WCS

from app.schemas.jobs import JobRequest
from app.services import fits as fits_service
from app.services import jobs, temporal_jobs
from app.services.fits import DerivedCutout
from app.services.mosaics import PIXEL_SCALE_ARCSEC
from app.services.regrid import GRID_ID, regrid_to_region

RA, DEC, SIZE = 10.0, 10.0, 10.0
SIDE = math.ceil(SIZE * 60 / PIXEL_SCALE_ARCSEC)


def native_wcs(shape: tuple[int, int], rotation_deg: float, offset_px: float) -> WCS:
    """A detector-like TAN frame: rotated, slightly off-centre, ~6.15"/px."""
    ny, nx = shape
    scale = 6.15 / 3600
    theta = math.radians(rotation_deg)
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    wcs.wcs.crval = [RA, DEC]
    wcs.wcs.crpix = [(nx + 1) / 2 + offset_px, (ny + 1) / 2 - offset_px]
    wcs.wcs.cd = [
        [-scale * math.cos(theta), scale * math.sin(theta)],
        [scale * math.sin(theta), scale * math.cos(theta)],
    ]
    return wcs


def native_cutout(
    shape: tuple[int, int],
    rotation_deg: float,
    offset_px: float = 0.0,
    epoch: int = 0,
    source: str = "remote",
) -> DerivedCutout:
    ny, nx = shape
    wcs = native_wcs(shape, rotation_deg, offset_px)
    image = np.arange(ny * nx, dtype=np.float32).reshape(shape)
    flags = (np.arange(ny * nx, dtype=np.int32) % 7).reshape(shape)
    wavelength = np.linspace(0.75, 1.09, ny * nx, dtype=np.float32).reshape(shape)
    header = dict(wcs.to_header())
    return DerivedCutout(
        detector=1,
        epoch=epoch,
        obs_id=f"obs-{epoch}",
        date_iso=f"date-{epoch}",
        source=source,
        uri=f"https://example.invalid/frame-{epoch}?center={RA},{DEC}d",
        image=image,
        variance=image + 1,
        flags=flags,
        wavelength=wavelength,
        bandwidth=wavelength / 50,
        metadata={
            "wcs_header": header,
            "spatial_header": header,
            "shape": [ny, nx],
            "pixel_scale_arcsec": 6.15,
            "source": source,
        },
    )


def native_value_at(cutout: DerivedCutout, name: str, ra: float, dec: float):
    wcs = WCS(cutout.metadata["wcs_header"]).celestial
    x, y = wcs.world_to_pixel_values(ra, dec)
    ix, iy = int(np.floor(x + 0.5)), int(np.floor(y + 0.5))
    ny, nx = cutout.image.shape
    assert 0 <= ix < nx and 0 <= iy < ny, "probe point must fall inside the frame"
    return getattr(cutout, name)[iy, ix]


def test_cutouts_of_different_frames_share_one_north_up_grid():
    first = regrid_to_region(native_cutout((97, 101), 0.0), RA, DEC, SIZE)
    second = regrid_to_region(native_cutout((120, 88), 37.0, 3.5), RA, DEC, SIZE)

    for cutout in (first, second):
        for name in ("image", "variance", "flags", "wavelength", "bandwidth"):
            assert getattr(cutout, name).shape == (SIDE, SIDE)
        assert cutout.metadata["shape"] == [SIDE, SIDE]
        assert cutout.metadata["pixel_scale_arcsec"] == PIXEL_SCALE_ARCSEC
        assert cutout.metadata["grid"] == GRID_ID
        grid = WCS(cutout.metadata["wcs_header"]).celestial
        assert grid.wcs.crval[0] == pytest.approx(RA)
        assert grid.wcs.crval[1] == pytest.approx(DEC)
        # North up, east left: no rotation term in the grid.
        assert grid.pixel_scale_matrix[0, 1] == pytest.approx(0.0)
        assert grid.pixel_scale_matrix[1, 0] == pytest.approx(0.0)
        assert grid.pixel_scale_matrix[1, 1] > 0 > grid.pixel_scale_matrix[0, 0]


def test_every_grid_pixel_holds_an_original_native_sample():
    native = native_cutout((120, 88), 37.0, 3.5)
    cutout = regrid_to_region(native, RA, DEC, SIZE)
    grid = WCS(cutout.metadata["wcs_header"]).celestial

    mid = SIDE // 2
    for y, x in ((mid, mid), (mid - 25, mid + 20), (mid + 30, mid - 15)):
        ra, dec = grid.pixel_to_world_values(x, y)
        for name in ("image", "variance", "flags", "wavelength", "bandwidth"):
            assert getattr(cutout, name)[y, x] == native_value_at(native, name, ra, dec)
    assert cutout.flags.dtype == native.flags.dtype


def test_grid_pixels_outside_the_native_frame_are_empty():
    # A small frame covers only the centre of the region.
    cutout = regrid_to_region(native_cutout((20, 20), 15.0), RA, DEC, SIZE)

    assert np.isnan(cutout.image[0, 0])
    assert np.isnan(cutout.variance[0, 0])
    assert np.isnan(cutout.wavelength[0, 0])
    assert cutout.flags[0, 0] == 0
    assert np.isfinite(cutout.image[SIDE // 2, SIDE // 2])


def test_regridding_is_idempotent_and_skips_other_sources():
    cutout = regrid_to_region(native_cutout((97, 101), 20.0), RA, DEC, SIZE)
    assert regrid_to_region(cutout, RA, DEC, SIZE) is cutout

    for source in ("cube", "upload"):
        other = native_cutout((97, 101), 20.0, source=source)
        assert regrid_to_region(other, RA, DEC, SIZE) is other


def test_native_cutout_is_not_modified():
    native = native_cutout((97, 101), 20.0)
    image, metadata = native.image.copy(), dict(native.metadata)

    regrid_to_region(native, RA, DEC, SIZE)

    assert np.array_equal(native.image, image)
    assert native.metadata == metadata


def run_history_job(monkeypatch, tmp_path, cutouts):
    monkeypatch.delenv("SPHEREX_CALIBRATION_MANIFEST", raising=False)
    monkeypatch.setattr(jobs.job_manager.snapshots, "_directory", tmp_path)
    monkeypatch.setattr(temporal_jobs, "download_product", lambda *a: None)
    products = [
        {
            "id": c.obs_id,
            "obs_id": f"2025W18_2B_000{i + 1}_1",
            "uri": c.uri,
            "detector": 1,
            "date_mjd": float(i),
            "date_iso": c.date_iso,
            "source": "remote",
        }
        for i, c in enumerate(cutouts)
    ]
    by_uri = {c.uri: c for c in cutouts}
    monkeypatch.setattr(
        jobs, "get_or_extract_derived", lambda product, ra, dec, epoch: by_uri[product["uri"]]
    )
    monkeypatch.setattr(
        jobs, "resolve_region", lambda *a, **kw: {"coverage": "available", "products": products}
    )
    request = JobRequest(
        ra_deg=RA, dec_deg=DEC, size_arcmin=SIZE, channels=[0], mode="history"
    )
    job = jobs.JobState(id="regrid-proof", request=request)
    jobs.job_manager._run_job(job)
    assert job.status == "ready", job.error
    return job


def test_history_epochs_come_out_with_the_same_size(monkeypatch, tmp_path):
    cutouts = [
        native_cutout((97, 101), 0.0, epoch=0),
        native_cutout((120, 88), 37.0, 3.5, epoch=1),
        native_cutout((64, 70), -50.0, -2.0, epoch=2),
    ]
    job = run_history_job(monkeypatch, tmp_path, cutouts)

    image_frames = [f for f in job.frames if f["product"] == "image"]
    assert len(image_frames) == 3
    assert {(f["width"], f["height"]) for f in image_frames} == {(SIDE, SIDE)}
    assert {tuple(c["shape"]) for c in job.cutouts} == {(SIDE, SIDE)}
    assert {c["pixel_scale_arcsec"] for c in job.cutouts} == {PIXEL_SCALE_ARCSEC}


def test_cutout_reloaded_from_the_derived_cache_uses_the_same_grid(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(fits_service, "DERIVED_CACHE_DIR", tmp_path)
    native = native_cutout((120, 88), 37.0, 3.5)
    monkeypatch.setattr(
        jobs,
        "load_derived_cutout",
        lambda uri, detector, epoch: native if uri == native.uri else None,
    )
    request = JobRequest(ra_deg=RA, dec_deg=DEC, size_arcmin=SIZE, channels=[0])
    job = jobs.JobState(id="regrid-reload", request=request)
    job.cutouts = [{"detector": 1, "epoch": 0, "uri": native.uri}]

    cutout = jobs.resolve_cutout(job, 1, 0, 0)

    assert cutout is not None
    assert cutout.image.shape == (SIDE, SIDE)
    assert cutout.metadata["grid"] == GRID_ID


def test_oversized_cutout_fills_the_whole_grid_at_any_rotation():
    from app.core.config import CUTOUT_OVERSIZE

    side = math.ceil(SIZE * CUTOUT_OVERSIZE * 60 / 6.15)
    for rotation in (0.0, 23.0, 45.0, 71.0):
        cutout = regrid_to_region(native_cutout((side, side), rotation), RA, DEC, SIZE)
        assert np.isfinite(cutout.image).all(), rotation


def test_s3_cutouts_are_downloaded_large_enough_for_any_rotation(monkeypatch, tmp_path):
    from app.core.config import CUTOUT_OVERSIZE
    from app.services import spherex_provider

    monkeypatch.setattr(fits_service, "DERIVED_CACHE_DIR", tmp_path)
    sizes = []

    def download(product, ra, dec, size):
        sizes.append(size)
        return tmp_path / "unused.fits"

    native = native_cutout((10, 10), 0.0)
    monkeypatch.setattr(spherex_provider, "download_s3_cutout", download)
    monkeypatch.setattr(
        fits_service,
        "extract_cutout_fits",
        lambda path, ra, dec: (
            {
                n: getattr(native, n)
                for n in ("image", "variance", "flags", "wavelength", "bandwidth")
            },
            dict(native.metadata),
        ),
    )
    for size in (10, 150):
        product = {"uri": f"s3-cutout:{size}", "source": "s3", "size_arcmin": size}
        fits_service.get_or_extract_derived(product, RA, DEC)
    assert sizes == [pytest.approx(10 * CUTOUT_OVERSIZE), 180]
