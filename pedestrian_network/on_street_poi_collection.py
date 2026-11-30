"""On-street PoI Collection for the pedestrian volume street network."""
import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd

from centrality import CITY, CITY_DIR, find_latest_street_network
from src.utils.load_data import find_geo_packages, poi_key_value_df

BUFFER_DISTANCE_M = 40
MODEL_LAYER = "pedestrian_model_network"


def collect_on_street_pois(streets, pois):
    """Count each original POI once for every street corridor it intersects."""
    if streets.crs is None or pois.crs is None:
        raise ValueError("The street network and POIs must both declare a CRS.")
    if streets.empty or not streets.geometry.geom_type.isin(
        ["LineString", "MultiLineString"]
    ).all() or streets.geometry.is_empty.any():
        raise ValueError("The street network must contain nonempty line geometries.")

    metric_crs = streets.crs
    if not metric_crs.is_projected or any(
        axis.unit_conversion_factor != 1 for axis in metric_crs.axis_info[:2]
    ):
        metric_crs = streets.estimate_utm_crs()

    street_rows = pd.RangeIndex(len(streets), name="street_row")
    corridors = gpd.GeoDataFrame(
        {"street_row": street_rows},
        geometry=streets.to_crs(metric_crs).geometry.reset_index(drop=True).buffer(
            BUFFER_DISTANCE_M, cap_style=2
        ),
        crs=metric_crs,
    )
    categories = ["Gruppe", "Klasse"]
    poi_features = pois[[*categories, pois.geometry.name]].to_crs(metric_crs)
    matches = gpd.sjoin(
        poi_features.reset_index(drop=True), corridors, how="inner", predicate="intersects"
    )

    counts = {
        "on_street_poi_count": matches.groupby("street_row").size().reindex(
            street_rows, fill_value=0
        )
    }
    for category in categories:
        labels = poi_key_value_df[category].dropna().unique()
        labels = pd.Index(labels).union(pois[category].dropna().unique(), sort=False)
        by_category = matches.groupby(["street_row", category]).size()
        for label in labels:
            values = pd.Series(dtype="int64")
            if label in by_category.index.levels[1]:
                values = by_category.xs(label, level=category)
            counts[f"On-street PoI {category} {label}: Anzahl"] = values.reindex(
                street_rows, fill_value=0
            )

    output = streets.copy()
    for column, values in counts.items():
        output[column] = values.to_numpy()
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="1.0", help="Pedestrian model network version")
    parser.add_argument("--network", type=Path, help="Override the attributed network input")
    parser.add_argument("--pois", type=Path, help="Override the original POI GeoPackage")
    parser.add_argument("--output", type=Path, help="Override the output GeoPackage")
    args = parser.parse_args()

    model_path = CITY_DIR / "model" / f"pedestrian_model_network_{CITY}_v{args.version}.gpkg"
    if args.network is not None:
        network_path = args.network
    elif model_path.is_file():
        network_path = model_path
    else:
        network_path = find_latest_street_network()

    poi_path = args.pois
    if poi_path is None:
        packages = find_geo_packages(output_folder=CITY_DIR.parent)
        if "pois" not in packages:
            raise FileNotFoundError(f"No original POI GeoPackage in {CITY_DIR / 'draft'}.")
        poi_path = Path(packages["pois"])

    output_path = args.output or network_path.with_name(f"{network_path.stem}_on_street_pois.gpkg")
    if output_path.resolve() in {network_path.resolve(), poi_path.resolve()}:
        parser.error("The output must be separate from both input GeoPackages.")

    layer = MODEL_LAYER if network_path.name.startswith("pedestrian_model_network_") else None
    streets = gpd.read_file(network_path, layer=layer)
    result = collect_on_street_pois(streets, gpd.read_file(poi_path))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.to_file(output_path, layer=MODEL_LAYER, driver="GPKG", index=False)
    print(f"Street network: {network_path}")
    print(f"Original POIs: {poi_path}")
    print(f"Wrote {len(result):,} segments to {output_path}")


if __name__ == "__main__":
    main()
