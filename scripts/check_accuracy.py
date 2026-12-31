"""Check realchange against the 2010 census, where the right answer is known.

The census counted people block by block, so 2010 percentages can be worked out exactly for today's tracts.
We convert the 2010 tract counts the way the tool converts survey numbers, and see how far off it is. Then we ask:
if nothing had changed, how often would that error, plus normal survey noise, be called a change? It should be 10%.

    python scripts/check_accuracy.py FOLDER_FOR_DOWNLOADS GA OH MN        (200 to 400 MB per state)
"""
import io
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import NormalDist

import duckdb
import numpy as np
import pandas as pd

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).resolve().parents[1] / "src")]
from build_boundaries import WEB, add_tracts, fetch  # noqa: E402
from realchange import data  # noqa: E402
from realchange.core import analyze  # noqa: E402
from realchange.states import find_state  # noqa: E402
from realchange.topics import TOPICS, Topic  # noqa: E402

# Two extra measures, only for checking: the tool leaves them out because the survey questions changed.
TOPICS |= {"hispanic": Topic("Hispanic", "b03002", (12,), (1,), "people"), "black": Topic("Black", "b02001", (3,), (1,), "people")}
CHECKS = {"renters": ("rent", "homes"), "over_65": ("old", "people"), "under_18": ("young", "people"),
          "hispanic": ("hispanic", "people"), "black": ("black", "people")}
Z = 1.645


def census_2010(postal, fips, name, folder):
    """2010 counts for every piece of a block group that lies in one of today's tracts."""
    st = postal.lower()
    z = fetch(f"{WEB}/census_2010/04-Summary_File_1/{name.replace(' ', '_')}/{st}2010.sf1.zip", folder)
    rows = []
    with z.open(f"{st}geo2010.sf1") as f:
        for s in io.TextIOWrapper(f, encoding="latin1"):
            if s[8:11] == "101":        # block
                rows.append((int(s[18:25]), s[27:32] + s[54:60], s[61:65]))
    b = pd.DataFrame(rows, columns=["log", "tract10", "BLK_2010"]).set_index("log")
    read = lambda n, c: pd.read_csv(z.open(f"{st}000{n}2010.sf1"), header=None, usecols=[4, *c], index_col=0)
    age = lambda *lines: [148 + k for k in lines]
    young, old = age(3, 4, 5, 6, 27, 28, 29, 30), age(*range(20, 26), *range(44, 50))
    ages, race, homes = read("04", young + old), read("03", [7, 15]), read("44", [8, 11])
    b["people"], b["young"], b["old"] = read("01", [5])[5], ages[young].sum(axis=1), ages[old].sum(axis=1)
    b["black"], b["hispanic"], b["homes"], b["rent"] = race[7], race[15], homes[8], homes[11]
    counts = list(b.columns[2:])
    m = add_tracts(b, postal, fips, folder, counts)
    m["group10"] = m.tract10 + m.BLK_2010.str[0]
    return m.groupby(["tract10", "group10", "tract"], as_index=False)[counts].sum()


def false_alarms(error, noise, margin):
    """Percent of the time a tract with no real change is called changed."""
    sf = lambda x: 1 - np.vectorize(NormalDist().cdf)(x)
    return 100 * (sf((margin - error) / noise) + sf((margin + error) / noise))


def survey_file(url, folder):
    file = Path(folder) / url.rsplit("/", 1)[1]
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        data.download(url, file, file.name)
    return file


def check(job):
    (postal, fips, name), folder = job
    blocks, out = census_2010(postal, fips, name, folder), []
    for topic, (part, total) in CHECKS.items():
        t = TOPICS[topic]
        con = duckdb.connect()
        data.prepare(con)
        for year, url in data.SURVEY.items():
            data.load_survey(con, topic, year, survey_file(url.format(t.table), folder))
        whole = blocks.groupby(["tract10", "tract"], as_index=False)[["people", "homes"]].sum()
        whole["w_people"], whole["w_homes"] = (whole[c] / whole.groupby("tract10")[c].transform("sum") for c in ("people", "homes"))
        simple = whole.rename(columns={"tract10": "source"})[["source", "tract", "w_people", "w_homes"]].fillna(0)
        con.register("simple", simple)
        con.execute(f"CREATE VIEW ours AS SELECT * FROM read_parquet('{data.BOUNDARIES.as_posix()}') WHERE left(tract, 2) = '{fips}'")

        def both(table):
            """Margins from the real survey, and the 2010 percentages this set of weights produces."""
            con.execute(f"CREATE OR REPLACE TEMP VIEW boundaries AS SELECT * FROM {table}")
            real = analyze(con, fips, topic).set_index("tract")
            con.execute("CREATE TEMP TABLE keep AS SELECT * FROM survey WHERE year = 2019")
            con.execute("DELETE FROM survey WHERE year = 2019")
            for area in ("tract10", "group10"):
                con.register("counts", blocks.groupby(area, as_index=False)[[part, total]].sum())
                con.execute(f"INSERT INTO survey SELECT '{topic}', 2019, {area}, {part}, 0, {total}, 0 FROM counts")
            real["converted"] = analyze(con, fips, topic).set_index("tract").pct_2019
            con.execute("DELETE FROM survey WHERE year = 2019; INSERT INTO survey SELECT * FROM keep; DROP TABLE keep")
            return real

        usual, final = both("simple"), both("ours")
        now = blocks.groupby("tract")[[part, total]].sum()
        cut = simple[simple[f"w_{t.weight}"].between(0.01, 0.99)].tract.unique()
        d = pd.DataFrame({"right": 100 * now[part] / now[total], "homes": now[total]}).loc[cut]
        d = d.join(usual[["converted", "survey_margin"]].add_prefix("u_")).join(final)
        d = d[(d.homes >= 50) & (d.result != "no data") & d.u_survey_margin.notna() & (d.survey_margin > 0)]
        e_usual, e_final = (d.u_converted - d.right).abs(), (d.converted - d.right).abs()
        big = d.boundary_margin > 0.1
        out.append((name, topic, len(d), false_alarms(e_usual, d.u_survey_margin / Z, d.u_survey_margin).mean(),
                    false_alarms(e_final, d.survey_margin / Z, d.margin).mean(), (e_final <= d.boundary_margin)[big].sum(), big.sum()))
        con.close()
    return out


if __name__ == "__main__":
    folder, states = sys.argv[1], [find_state(s) for s in sys.argv[2:]]
    for table in {TOPICS[k].table for k in CHECKS}:     # shared by all states, so get these first
        for url in data.SURVEY.values():
            survey_file(url.format(table), folder)
    with ProcessPoolExecutor(3) as ex:
        rows = [r for part in ex.map(check, [(s, folder) for s in states]) for r in part]
    t = pd.DataFrame(rows, columns=["state", "topic", "cut tracts", "usual method %", "realchange %", "in", "of"])
    print("False alarms in tracts made from part of an older tract (should be 10%)\n")
    for by in ("topic", "state"):
        print(t.groupby(by)[["cut tracts", "usual method %", "realchange %"]].mean().round(1).to_string(), "\n")
    print(f"Average: usual method {t['usual method %'].mean():.1f}%, realchange {t['realchange %'].mean():.1f}%")
    print(f"True boundary error inside the predicted 90% margin: {100 * t['in'].sum() / t['of'].sum():.1f}%")
