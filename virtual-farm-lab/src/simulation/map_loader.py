from __future__ import annotations
import csv
import io
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Dict, Optional


MAP_CSV_COLUMNS: List[str] = [
    "zone_id",
    "zone_name",
    "row",
    "col",
    "crop_type",
    "soil_type",
    "area_m2",
    "elevation_m",
    "slope_deg",
    "initial_moisture_pct",
    "initial_ph",
    "initial_ec_ds_m",
    "initial_n_mg_kg",
    "initial_p_mg_kg",
    "initial_k_mg_kg",
    "shade_pct",
    "rain_cover_pct",
    "mulch_active",
    "windbreak_active",
    "irrigation_method",
]


MAP_CSV_SCHEMA_SPEC: List[Dict[str, str]] = [
    {"column": "zone_id", "type": "string", "range": "Unique ID (e.g. Z-01)", "description": "Unique identifier for the farm plot/zone"},
    {"column": "zone_name", "type": "string", "range": "Text label", "description": "Human-readable name displayed on map and charts"},
    {"column": "row", "type": "int", "range": "0 .. N-1", "description": "Zero-indexed grid row coordinate (North to South)"},
    {"column": "col", "type": "int", "range": "0 .. M-1", "description": "Zero-indexed grid column coordinate (West to East)"},
    {"column": "crop_type", "type": "string", "range": "Tomato, Lettuce, Strawberry, Coffee, BellPepper, Cucumber, RicePaddy, Melon, Herbs", "description": "Planted crop determining Kc, GDD, VPD, and NPK uptake"},
    {"column": "soil_type", "type": "string", "range": "loam, sandy_loam, clay_loam, silt_loam, peat", "description": "Soil texture governing field capacity, wilting point, and drainage"},
    {"column": "area_m2", "type": "float", "range": "10.0 .. 10000.0", "description": "Plot surface area in square meters"},
    {"column": "elevation_m", "type": "float", "range": "0.0 .. 2500.0", "description": "Topographic elevation in meters (drives downhill surface runoff)"},
    {"column": "slope_deg", "type": "float", "range": "0.0 .. 45.0", "description": "Terrain slope angle in degrees"},
    {"column": "initial_moisture_pct", "type": "float", "range": "5.0 .. 68.0", "description": "Initial volumetric soil water content (%)"},
    {"column": "initial_ph", "type": "float", "range": "4.0 .. 8.5", "description": "Initial soil pH level"},
    {"column": "initial_ec_ds_m", "type": "float", "range": "0.2 .. 6.0", "description": "Initial electrical conductivity / salinity (dS/m)"},
    {"column": "initial_n_mg_kg", "type": "float", "range": "10.0 .. 300.0", "description": "Initial soil Nitrogen concentration (mg/kg)"},
    {"column": "initial_p_mg_kg", "type": "float", "range": "5.0 .. 200.0", "description": "Initial soil Phosphorus concentration (mg/kg)"},
    {"column": "initial_k_mg_kg", "type": "float", "range": "10.0 .. 300.0", "description": "Initial soil Potassium concentration (mg/kg)"},
    {"column": "shade_pct", "type": "float", "range": "0.0 .. 90.0", "description": "Initial overhead shade net coverage (%)"},
    {"column": "rain_cover_pct", "type": "float", "range": "0.0 .. 100.0", "description": "Initial retractable rain shelter / greenhouse roof coverage (%)"},
    {"column": "mulch_active", "type": "int/bool", "range": "0 or 1", "description": "Whether surface mulch film/straw is applied (reduces soil evaporation)"},
    {"column": "windbreak_active", "type": "int/bool", "range": "0 or 1", "description": "Whether perimeter windbreak netting is active"},
    {"column": "irrigation_method", "type": "string", "range": "drip, sprinkler, mist, flood, flushing", "description": "Installed irrigation delivery mechanism"},
]


@dataclass
class ZoneSpec:
    zone_id: str = "Z-01"
    zone_name: str = "Zone 01"
    row: int = 0
    col: int = 0
    crop_type: str = "Tomato"
    soil_type: str = "loam"
    area_m2: float = 100.0
    elevation_m: float = 10.0
    slope_deg: float = 2.0
    initial_moisture_pct: float = 32.0
    initial_ph: float = 6.3
    initial_ec_ds_m: float = 1.2
    initial_n_mg_kg: float = 85.0
    initial_p_mg_kg: float = 45.0
    initial_k_mg_kg: float = 70.0
    shade_pct: float = 20.0
    rain_cover_pct: float = 0.0
    mulch_active: bool = True
    windbreak_active: bool = False
    irrigation_method: str = "drip"

    def to_dict(self) -> dict:
        return asdict(self)


def _parse_bool(val: str | int | bool) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    return s in ("1", "true", "yes", "y", "on")


def parse_map_csv_text(csv_text: str) -> tuple[List[ZoneSpec], List[str]]:
    errors: List[str] = []
    zones: List[ZoneSpec] = []
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        return [], ["CSV file is empty or missing header row."]

    missing_cols = [c for c in ("zone_id", "row", "col", "crop_type", "soil_type") if c not in reader.fieldnames]
    if missing_cols:
        return [], [f"Missing required CSV columns: {', '.join(missing_cols)}"]

    seen_ids = set()
    for idx, row in enumerate(reader, start=2):
        try:
            zid = str(row.get("zone_id", f"Z-{idx-1:02d}")).strip()
            if not zid:
                zid = f"Z-{idx-1:02d}"
            if zid in seen_ids:
                errors.append(f"Row {idx}: Duplicate zone_id '{zid}', auto-renamed to '{zid}-{idx}'.")
                zid = f"{zid}-{idx}"
            seen_ids.add(zid)

            r_idx = max(0, int(float(row.get("row", 0))))
            c_idx = max(0, int(float(row.get("col", 0))))
            zname = str(row.get("zone_name", f"Plot {zid}")).strip() or f"Plot {zid}"
            crop = str(row.get("crop_type", "Tomato")).strip() or "Tomato"
            soil = str(row.get("soil_type", "loam")).strip().lower() or "loam"
            area = max(5.0, float(row.get("area_m2", 100.0)))
            elev = float(row.get("elevation_m", 10.0))
            slope = max(0.0, min(45.0, float(row.get("slope_deg", 2.0))))
            moist = max(3.0, min(68.0, float(row.get("initial_moisture_pct", 32.0))))
            ph = max(3.8, min(9.0, float(row.get("initial_ph", 6.3))))
            ec = max(0.1, min(10.0, float(row.get("initial_ec_ds_m", 1.2))))
            n_val = max(5.0, min(450.0, float(row.get("initial_n_mg_kg", 85.0))))
            p_val = max(3.0, min(280.0, float(row.get("initial_p_mg_kg", 45.0))))
            k_val = max(5.0, min(450.0, float(row.get("initial_k_mg_kg", 70.0))))
            shade = max(0.0, min(95.0, float(row.get("shade_pct", 20.0))))
            rain_cov = max(0.0, min(100.0, float(row.get("rain_cover_pct", 0.0))))
            mulch = _parse_bool(row.get("mulch_active", "1"))
            windbreak = _parse_bool(row.get("windbreak_active", "0"))
            irr_method = str(row.get("irrigation_method", "drip")).strip().lower() or "drip"

            zones.append(
                ZoneSpec(
                    zone_id=zid,
                    zone_name=zname,
                    row=r_idx,
                    col=c_idx,
                    crop_type=crop,
                    soil_type=soil,
                    area_m2=area,
                    elevation_m=elev,
                    slope_deg=slope,
                    initial_moisture_pct=moist,
                    initial_ph=ph,
                    initial_ec_ds_m=ec,
                    initial_n_mg_kg=n_val,
                    initial_p_mg_kg=p_val,
                    initial_k_mg_kg=k_val,
                    shade_pct=shade,
                    rain_cover_pct=rain_cov,
                    mulch_active=mulch,
                    windbreak_active=windbreak,
                    irrigation_method=irr_method,
                )
            )
        except Exception as exc:
            errors.append(f"Row {idx} parse error: {exc}")

    if not zones:
        errors.append("No valid zone rows found in CSV.")
    return zones, errors


def load_map_from_csv(csv_path: str | Path) -> List[ZoneSpec]:
    path = Path(csv_path)
    if not path.exists():
        return generate_default_zones()
    text = path.read_text(encoding="utf-8")
    zones, _ = parse_map_csv_text(text)
    return zones if zones else generate_default_zones()


def export_zones_to_csv_text(zones: List[ZoneSpec]) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=MAP_CSV_COLUMNS)
    writer.writeheader()
    for z in zones:
        d = z.to_dict()
        d["mulch_active"] = 1 if z.mulch_active else 0
        d["windbreak_active"] = 1 if z.windbreak_active else 0
        writer.writerow({k: d[k] for k in MAP_CSV_COLUMNS})
    return output.getvalue()


def generate_default_zones() -> List[ZoneSpec]:
    return [
        ZoneSpec("Z-01", "North Ridge Coffee", 0, 0, "Coffee", "loam", 120.0, 14.5, 6.0, 29.5, 6.0, 1.1, 104.0, 42.0, 68.0, 20.0, 0.0, True, True, "drip"),
        ZoneSpec("Z-02", "Upper Terrace Tomato", 0, 1, "Tomato", "loam", 100.0, 13.8, 4.5, 31.0, 6.4, 1.3, 108.0, 48.0, 75.0, 30.0, 0.0, True, False, "drip"),
        ZoneSpec("Z-03", "Northeast Bell Pepper", 0, 2, "BellPepper", "sandy_loam", 100.0, 13.2, 4.0, 26.5, 6.3, 1.2, 102.0, 44.0, 70.0, 25.0, 0.0, True, True, "drip"),
        ZoneSpec("Z-04", "West Canopy Strawberry", 1, 0, "Strawberry", "peat", 80.0, 11.0, 3.0, 36.0, 6.1, 1.0, 98.0, 52.0, 80.0, 45.0, 80.0, True, False, "drip"),
        ZoneSpec("Z-05", "Central Smart Lettuce", 1, 1, "Lettuce", "silt_loam", 90.0, 10.5, 2.0, 34.0, 6.5, 1.1, 112.0, 45.0, 65.0, 40.0, 50.0, False, False, "sprinkler"),
        ZoneSpec("Z-06", "East Trellis Cucumber", 1, 2, "Cucumber", "loam", 110.0, 10.0, 2.5, 33.5, 6.2, 1.4, 106.0, 50.0, 78.0, 30.0, 0.0, True, False, "drip"),
        ZoneSpec("Z-07", "Southwest Sweet Melon", 2, 0, "Melon", "sandy_loam", 120.0, 8.5, 1.5, 27.0, 6.4, 1.3, 100.0, 46.0, 85.0, 15.0, 0.0, True, False, "drip"),
        ZoneSpec("Z-08", "South Culinary Herbs", 2, 1, "Herbs", "loam", 75.0, 8.2, 1.2, 30.0, 6.3, 1.0, 96.0, 38.0, 60.0, 35.0, 0.0, False, False, "mist"),
        ZoneSpec("Z-09", "Lowland Basin Rice Paddy", 2, 2, "RicePaddy", "clay_loam", 150.0, 7.0, 0.5, 46.0, 6.1, 1.2, 118.0, 54.0, 72.0, 0.0, 0.0, False, False, "flood"),
    ]


def generate_custom_grid_map(
    rows: int = 3,
    cols: int = 3,
    default_crop: str = "Tomato",
    default_soil: str = "loam",
    top_elevation_m: float = 15.0,
    elevation_drop_per_row: float = 2.5,
    base_moisture_pct: float = 32.0,
    base_shade_pct: float = 20.0,
    area_m2: float = 100.0,
    slope_deg: float | None = None,
) -> List[ZoneSpec]:
    crops_cycle = ["Tomato", "Lettuce", "Strawberry", "Coffee", "BellPepper", "Cucumber", "Melon", "Herbs", "RicePaddy"]
    soils_cycle = ["loam", "silt_loam", "sandy_loam", "clay_loam", "peat"]
    specs: List[ZoneSpec] = []
    idx = 1
    for r in range(max(1, rows)):
        for c in range(max(1, cols)):
            crop = crops_cycle[(idx - 1) % len(crops_cycle)] if default_crop == "Diverse" else default_crop
            soil = soils_cycle[(idx - 1) % len(soils_cycle)] if default_soil == "diverse" else default_soil
            if crop == "RicePaddy" and default_soil == "diverse":
                soil = "clay_loam"
            zone_moist = 45.0 if (crop == "RicePaddy" and base_moisture_pct >= 28.0) else base_moisture_pct
            elev = round(max(1.0, top_elevation_m - r * elevation_drop_per_row - c * 0.4), 1)
            slope = round(float(slope_deg), 1) if slope_deg is not None else round(max(0.5, elevation_drop_per_row * 1.4), 1)
            specs.append(
                ZoneSpec(
                    zone_id=f"Z-{idx:02d}",
                    zone_name=f"Sector R{r+1}C{c+1} · {crop}",
                    row=r,
                    col=c,
                    crop_type=crop,
                    soil_type=soil,
                    area_m2=float(area_m2),
                    elevation_m=elev,
                    slope_deg=slope,
                    initial_moisture_pct=zone_moist,
                    initial_ph=6.3,
                    initial_ec_ds_m=1.2,
                    initial_n_mg_kg=106.0,
                    initial_p_mg_kg=45.0,
                    initial_k_mg_kg=70.0,
                    shade_pct=base_shade_pct,
                    rain_cover_pct=0.0,
                    mulch_active=(r % 2 == 0),
                    windbreak_active=(r == 0),
                    irrigation_method="drip",
                )
            )
            idx += 1
    return specs
