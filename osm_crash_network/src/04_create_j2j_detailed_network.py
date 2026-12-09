from pathlib import Path

import geopandas as gpd

from osm_tags import NODE_TAGS, WAY_TAGS, encode_tags, merge_tags
import pandas as pd
import networkx as nx # creates graph components
from shapely.ops import unary_union, linemerge # merge line geometries

# ============================================================
# 04_create_j2j_detailed_network.py
#
# Level 3A: J2J-Detailed Network
#
# Component-based logic:
# 1. Load Level 1 segment_nodes.
# 2. Load Level 2 relevant_road_edges and junction_areas.
# 3. Contract nodes inside junction areas into JUNCTION_x supernodes.
# 4. Remove edges fully inside one junction area.
# 5. Build connected components from non-junction edges.
# 6. Add boundary edges back to each component.
# 7. Merge component edges into Level 3A edges.
#
# Outputs:
# - Level 3A: j2j_detailed_network
# - Level 3A: problem_edges
# ============================================================

CITY = "Dresden"

DATA_ROOT = Path(
    r"Z:\_Public\Promotionen\Golpayegani\Paper3\03_Network\GIS_Data"
)

CITY_DIR = DATA_ROOT / CITY
PROCESSED_DIR = CITY_DIR / "processed"
OUTPUT_DIR = CITY_DIR / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

SEGMENT_GPKG = PROCESSED_DIR / f"{CITY.lower()}_segment_network.gpkg"
INTERSECTION_GPKG = PROCESSED_DIR / f"{CITY.lower()}_junction_areas.gpkg"

OUTPUT_GPKG = PROCESSED_DIR / f"{CITY.lower()}_j2j_detailed_network.gpkg"
MAPPING_CSV = OUTPUT_DIR / f"{CITY.lower()}_j2j_detailed_mapping.csv"

SEGMENT_NODES_LAYER = "segment_nodes"
RELEVANT_EDGES_LAYER = "relevant_road_edges"
JUNCTION_AREAS_LAYER = "junction_areas"


def normalize_osm_values(value):
    if isinstance(value, (list, tuple, set)):
        return [item for part in value for item in normalize_osm_values(part)]

    if pd.isna(value):
        return []

    value = str(value).strip()

    value = (
        value.replace("[", "")
             .replace("]", "")
             .replace("'", "")
             .replace('"', "")
    )

    value = value.replace(";", ",")

    return [v.strip() for v in value.split(",") if v.strip()]

# This collects unique values and joins them with ;. for fields like highway_values, maxspeed_values, sidewalk_values, cycleway_values
def unique_join(values):
    clean_values = []

    for value in values:
        clean_values.extend(normalize_osm_values(value))

    return ";".join(sorted(set(clean_values)))

# It takes several small road geometries and turns them into one merged geometry.
def merge_lines(geometries):
    geoms = [g for g in geometries if g is not None and not g.is_empty]

    if not geoms:
        return None

    if len(geoms) == 1:
        return geoms[0]

    merged = unary_union(geoms)

    if merged.geom_type == "LineString":
        return merged

    return linemerge(merged)

def to_numeric_clean(value):
    try:
        return float(str(value).replace(",", ".").strip())
    except Exception:
        return None


def length_weighted_mean(values, lengths):
    weighted_sum = 0
    total_length = 0

    for value, length in zip(values, lengths):
        numeric_value = to_numeric_clean(value)

        if numeric_value is None or pd.isna(length):
            continue

        weighted_sum += numeric_value * length
        total_length += length

    if total_length == 0:
        return None

    return weighted_sum / total_length

def length_fraction_with_facility(values, lengths, positive_values):
    facility_length = 0
    total_length = 0

    positive_values = {v.lower() for v in positive_values}

    for value, length in zip(values, lengths):
        if pd.isna(length):
            continue

        total_length += length

        value_clean = str(value).lower().strip()

        if value_clean in positive_values:
            facility_length += length

    if total_length == 0:
        return None

    return facility_length / total_length

# This checks whether a node is a junction supernode according to a naming convention.
def is_junction_node(node):
    return str(node).startswith("JUNCTION_")

# This creates one output row for one merged Level 3A edge.
def build_output_row(j2j_id, group, edge_type, start_junction_id, end_junction_id):
    geometry = merge_lines(group.geometry)

    if geometry is None or geometry.is_empty:
        return None

    row = {
        "j2j_id": j2j_id,
        # Original OSM way IDs are provenance, not additional crash assignments.
        "osmid": unique_join(group["osmid"]),
        NODE_TAGS: encode_tags(merge_tags(group[NODE_TAGS])),
        WAY_TAGS: encode_tags(merge_tags(group[WAY_TAGS])),
        "edge_type": edge_type,
        "start_junction_id": start_junction_id,
        "end_junction_id": end_junction_id,
        "n_source_edges": len(group),
        "source_edge_ids": unique_join(group["source_edge_id"]),
        "length_m": group.geometry.length.sum(),
        "geometry": geometry,
    }

    for col in [
        "name",
        "highway",
        "oneway",
        "maxspeed",
        "lanes",
        "sidewalk",
        "sidewalk:left",
        "sidewalk:right",
        "cycleway",
        "cycleway:left",
        "cycleway:right",
        "surface",
        "lit",
        "bridge",
        "tunnel",
        "parking:lane",
        "parking:lane:left",
        "parking:lane:right",
        "parking:lane:both",
        "busway",
        "busway:left",
        "busway:right",
        "turn:lanes",
        "turn:lanes:forward",
        "turn:lanes:backward",
    ]:
        if col in group.columns:
            row[f"{col}_values"] = unique_join(group[col])

    # ------------------------------------------------------------
    # Length-weighted average edge width
    # ------------------------------------------------------------
    if "edge_width" in group.columns:

        numeric_widths = pd.to_numeric(
            group["edge_width"],
            errors="coerce",
        )

        row["edge_width_weighted_mean"] = length_weighted_mean(
            numeric_widths,
            group.geometry.length,
        )

        row["edge_width_min"] = numeric_widths.min()

        row["edge_width_max"] = numeric_widths.max()

    else:

        row["edge_width_weighted_mean"] = None
        row["edge_width_min"] = None
        row["edge_width_max"] = None

    # Length fraction with sidewalk
    if "sidewalk" in group.columns:
        row["sidewalk_length_fraction"] = length_fraction_with_facility(
            group["sidewalk"],
            group.geometry.length,
            positive_values=["yes", "both", "left", "right", "separate"],
        )
    else:
        row["sidewalk_length_fraction"] = None


    # Length fraction with cycleway
    cycleway_cols = [
        col for col in ["cycleway", "cycleway:left", "cycleway:right"]
        if col in group.columns
    ]

    if cycleway_cols:
        cycleway_positive = ["yes", "lane", "track", "opposite", "opposite_lane", "opposite_track", "share_busway", "shared_lane", "separate"]

        cycleway_any = group[cycleway_cols].apply(
            lambda row_values: any(
                str(v).lower().strip() in cycleway_positive
                for v in row_values
            ),
            axis=1,
        )

        row["cycleway_length_fraction"] = (
            group.geometry.length[cycleway_any].sum()
            / group.geometry.length.sum()
            if group.geometry.length.sum() > 0
            else None
        )
    else:
        row["cycleway_length_fraction"] = None


    if "lit" in group.columns:
        row["lit_length_fraction"] = length_fraction_with_facility(
            group["lit"],
            group.geometry.length,
            positive_values=["yes", "automatic", "limited", "24/7"],
        )
    else:
        row["lit_length_fraction"] = None

    # ------------------------------------------------------------
    # Length fraction on bridges
    # ------------------------------------------------------------
    if "bridge" in group.columns:
        row["bridge_length_fraction"] = length_fraction_with_facility(
            group["bridge"],
            group.geometry.length,
            positive_values=["yes", "viaduct", "movable", "aqueduct"],
        )
    else:
        row["bridge_length_fraction"] = None

    # ------------------------------------------------------------
    # Length fraction in tunnels
    # ------------------------------------------------------------
    if "tunnel" in group.columns:
        row["tunnel_length_fraction"] = length_fraction_with_facility(
            group["tunnel"],
            group.geometry.length,
            positive_values=[
                "yes",
                "building_passage",
                "culvert",
                "avalanche_protector",
            ],
        )
    else:
        row["tunnel_length_fraction"] = None
    # Add parking-lane fraction inside
    parking_cols = [
        col for col in [
            "parking:lane",
            "parking:lane:left",
            "parking:lane:right",
            "parking:lane:both",
        ]
        if col in group.columns
    ]

    if parking_cols:
        parking_positive = [
            "yes",
            "parallel",
            "diagonal",
            "perpendicular",
            "marked",
        ]

        parking_any = group[parking_cols].apply(
            lambda row_values: any(
                str(v).lower().strip() in parking_positive
                for v in row_values
            ),
            axis=1,
        )

        row["parking_lane_length_fraction"] = (
            group.geometry.length[parking_any].sum()
            / group.geometry.length.sum()
            if group.geometry.length.sum() > 0
            else None
        )
    else:
        row["parking_lane_length_fraction"] = None

    # Add busway fraction
    busway_cols = [
        col for col in ["busway", "busway:left", "busway:right"]
        if col in group.columns
    ]

    if busway_cols:
        busway_positive = [
            "lane",
            "opposite_lane",
            "designated",
            "yes",
        ]

        busway_any = group[busway_cols].apply(
            lambda row_values: any(
                str(v).lower().strip() in busway_positive
                for v in row_values
            ),
            axis=1,
        )

        row["busway_length_fraction"] = (
            group.geometry.length[busway_any].sum()
            / group.geometry.length.sum()
            if group.geometry.length.sum() > 0
            else None
        )
    else:
        row["busway_length_fraction"] = None

    # Add turn-lanes fraction
    turn_lane_cols = [
        col for col in [
            "turn:lanes",
            "turn:lanes:forward",
            "turn:lanes:backward",
        ]
        if col in group.columns
    ]

    if turn_lane_cols:
        turn_lanes_any = group[turn_lane_cols].apply(
            lambda row_values: any(
                str(v).lower().strip() not in ["", "nan", "none", "no"]
                for v in row_values
            ),
            axis=1,
        )

        row["turn_lanes_length_fraction"] = (
            group.geometry.length[turn_lanes_any].sum()
            / group.geometry.length.sum()
            if group.geometry.length.sum() > 0
            else None
        )
    else:
        row["turn_lanes_length_fraction"] = None


    row["has_sidewalk"] = (
        row["sidewalk_length_fraction"] is not None
        and row["sidewalk_length_fraction"] > 0
    )

    row["has_cycleway"] = (
        row["cycleway_length_fraction"] is not None
        and row["cycleway_length_fraction"] > 0
    )

    return row

print("=" * 60)
print("Creating Level 3A: J2J-Detailed Network")
print("=" * 60)



# Load inputs
nodes = gpd.read_file(SEGMENT_GPKG, layer=SEGMENT_NODES_LAYER) # The segment nodes are needed because the road edges have u and v node IDs, and we need their point locations.
edges = gpd.read_file(INTERSECTION_GPKG, layer=RELEVANT_EDGES_LAYER)
junctions = gpd.read_file(INTERSECTION_GPKG, layer=JUNCTION_AREAS_LAYER)

if nodes.crs != edges.crs: # This ensures all layers use the same coordinate system because spatial joins only work correctly when CRS matches.
    nodes = nodes.to_crs(edges.crs)

if junctions.crs != edges.crs: # This ensures all layers use the same coordinate system because spatial joins only work correctly when CRS matches.
    junctions = junctions.to_crs(edges.crs)

nodes["node_id_str"] = nodes["osmid"].astype(str)

edges = edges.reset_index(drop=True)
edges["source_edge_id"] = edges.index # for each Level 2 relevant road edge.
edges["u_str"] = edges["u"].astype(str)
edges["v_str"] = edges["v"].astype(str)

print(f"Segment nodes: {len(nodes):,}")
print(f"Relevant road edges: {len(edges):,}")
print(f"Junction areas: {len(junctions):,}")

# Assign segment nodes to junction areas
nodes_in_junctions = gpd.sjoin(
    nodes[["node_id_str", "geometry"]],
    junctions[["junction_id", "geometry"]],
    how="left",
    predicate="intersects",
)
# creates a dictionary
node_to_junction = (
    nodes_in_junctions
    .dropna(subset=["junction_id"])
    .drop_duplicates(subset=["node_id_str"])
    .set_index("node_id_str")["junction_id"]
    .astype(int)
    .to_dict()
)

print(f"Segment nodes inside junction areas: {len(node_to_junction):,}")

# If a node is inside a junction area, it becomes: JUNCTION_x
def contract_node(node_id):
    if node_id in node_to_junction:
        return f"JUNCTION_{node_to_junction[node_id]}"
    return node_id


# Contract endpoints
edges["cu"] = edges["u_str"].apply(contract_node)
edges["cv"] = edges["v_str"].apply(contract_node)

# Remove edges fully inside same junction
# If both endpoints are inside the same junction area
internal_junction_edges = edges[edges["cu"] == edges["cv"]].copy()
work_edges = edges[edges["cu"] != edges["cv"]].copy()

print(f"Internal junction edges removed: {len(internal_junction_edges):,}")
print(f"Edges used for Level 3A: {len(work_edges):,}")

# Split edge groups
work_edges["cu_is_junction"] = work_edges["cu"].apply(is_junction_node)
work_edges["cv_is_junction"] = work_edges["cv"].apply(is_junction_node)

# Edges directly between two junctions
direct_junction_edges = work_edges[
    work_edges["cu_is_junction"] & work_edges["cv_is_junction"]
].copy()
# Edges between ordinary road nodes:
nonjunction_edges = work_edges[
    ~work_edges["cu_is_junction"] & ~work_edges["cv_is_junction"]
].copy()
# Edges between a junction and an ordinary node:
boundary_edges = work_edges[
    work_edges["cu_is_junction"] ^ work_edges["cv_is_junction"]
].copy()

print(f"Direct junction-to-junction edges: {len(direct_junction_edges):,}")
print(f"Non-junction edges: {len(nonjunction_edges):,}")
print(f"Boundary edges: {len(boundary_edges):,}")

# ============================================================
# DEBUG LAYER: classify every Level 2 relevant road edge
# ============================================================

debug_edges = edges.copy()

debug_edges["script02_edge_class"] = "not_classified"

debug_edges.loc[
    debug_edges["source_edge_id"].isin(internal_junction_edges["source_edge_id"]),
    "script02_edge_class"
] = "internal_junction_edge_removed"

debug_edges.loc[
    debug_edges["source_edge_id"].isin(direct_junction_edges["source_edge_id"]),
    "script02_edge_class"
] = "direct_junction_to_junction"

debug_edges.loc[
    debug_edges["source_edge_id"].isin(boundary_edges["source_edge_id"]),
    "script02_edge_class"
] = "boundary_edge"

debug_edges.loc[
    debug_edges["source_edge_id"].isin(nonjunction_edges["source_edge_id"]),
    "script02_edge_class"
] = "nonjunction_edge"

# ============================================================
# Build components with boundary edges included,
# but without allowing junctions to connect streets together
# ============================================================
# build components from both ordinary edges and boundary edges.
component_graph_edges = pd.concat(
    [nonjunction_edges, boundary_edges],
    ignore_index=True,
)

G = nx.Graph()

for _, row in component_graph_edges.iterrows():

    cu = row["cu"] # contracted endpoint IDs
    cv = row["cv"] # contracted endpoint IDs

    # If one endpoint is a junction supernode, do not use the
    # junction node itself in the component graph.
    # Instead, replace it with an edge-specific terminal node.
    #
    # This keeps the boundary edge in the component,
    # but prevents different streets from connecting through JUNCTION_x.
    # replaces the real junction node with a fake edge-specific terminal:
    # for example TERMINAL_91_U ───── 123456 instead of JUNCTION_91 ───── 123456 inside the component graph.
    if is_junction_node(cu):
        graph_u = f"TERMINAL_{int(row['source_edge_id'])}_U"
        graph_v = cv

    elif is_junction_node(cv):
        graph_u = cu
        graph_v = f"TERMINAL_{int(row['source_edge_id'])}_V"

    else:
        graph_u = cu
        graph_v = cv
# Add the modified edge to the graph. NetworkX now receives the edge.
    G.add_edge(
        graph_u,
        graph_v,
        source_edge_id=int(row["source_edge_id"]),
    )

components = list(nx.connected_components(G)) # list of nodes, each corresponding to a level 2 edge.

print(
    f"Connected components with boundary edges included: "
    f"{len(components):,}"
)

# Create outputs
j2j_rows = []
mapping_rows = []
j2j_id = 1

# Direct junction-to-junction edges
if not direct_junction_edges.empty:
    direct_junction_edges["junction_pair"] = direct_junction_edges.apply(
        lambda r: "_".join(
            sorted([
                str(r["cu"]).replace("JUNCTION_", ""),
                str(r["cv"]).replace("JUNCTION_", ""),
            ])
        ),
        axis=1,
    )

    for _, group in direct_junction_edges.groupby("junction_pair"):
        touched = sorted(
            set(
                int(str(v).replace("JUNCTION_", ""))
                for v in list(group["cu"]) + list(group["cv"])
            )
        )

        if len(touched) < 2:
            continue

        start_junction_id = touched[0]
        end_junction_id = touched[1]

        row = build_output_row(
            j2j_id,
            group,
            "junction_to_junction",
            start_junction_id,
            end_junction_id,
        )

        if row is None:
            continue

        j2j_rows.append(row)

        for _, src in group.iterrows():
            mapping_rows.append(
                {
                    "j2j_id": j2j_id,
                    "source_edge_id": src["source_edge_id"],
                    "edge_type": "junction_to_junction",
                    "start_junction_id": start_junction_id,
                    "end_junction_id": end_junction_id,
                }
            )

        j2j_id += 1

# Components outside junctions + boundary edges
# The script collects: 1. the internal ordinary edges, 2. the boundary edges connecting the component to junctions. Then it merges them.
for component_id, component_nodes in enumerate(components, start=1):

    component_edge_ids = []

    for u, v, data in G.subgraph(component_nodes).edges(data=True):
        component_edge_ids.append(data["source_edge_id"])

    group = work_edges[
        work_edges["source_edge_id"].isin(component_edge_ids)
    ].copy()

    component_boundary_edges = boundary_edges[
        boundary_edges["source_edge_id"].isin(component_edge_ids)
    ].copy()

    if group.empty:
        continue
    # This finds which junction areas connect to the component.    
    touched_junctions = []

    for _, r in component_boundary_edges.iterrows():
        if is_junction_node(r["cu"]):
            touched_junctions.append(int(str(r["cu"]).replace("JUNCTION_", "")))
        if is_junction_node(r["cv"]):
            touched_junctions.append(int(str(r["cv"]).replace("JUNCTION_", "")))

    touched_junctions = sorted(set(touched_junctions))

    if len(touched_junctions) >= 2:
        edge_type = "junction_to_junction"
        start_junction_id = touched_junctions[0]
        end_junction_id = touched_junctions[1]

        if len(touched_junctions) > 2:
            edge_type = "multi_junction_component"

    elif len(touched_junctions) == 1:
        edge_type = "junction_to_dead_end"
        start_junction_id = touched_junctions[0]
        end_junction_id = None

    else:
        edge_type = "orphan_component"
        start_junction_id = None
        end_junction_id = None
    # This creates the final merged edge geometry and attributes.
    row = build_output_row(
        j2j_id,
        group,
        edge_type,
        start_junction_id,
        end_junction_id,
    )

    if row is None:
        continue

    row["component_id"] = component_id
    row["n_touched_junctions"] = len(touched_junctions)
    row["touched_junction_ids"] = unique_join(touched_junctions)

    j2j_rows.append(row)
    # records which Level 2 edge belongs to which Level 3A edge.
    for _, src in group.iterrows():
        mapping_rows.append(
            {
                "j2j_id": j2j_id,
                "component_id": component_id,
                "source_edge_id": src["source_edge_id"],
                "edge_type": edge_type,
                "start_junction_id": start_junction_id,
                "end_junction_id": end_junction_id,
            }
        )

    j2j_id += 1

# Final layers
j2j_edges = gpd.GeoDataFrame(
    j2j_rows,
    geometry="geometry",
    crs=edges.crs,
)

mapping = pd.DataFrame(mapping_rows)

valid_types = ["junction_to_junction", "junction_to_dead_end"]
problem_types = ["multi_junction_component", "orphan_component"]

clean_network = j2j_edges[
    j2j_edges["edge_type"].isin(valid_types)
].copy()

problem_edges = j2j_edges[
    j2j_edges["edge_type"].isin(problem_types)
].copy()

total_clean = len(clean_network)
total_problem = len(problem_edges)
total_output = total_clean + total_problem
problem_share = total_problem / total_output * 100 if total_output > 0 else 0

print("=" * 60)
print("Level 3A quality summary")
print("=" * 60)
print(f"Clean network edges: {total_clean:,}")
print(f"Problem edges: {total_problem:,}")
print(f"Problem share: {problem_share:.2f}%")

if not j2j_edges.empty:
    print("\nEdge type summary:")
    print(j2j_edges["edge_type"].value_counts())

# Save only two layers
if OUTPUT_GPKG.exists():
    print("Removing old output GeoPackage...")
    OUTPUT_GPKG.unlink()

clean_network.to_file(
    OUTPUT_GPKG,
    layer="Level 3A: j2j_detailed_network",
    driver="GPKG",
)

problem_edges.to_file(
    OUTPUT_GPKG,
    layer="Level 3A: problem_edges",
    driver="GPKG",
)

debug_edges.to_file(
    OUTPUT_GPKG,
    layer="Level 3A: debug_relevant_edge_classes",
    driver="GPKG",
)

mapping.to_csv(MAPPING_CSV, index=False)

print("=" * 60)
print("Done.")
print(f"Saved:")
print(f"  {OUTPUT_GPKG}")
print("=" * 60)