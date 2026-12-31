"""Rebuild src/realchange/boundaries.parquet: how 2010 tracts and block groups map onto today's tracts.

You only need this to check or repeat our work. It downloads about 2 GB from the Census Bureau.
    python scripts/build_boundaries.py FOLDER_FOR_DOWNLOADS
"""
import io
import sys
import tempfile
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb
import pandas as pd
import pyogrio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from realchange.states import STATES  # noqa: E402

WEB = "https://www2.census.gov"
CUT = 0.005     # a tract is "cut" if any piece holds between 0.5% and 99.5% of its people or households

# Tracts that kept their shape but got a new code between 2010 and the 2015-2019 survey (found with geolineage).
RECODED = {"36065940000": "36065024800", "36065940100": "36065024700", "36065940200": "36065024900",
           "36053940101": "36053030101", "36053940102": "36053030102", "36053940103": "36053030103",
           "36053940200": "36053030200", "36053940300": "36053030300", "36053940401": "36053030401",
           "36053940403": "36053030403", "36053940600": "36053030600", "36053940700": "36053030402",
           "04019002701": "04019002704", "04019002903": "04019002906", "04019410501": "04019004118",
           "04019410502": "04019004121", "04019410503": "04019004125", "04019470400": "04019005200",
           "04019470500": "04019005300", "06037930401": "06037137000", "46113940500": "46102940500",
           "46113940800": "46102940800", "46113940900": "46102940900", "02270000100": "02158000100",
           "51515050100": "51019050100"}


def fetch(url, folder):
    f = Path(folder) / url.rsplit("/", 1)[1]
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        part = f.with_suffix(".part")
        urllib.request.urlretrieve(url, part)
        part.replace(f)
    return zipfile.ZipFile(f)


def add_tracts(b, postal, fips, folder, counts):
    """Say which of today's tracts each 2010 block lies in, dividing the few blocks that are cut by land area."""
    z = fetch(f"{WEB}/geo/docs/maps-data/data/rel2020/t10t20/TAB2010_TAB2020_ST{fips}.zip", folder)
    r = pd.read_csv(z.open(z.namelist()[0]), sep="|", dtype=str, encoding="utf-8-sig")
    r["tract10"] = r.STATE_2010 + r.COUNTY_2010 + r.TRACT_2010
    r["tract"] = r.STATE_2020 + r.COUNTY_2020 + r.TRACT_2020
    r["land"] = r.AREALAND_INT.astype(float) + 0.001
    r = r.groupby(["tract10", "BLK_2010", "tract"], as_index=False).land.sum()
    if postal == "CT":      # Connecticut replaced its counties in 2022; tract numbers stayed the same
        shapes = fetch(f"{WEB}/geo/tiger/GENZ2024/shp/cb_2024_09_tract_500k.zip", folder)
        with tempfile.TemporaryDirectory() as tmp:
            shapes.extractall(tmp)
            now = pyogrio.read_dataframe(tmp, read_geometry=False).GEOID
        code = dict(zip(now.str[-6:], now))
        r["tract"] = r.tract.map(lambda t: code.get(t[-6:], t))
    m = r.merge(b, on=["tract10", "BLK_2010"])
    share = m.land / m.groupby(["tract10", "BLK_2010"]).land.transform("sum")
    m[counts] = m[counts].mul(share, axis=0)
    m["tract10"] = m.tract10.replace(RECODED)
    return m


def state_table(job):
    (postal, fips, name), folder = job
    st = postal.lower()
    z = fetch(f"{WEB}/census_2010/01-Redistricting_File--PL_94-171/{name.replace(' ', '_')}/{st}2010.pl.zip", folder)
    rows = []
    with z.open(f"{st}geo2010.pl") as f:
        for s in io.TextIOWrapper(f, encoding="latin1"):
            if s[8:11] == "750":        # block
                rows.append((int(s[18:25]), s[27:32] + s[54:60], s[61:65]))
    b = pd.DataFrame(rows, columns=["log", "tract10", "BLK_2010"]).set_index("log")
    read = lambda n, c: pd.read_csv(z.open(f"{st}0000{n}2010.pl"), header=None, usecols=[4, c], index_col=0)[c]
    b["people"], b["homes"] = read(1, 5), read(2, 150)      # total population; occupied housing units

    m = add_tracts(b, postal, fips, folder, ["people", "homes"])
    assert abs(m.people.sum() - b.people.sum()) < 0.0001 * b.people.sum(), f"{name}: people lost in matching"

    def weights(source):
        t = m.assign(source=source).groupby(["source", "tract"], as_index=False)[["people", "homes", "land"]].sum()
        share = t[["people", "homes", "land"]] / t.groupby("source")[["people", "homes", "land"]].transform("sum")
        t["w_people"] = share.people.fillna(share.land)         # nobody lived there in 2010: divide by land
        t["w_homes"] = share.homes.fillna(t.w_people)
        return t[["source", "tract", "w_people", "w_homes"]]

    t = weights(m.tract10)
    inside = t[["w_people", "w_homes"]]
    cut = t.source[((inside > CUT) & (inside < 1 - CUT)).any(axis=1)].unique()
    g = weights(m.tract10 + m.BLK_2010.str[0])
    out = pd.concat([t[~t.source.isin(cut)], g[g.source.str[:11].isin(cut)]])
    return name, int(b.people.sum()), len(cut), out[(out.w_people > 0) | (out.w_homes > 0)]


if __name__ == "__main__":
    folder = sys.argv[1]
    with ProcessPoolExecutor(6) as ex:
        done = list(ex.map(state_table, [(s, folder) for s in STATES]))
    x = pd.concat([d[3] for d in done], ignore_index=True)
    x = x.sort_values(["source", "tract"]).astype({"w_people": "float32", "w_homes": "float32"})
    duckdb.from_df(x).write_parquet(str(ROOT / "src/realchange/boundaries.parquet"), compression="zstd")
    print(f"{sum(d[1] for d in done):,} people, {sum(d[2] for d in done):,} cut tracts, {len(x):,} rows")
