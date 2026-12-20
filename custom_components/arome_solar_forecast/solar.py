"""Sun position, clear sky and plane-of-array irradiance, with numpy only.

Enough accuracy for hourly PV modelling: NOAA solar position (about 0.01 deg),
Haurwitz clear-sky GHI, and Hay-Davies transposition split into the direct
beam and the diffuse part on the panel plane. Validated against pvlib in
tests/test_solar.py.
"""

from __future__ import annotations

import numpy as np

DEG = np.pi / 180


def _julian_century(ts: np.ndarray) -> np.ndarray:
    """ts: POSIX seconds (UTC)."""
    return (ts / 86400.0 + 2440587.5 - 2451545.0) / 36525.0


def solar_position(ts: np.ndarray, latitude: float, longitude: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Zenith (deg), azimuth (deg, from north clockwise) and extraterrestrial DNI (W/m2)."""
    ts = np.asarray(ts, dtype=float)
    t = _julian_century(ts)
    l0 = np.mod(280.46646 + t * (36000.76983 + t * 0.0003032), 360)
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    e = 0.016708634 - t * (0.000042037 + 1.267e-7 * t)
    c = (np.sin(m * DEG) * (1.914602 - t * (0.004817 + 0.000014 * t)) + np.sin(2 * m * DEG) * (0.019993 - 0.000101 * t)
         + np.sin(3 * m * DEG) * 0.000289)
    true_long = l0 + c
    omega = 125.04 - 1934.136 * t
    app_long = true_long - 0.00569 - 0.00478 * np.sin(omega * DEG)
    eps0 = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
    eps = eps0 + 0.00256 * np.cos(omega * DEG)
    decl = np.arcsin(np.sin(eps * DEG) * np.sin(app_long * DEG))
    y = np.tan(eps * DEG / 2) ** 2
    eq_time = 4 / DEG * (y * np.sin(2 * l0 * DEG) - 2 * e * np.sin(m * DEG) + 4 * e * y * np.sin(m * DEG) * np.cos(2 * l0 * DEG)
                         - 0.5 * y * y * np.sin(4 * l0 * DEG) - 1.25 * e * e * np.sin(2 * m * DEG))
    minutes = np.mod(ts / 60.0, 1440)
    true_solar = np.mod(minutes + eq_time + 4 * longitude, 1440)
    hour_angle = np.where(true_solar / 4 < 0, true_solar / 4 + 180, true_solar / 4 - 180)
    lat = latitude * DEG
    cos_z = np.sin(lat) * np.sin(decl) + np.cos(lat) * np.cos(decl) * np.cos(hour_angle * DEG)
    zenith = np.arccos(np.clip(cos_z, -1, 1))
    az = np.arccos(np.clip((np.sin(lat) * np.cos(zenith) - np.sin(decl)) / (np.cos(lat) * np.sin(zenith) + 1e-12), -1, 1)) / DEG
    azimuth = np.where(hour_angle > 0, np.mod(az + 180, 360), np.mod(540 - az, 360))
    day_angle = 2 * np.pi * (np.mod(ts / 86400.0, 365.25)) / 365.25
    dni_extra = 1361 * (1.00011 + 0.034221 * np.cos(day_angle) + 0.00128 * np.sin(day_angle)
                        + 0.000719 * np.cos(2 * day_angle) + 0.000077 * np.sin(2 * day_angle))
    return zenith / DEG, azimuth, dni_extra


def clear_sky_ghi(zenith: np.ndarray) -> np.ndarray:
    """Haurwitz clear-sky global horizontal irradiance (W/m2)."""
    cz = np.cos(np.asarray(zenith) * DEG)
    return np.where(cz > 0, 1098 * cz * np.exp(-0.057 / np.maximum(cz, 1e-3)), 0.0)


def plane_of_array(ghi: np.ndarray, dni: np.ndarray, dhi: np.ndarray, zenith: np.ndarray, azimuth: np.ndarray,
                   dni_extra: np.ndarray, tilt: float, surface_azimuth: float, albedo: float = 0.2) -> tuple[np.ndarray, np.ndarray]:
    """Hay-Davies transposition. Returns (direct beam, diffuse sky + ground) on the panel plane (W/m2).

    surface_azimuth uses the compass convention (180 = south).
    """
    ghi, dni, dhi = (np.nan_to_num(np.asarray(x, dtype=float)) for x in (ghi, dni, dhi))
    z, a = np.asarray(zenith) * DEG, np.asarray(azimuth) * DEG
    t, sa = tilt * DEG, surface_azimuth * DEG
    cos_aoi = np.cos(z) * np.cos(t) + np.sin(z) * np.sin(t) * np.cos(a - sa)
    up = np.cos(z) > 0
    beam = np.where(up, np.maximum(dni * cos_aoi, 0), 0.0)
    ai = np.where(up, dni / np.maximum(dni_extra, 1), 0.0)
    rb = np.where(up, np.maximum(cos_aoi, 0) / np.maximum(np.cos(z), 0.01745), 0.0)
    sky = dhi * (ai * rb + (1 - ai) * (1 + np.cos(t)) / 2)
    ground = ghi * albedo * (1 - np.cos(t)) / 2
    return beam, np.maximum(sky + ground, 0)
