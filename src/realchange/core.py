"""Compare a state's tracts between the 2015-2019 and 2020-2024 surveys."""
from importlib.resources import files
from statistics import NormalDist

from . import data
from .states import find_state
from .topics import TOPICS

RESULTS = ("increase", "decrease", "can't tell", "no clear change", "no data")


def analyze(con, fips, topic, confidence=90):
    """Run compare.sql on an open database. Returns one row per tract."""
    z = NormalDist().inv_cdf(0.5 + confidence / 200)
    sql = files("realchange").joinpath("compare.sql").read_text(encoding="utf-8")
    return con.execute(sql, {"topic": topic, "state": fips, "weight": TOPICS[topic].weight, "z": z}).df()


def compare(state, topic, confidence=90):
    """Which tracts really changed?

    state       a name or code: "Colorado", "CO" or "08"
    topic       one of realchange.TOPICS, such as "poverty"
    confidence  how sure to be before calling a change real, in percent

    Returns a GeoDataFrame with one row per tract. Percentages, changes and margins are in percentage points.
    """
    _, fips, name = find_state(state)
    if topic not in TOPICS:
        raise ValueError(f"unknown topic: {topic!r} (choose from {', '.join(TOPICS)})")
    if not 50 <= confidence < 100:
        raise ValueError("confidence must be at least 50 and less than 100, such as 90")
    con = data.open_database(topic)
    try:
        table = analyze(con, fips, topic, confidence)
    finally:
        con.close()
    out = data.shapes(fips).merge(table, on="tract", how="left")
    out["result"] = out["result"].fillna("no data")     # on the map, but the survey published nothing
    out = out[[*(c for c in out.columns if c != "geometry"), "geometry"]]
    out.attrs = {"state": name, "topic": topic, "confidence": confidence}
    return out


def summary(result):
    """The result in words."""
    t, conf = TOPICS[result.attrs["topic"]], result.attrs["confidence"]
    n = result["result"].value_counts()
    tested = len(result) - n.get("no data", 0)
    lines = [f"{t.title}, {result.attrs['state']}, 2015-2019 to 2020-2024", "", f"{'all tracts':<16}{len(result):>7,}"]
    lines += [f"{k:<16}{n.get(k, 0):>7,}" for k in RESULTS if k in n]
    lines += ["", f"At {conf:g}% confidence, up to about {tested * (100 - conf) / 100:,.0f} tracts would be marked increase or decrease "
                  "by chance even if nothing had changed."]
    return "\n".join(lines + ([t.note] if t.note else []))
