"""Airport weather stations across the Indo-Gangetic Plain (IGP) and its fringe.

IDs are NOAA ISD USAF+WBAN identifiers; metadata from NOAA isd-history.csv
(s3://noaa-isd-pds/isd-history.csv).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Station:
    isd_id: str
    icao: str
    name: str
    lat: float
    lon: float
    elev_m: float


STATIONS: tuple[Station, ...] = (
    Station("42071099999", "VIAR", "Amritsar", 31.710, 74.797, 230.4),
    Station("42705299999", "VICG", "Chandigarh", 30.673, 76.789, 308.5),
    Station("42181099999", "VIDP", "Delhi (IGI Airport)", 28.567, 77.103, 236.8),
    Station("42182099999", "VIDD", "Delhi (Safdarjung)", 28.585, 77.206, 214.9),
    Station("42260099999", "VIAG", "Agra", 27.156, 77.961, 167.9),
    Station("42348099999", "VIJP", "Jaipur", 26.824, 75.812, 385.0),
    Station("42361099999", "VIGR", "Gwalior", 26.293, 78.228, 188.1),
    Station("42452099999", "VIKO", "Kota", 25.160, 75.846, 273.1),
    Station("42369099999", "VILK", "Lucknow", 26.761, 80.889, 125.0),
    Station("42379099999", "VEGK", "Gorakhpur", 26.740, 83.450, 78.9),
    Station("42479099999", "VEBN", "Varanasi", 25.450, 82.867, 81.1),
    Station("42492099999", "VEPT", "Patna", 25.591, 85.088, 51.8),
    Station("42591099999", "VEGY", "Gaya", 24.744, 84.951, 115.8),
    Station("42398099999", "VEBD", "Bagdogra", 26.681, 88.329, 125.6),
    Station("42809099999", "VECC", "Kolkata", 22.655, 88.447, 4.9),
)

BY_ID = {s.isd_id: s for s in STATIONS}
BY_ICAO = {s.icao: s for s in STATIONS}
