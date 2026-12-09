"""Attach all original OSM tags from stage 00 to the raw network."""

import hashlib
import json
from pathlib import Path

import osmnx as ox

from osm_tags import NODE_TAGS, WAY_TAGS, encode_tag_columns

CITY = "Dresden"
DATA_ROOT = Path(
    r"Z:\_Public\Promotionen\Golpayegani\Paper3\03_Network\GIS_Data"
)


def extract_attributes(raw_dir, city):
    prefix = raw_dir / city.lower()
    raw_graphml = prefix.with_name(f"{prefix.name}_raw_osm_network.graphml")
    snapshot_path = prefix.with_name(f"{prefix.name}_raw_osm_tag_snapshot.json")
    enriched = prefix.with_name(f"{prefix.name}_raw_osm_network_attributes")
    if not raw_graphml.is_file() or not snapshot_path.is_file():
        raise FileNotFoundError("Run 00_download_raw_network.py to create the raw graph and tag snapshot.")

    graph = ox.load_graphml(raw_graphml)
    snapshot_bytes = snapshot_path.read_bytes()
    if graph.graph.get("osm_tag_snapshot_sha256") != hashlib.sha256(snapshot_bytes).hexdigest():
        raise ValueError("The tag snapshot does not match the raw graph. Rerun 00_download_raw_network.py.")
    snapshot = json.loads(snapshot_bytes)

    for node_id, data in graph.nodes(data=True):
        original_id = str(node_id)
        data[NODE_TAGS] = {original_id: snapshot["node"][original_id]}
    for u, v, data in graph.edges(data=True):
        original_id = str(data["osmid"])
        data[WAY_TAGS] = {original_id: snapshot["way"][original_id]}
        data[NODE_TAGS] = graph.nodes[u][NODE_TAGS] | graph.nodes[v][NODE_TAGS]

    ox.save_graphml(graph, enriched.with_suffix(".graphml"))
    nodes, edges = ox.graph_to_gdfs(graph)
    nodes = encode_tag_columns(nodes.reset_index())
    edges = encode_tag_columns(edges.reset_index())
    nodes["node_id"] = nodes["osmid"].astype(str)
    edges["edge_id"] = edges[["u", "v", "key"]].astype(str).agg("_".join, axis=1)
    output = enriched.with_suffix(".gpkg")
    nodes.to_file(output, layer="raw_nodes", driver="GPKG")
    edges.to_file(output, layer="raw_edges", driver="GPKG")
    print(f"Saved {len(nodes):,} nodes and {len(edges):,} edges with full OSM tags to {output}")


if __name__ == "__main__":
    extract_attributes(DATA_ROOT / CITY / "raw", CITY)
