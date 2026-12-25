"""Opt-in Chromium check for a privately running real-data dashboard."""
from __future__ import annotations

import argparse
import csv
import math
import os
import re
import shlex

from playwright.sync_api import expect, sync_playwright

MH = "Mental-health-related ED presentations — quarterly crude rate"
AOD = "Alcohol and other drug-related hospitalisations — annual age-standardised rate"
CASES = {
    MH: ("healthstats_mh_ed_quarterly_crude_rate", 588, 13, 42),
    AOD: ("healthstats_aod_hospitalisation_annual_asr", 368, 15, 23),
}
ABSENT = {"farwest", "westernnsw"}


def select(page, label, option):
    control = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text(label, exact=True))
    control.get_by_role("combobox").click()
    page.get_by_role("option", name=option, exact=True).click()


def start(page, url, mobile=False):
    page.goto(url, wait_until="domcontentloaded")
    expect(page.get_by_role("heading", name="GeoHealth NSW", exact=True)).to_be_visible(timeout=60_000)
    if mobile:
        page.get_by_role("button", name="Expand sidebar").click()
    select(page, "Jurisdiction type", "LHD")
    expect(page.get_by_role("button", name=f"Export {AOD} (CSV)", exact=True)).to_be_visible(timeout=30_000)
    if mobile:
        page.get_by_role("button", name="Collapse sidebar").click()
    page.get_by_role("tab", name="Map", exact=True).click()
    panel = page.get_by_role("tabpanel", name="Map", exact=True)
    expect(panel).to_be_visible()
    return panel


def chart_info(page, panel, indicator_id):
    # Re-resolve the chart while waiting; a Streamlit rerun replaces the old node.
    slot = panel.element_handle()
    page.wait_for_function(
        """({slot, id}) => Array.from(slot.querySelectorAll('.js-plotly-plot')).some(el =>
           el.layout?.meta?.indicator_id === id && el.querySelectorAll('.shapelayer path').length >= 15)""",
        arg={"slot": slot, "id": indicator_id}, timeout=30_000,
    )
    return slot.evaluate(
        """(slot, id) => {
            const el = Array.from(slot.querySelectorAll('.js-plotly-plot'))
                            .find(e => e.layout?.meta?.indicator_id === id);
            const inner = el.querySelector('.svg-container').getBoundingClientRect();
            const rect = r => ({left:r.left,right:r.right,width:r.width,top:r.top,bottom:r.bottom,height:r.height});
            const shapes = Array.from(el.querySelectorAll('.shapelayer .shape-group path'))
                .map(p => ({key:el.layout.shapes[Number(p.parentElement.dataset.index)].name,
                            box:rect(p.getBoundingClientRect()),fill:getComputedStyle(p).fill}));
            return {range:[el.layout.xaxis.range,el.layout.yaxis.range], shapes, plot:rect(inner),
                    rows:Object.fromEntries(el.data[0].customdata)};
        }""",
        indicator_id,
    )


def desktop(browser, url):
    page = browser.new_page(accept_downloads=True, viewport={"width": 1440, "height": 1050})
    panel = start(page, url)
    extent = None
    for indicator in (MH, AOD, MH):
        indicator_id, rows, districts, aggregate_rows = CASES[indicator]
        select(page, "Indicator", indicator)
        button = page.get_by_role("button", name=f"Export {indicator} (CSV)", exact=True)
        with page.expect_download(timeout=30_000) as event:
            button.click()
        download = event.value
        assert download.suggested_filename == f"geohealth_{indicator_id}.csv"
        with download.path().open(encoding="utf-8", newline="") as source:
            records = list(csv.DictReader(source))
        assert len(records) == rows and {r["indicator_id"] for r in records} == {indicator_id}
        assert sum(r["geography_name"] == "All LHDs" for r in records) == aggregate_rows

        latest = max(r["period"] for r in records)
        expected = {re.sub(r"[^a-z0-9]", "", r["geography_name"].removesuffix(" LHD").lower()): float(r["value"])
                    for r in records if r["period"] == latest and r["geography_name"] != "All LHDs"}
        chart = chart_info(page, panel, indicator_id)
        plotted = chart["rows"]
        assert len(plotted) == len(chart["shapes"]) == 15
        assert {key for key, value in plotted.items() if value is not None} == expected.keys()
        assert len(expected) == districts and all(math.isclose(plotted[k], v) for k, v in expected.items())
        assert {k for k, v in plotted.items() if v is None} == (ABSENT if indicator == MH else set())
        assert extent is None or chart["range"] == extent
        extent = chart["range"]
        print(f"{indicator_id}: {rows} CSV rows, {districts} published districts, fixed 15-district extent", flush=True)

    expect(page.get_by_text("The published All LHDs aggregate", exact=False)).to_be_visible()
    page.get_by_role("tab", name="Population & resources", exact=True).click()
    with page.expect_download(timeout=30_000) as event:
        page.get_by_role("button", name="Export Operating allocations CSV", exact=True).click()
    with event.value.path().open(encoding="utf-8", newline="") as source:
        allocations = list(csv.DictReader(source))
    assert len(allocations) == 31 and sum(bool(row["amount_aud"]) for row in allocations) == 10
    print("Funding export: 31 rows, 10 disclosed and 21 blank", flush=True)
    page.close()


def phone_without_webgl(browser, url):
    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
    assert not page.evaluate("!!document.createElement('canvas').getContext('webgl2')")
    panel = start(page, url, mobile=True)
    page.get_by_role("button", name="Expand sidebar").click()
    select(page, "Indicator", MH)
    page.get_by_role("button", name="Collapse sidebar").click()
    chart = chart_info(page, panel, CASES[MH][0])
    assert chart["plot"]["width"] >= 270, chart["plot"]
    shape_by_key = {s["key"]: s for s in chart["shapes"]}
    for key in ("farwest", "northernnsw"):
        box = shape_by_key[key]["box"]
        assert box["width"] >= 6 and box["height"] >= 6, (key, box)
        assert chart["plot"]["left"] <= box["left"] < box["right"] <= min(390, chart["plot"]["right"]), (key, box)
    assert shape_by_key["farwest"]["fill"] == "rgb(222, 222, 222)"
    expect(panel.get_by_role("heading", name="District values", exact=True)).to_be_visible()
    expect(panel.get_by_role("row").filter(has_text="Far West").get_by_text("Not published")).to_be_visible()
    print("390 px / no WebGL: Far West and coastal Northern NSW both in frame; district table visible", flush=True)
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8518/")
    parser.add_argument("--desktop-only", action="store_true")
    options = parser.parse_args()
    with sync_playwright() as playwright:
        executable = os.environ.get("CHROMIUM_EXECUTABLE") or None
        args = shlex.split(os.environ.get("CHROMIUM_ARGS", ""))
        with_browser = playwright.chromium.launch(executable_path=executable, args=args)
        desktop(with_browser, options.url)
        with_browser.close()
        if not options.desktop_only:
            without_webgl = playwright.chromium.launch(executable_path=executable, args=args + ["--disable-webgl"])
            phone_without_webgl(without_webgl, options.url)
            without_webgl.close()


if __name__ == "__main__":
    main()
