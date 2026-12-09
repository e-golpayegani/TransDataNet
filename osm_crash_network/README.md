# OSM Crash Network

Run the scripts in `src/` in order with the same city and data root.

| Script | Output |
| --- | --- |
| `00_download_raw_network.py` | Raw GraphML, GeoPackage, and the OSM tag snapshot from that download |
| `01_extract_osm_attributes.py` | Raw GraphML and GeoPackage with full tags, named `<city>_raw_osm_network_attributes.*` |
| `02_create_segment_network.py` | Level 1 segment network |
| `03_create_intersection_network.py` | Level 2 junction areas and relevant road edges |
| `04_create_j2j_detailed_network.py` | Level 3 detailed junction-to-junction network |
| `05_create_crash_related_attributes.py` | Level 3 crash-related network measures |
| `06_create_j2j_merged_network.py` | Level 4 merged street network |
| `07_create_important_junction_approaches.py` | Level 5 junction approaches |
| `08_classify_crashes.py` | Crash classifications and network features with crash counts |

Run stage 00 again for raw networks created before the tag snapshot was introduced.
Stage 01 matches OSM nodes by `osmid` and edges by their source way `osmid`. The enriched raw edge IDs
retain the directed `u_v_key` format. Each retained feature's `osm_node_tags` and/or
`osm_way_tags` maps preserve every OSM tag from the download, keyed by original OSM ID.
In GeoPackage these maps are JSON text. An ID with an empty object represents an untagged OSM element.

Merged edges carry the combined source maps, including tags on intermediate nodes removed during simplification.
Junction polygons carry tags from intersecting original nodes and fully covered original edges.
Level 5 split parts inherit the tag maps of their full parent street.
