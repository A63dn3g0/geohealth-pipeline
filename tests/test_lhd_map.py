"""Small synthetic checks for display geometry and unit-safe missingness."""
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon

from analysis.lhd_map import MISSING_FILL, district_figure, district_rows, map_geometry_data, polygon_path


def feature(name, x, y):
    return {"properties": {"lhd_name": name}, "geometry": {
        "type": "Polygon", "coordinates": [[(x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1), (x, y)]],
    }}


def test_full_extent_does_not_change_with_missing_observations():
    districts = map_geometry_data({"features": [
        feature("Far West Local Health District", 142, -34),
        feature("Northern NSW Local Health District", 152, -30),
    ]})
    data = pd.DataFrame({"geography_name": ["All LHDs", "Northern NSW LHD"], "value": [7.1, 0.0]})
    rows = district_rows(districts, data)
    assert rows == [
        {"key": "farwest", "district": "Far West Local Health District", "value": None},
        {"key": "northernnsw", "district": "Northern NSW Local Health District", "value": 0.0},
    ]
    sparse = district_figure(districts, rows, "mh")
    assert [s.name for s in sparse.layout.shapes] == ["farwest", "northernnsw"]
    assert sparse.layout.shapes[0].fillcolor == MISSING_FILL
    assert sparse.layout.shapes[1].fillcolor != MISSING_FILL
    rows[0]["value"] = 2.0
    dense = district_figure(districts, rows, "aod")
    assert sparse.layout.xaxis.range == dense.layout.xaxis.range
    assert sparse.layout.yaxis.range == dense.layout.yaxis.range
    assert sparse.data[0].type == "scatter"
    assert dense.data[1].marker.colorbar.orientation == "h"


def test_svg_path_keeps_island_and_hole_subpaths():
    land = Polygon([(149, -34), (151, -34), (151, -32), (149, -32)],
                   [[(150, -33.8), (150.5, -33.8), (150.5, -33.5), (150, -33.5)]])
    island = Polygon([(152, -33), (152.5, -33), (152.5, -32.5), (152, -32.5)])
    path = polygon_path(MultiPolygon([land, island]))
    assert path.count("M ") == path.count(" Z") == 3
