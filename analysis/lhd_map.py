"""Build a map of NSW district rates without tile servers or WebGL."""
from __future__ import annotations

from math import cos, isfinite, radians

import pandas as pd
import plotly.graph_objects as go
from plotly.colors import sample_colorscale
from shapely.geometry import shape

from analysis.geography import join_key

# A local equirectangular view for display, not area or distance calculations.
LON_SCALE = cos(radians(33))
SCALE = "Cividis"
MISSING_FILL = "#dedede"


def project(lon: float, lat: float) -> tuple[float, float]:
    return ((lon - 150) * LON_SCALE, lat + 33)


def polygon_path(geometry) -> str:
    polygons = [geometry] if geometry.geom_type == "Polygon" else geometry.geoms
    parts = []
    for polygon in polygons:
        for ring in (polygon.exterior, *polygon.interiors):
            points = (project(lon, lat) for lon, lat in ring.coords)
            parts.append("M " + " L ".join(f"{x:.6f},{y:.6f}" for x, y in points) + " Z")
    return " ".join(parts)


def map_geometry_data(boundaries: dict) -> list[dict]:
    districts = []
    for feature in boundaries["features"]:
        name = feature["properties"]["lhd_name"]
        original = shape(feature["geometry"])
        display = original.simplify(0.002, preserve_topology=True)
        mainland = display if display.geom_type == "Polygon" else max(display.geoms, key=lambda p: p.area)
        point = mainland.representative_point()
        min_lon, min_lat, max_lon, max_lat = original.bounds
        districts.append({
            "key": join_key(name),
            "name": name,
            "bounds": (*project(min_lon, min_lat), *project(max_lon, max_lat)),
            "label_point": project(point.x, point.y),
            "path": polygon_path(display),
        })
    return districts


def district_rows(districts: list[dict], latest: pd.DataFrame) -> list[dict]:
    # The published All LHDs benchmark deliberately has no polygon or district row.
    published = {
        join_key(row.geography_name): float(row.value)
        for row in latest.itertuples()
        if row.geography_name != "All LHDs" and pd.notna(row.value) and isfinite(float(row.value))
    }
    return [{"key": d["key"], "district": d["name"], "value": published.get(d["key"])}
            for d in districts]


def district_figure(districts: list[dict], rows: list[dict], indicator_id: str) -> go.Figure:
    values = [r["value"] for r in rows if r["value"] is not None]
    fig = go.Figure()
    if values:
        low, high = min(values), max(values)
        if low == high:
            low, high = low - 0.5, high + 0.5
        for district, row in zip(districts, rows, strict=True):
            value = row["value"]
            fill = MISSING_FILL if value is None else sample_colorscale(SCALE, [(value - low) / (high - low)])[0]
            fig.add_shape(
                type="path", path=district["path"], name=district["key"],
                fillcolor=fill, fillrule="evenodd", layer="below",
                line={"width": 0.7, "color": "#565656"},
            )
        # A small point inside each district exposes the value on hover. The
        # fills themselves are SVG paths, including multipart districts and holes.
        x, y = zip(*(d["label_point"] for d in districts))
        fig.add_trace(go.Scatter(
            x=x, y=y, mode="markers", showlegend=False,
            marker={"size": 5, "color": "#fff", "line": {"width": 1, "color": "#333"}},
            customdata=[[r["key"], r["value"]] for r in rows],
            text=[f'{r["district"]}<br>' + ("Not published" if r["value"] is None else f'{r["value"]:g}')
                  for r in rows],
            hovertemplate="%{text}<extra></extra>",
        ))
        fig.add_trace(go.Scatter(
            x=[None, None], y=[None, None], mode="markers", hoverinfo="skip", showlegend=False,
            marker={"color": [low, high], "colorscale": SCALE, "cmin": low, "cmax": high,
                    "showscale": True, "colorbar": {
                        "orientation": "h", "len": 0.65, "thickness": 11,
                        "x": 0.5, "xanchor": "center", "y": -0.06, "yanchor": "top",
                    }},
        ))

    west = min(d["bounds"][0] for d in districts)
    south = min(d["bounds"][1] for d in districts)
    east = max(d["bounds"][2] for d in districts)
    north = max(d["bounds"][3] for d in districts)
    x_pad, y_pad = (east - west) * 0.04, (north - south) * 0.04
    fig.update_layout(
        xaxis={"range": [west - x_pad, east + x_pad], "visible": False, "constrain": "domain"},
        yaxis={"range": [south - y_pad, north + y_pad], "visible": False, "constrain": "domain",
               "scaleanchor": "x", "scaleratio": 1},
        autosize=True, height=360, margin={"l": 8, "r": 8, "t": 12, "b": 44},
        dragmode="pan", showlegend=False, meta={"indicator_id": indicator_id},
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig
