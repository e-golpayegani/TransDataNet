"""Preserve original OSM tag dictionaries when network features are merged."""

import json

NODE_TAGS = "osm_node_tags"
WAY_TAGS = "osm_way_tags"


def merge_tags(values):
    """Combine source IDs from one snapshot without flattening their tags."""
    merged = {}
    for value in values:
        merged.update(json.loads(value) if isinstance(value, str) else value)
    return merged


def encode_tags(tags):
    return json.dumps(tags, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def encode_tag_columns(frame):
    """Serialize GraphML dictionaries for GeoPackage text fields."""
    for column in (NODE_TAGS, WAY_TAGS):
        if column in frame:
            frame[column] = frame[column].map(encode_tags)
    return frame
