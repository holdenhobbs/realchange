import duckdb
import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from realchange import core, data, summary
from realchange.cli import main
from realchange.states import find_state
from realchange.topics import TOPICS

A, B, C, D, E = (f"0800100000{k}" for k in range(1, 6))
GROUPS = [B + str(k) for k in range(1, 5)]


@pytest.fixture
def con():
    """Tract A is untouched. B is divided: its group 1 goes to B, group 4 to C, and group 2 is itself cut in half."""
    con = duckdb.connect()
    data.prepare(con)
    links = [(A, A, 1, 1), (GROUPS[0], B, 1, 1), (GROUPS[1], B, .5, .5), (GROUPS[1], C, .5, .5), (GROUPS[3], C, 1, 1), (D, D, 1, 1)]
    con.register("links", pd.DataFrame(links, columns=["source", "tract", "w_people", "w_homes"]))
    con.execute("CREATE VIEW boundaries AS SELECT * FROM links")
    return con


def add(con, year, area, part, total, se=0.0, topic="renters"):
    con.execute("INSERT INTO survey VALUES (?, ?, ?, ?, ?, ?, ?)", [topic, year, area, part, se ** 2, total, 0])


def fill(con):
    add(con, 2019, A, 200, 1000, 20), add(con, 2024, A, 500, 1000, 20)
    for g, part in zip(GROUPS, (10, 50, 0, 90)):
        add(con, 2019, g, part, 100, 1)
    add(con, 2024, B, 35, 150, 1), add(con, 2024, C, 115, 150, 1)
    add(con, 2019, D, 5, 20, 1), add(con, 2024, D, 9, 20, 1)        # too few homes
    add(con, 2024, E, 50, 100, 1)                                   # nothing to compare with
    return core.analyze(con, "08", "renters").set_index("tract")


def test_percentages_margins_and_results(con):
    r = fill(con)
    a = r.loc[A]
    assert (a.pct_2019, a.pct_2024, a.change, a.result) == (20, 50, pytest.approx(30), "increase")
    assert a.margin == pytest.approx(1.645 * 100 * (2 * 0.02 ** 2) ** 0.5, rel=1e-3) and a.boundary_margin == 0
    assert r.loc[D].result == r.loc[E].result == "no data" and r.loc[[D, E], ["change", "margin"]].isna().all(axis=None)


def test_cut_areas_are_divided_and_get_a_boundary_margin(con):
    r = fill(con)
    assert r.loc[B].pct_2019 == pytest.approx(100 * (10 + 25) / 150) and r.loc[C].pct_2019 == pytest.approx(100 * (90 + 25) / 150)
    assert r.loc[B].boundary_margin > 5 and r.loc[B].margin > r.loc[B].survey_margin


def test_boundary_margin_uses_the_local_percentage(con):
    """Group 2 is cut in half. If nearly all its homes are rented, the two halves can't differ much."""
    fill(con)
    margins = []
    for part in (50, 99):
        con.execute("UPDATE survey SET part = ? WHERE year = 2019 AND area = ?", [part, GROUPS[1]])
        sep = con.execute("SELECT var_samp(part / total) / (sum(part) / sum(total) * (1 - sum(part) / sum(total))) FROM survey WHERE year = 2019 AND length(area) = 12").fetchone()[0]
        margins.append(core.analyze(con, "08", "renters").set_index("tract").boundary_margin[B] / sep ** .5)
    assert margins[1] < 0.5 * margins[0]


def test_a_tract_where_everyone_rents_still_has_survey_error(con):
    con.execute("INSERT INTO survey VALUES ('renters', 2019, ?, 900, 400, 900, 400), ('renters', 2024, ?, 895, 400, 900, 400)", [A, A])
    con.execute("INSERT INTO survey VALUES ('renters', 2019, ?, 30, 1, 100, 1), ('renters', 2019, ?, 60, 1, 100, 1)", GROUPS[:2])
    a = core.analyze(con, "08", "renters").set_index("tract").loc[A]
    assert a.survey_margin > 3 and a.result == "no clear change"


def test_change_smaller_than_the_boundary_error_is_cant_tell(con):
    fill(con)
    con.execute("UPDATE survey SET part = 45 WHERE year = 2024 AND area = ?", [B])
    b = core.analyze(con, "08", "renters").set_index("tract").loc[B]
    assert b.survey_margin < abs(b.change) < b.margin and b.result == "can't tell"


def test_higher_confidence_means_wider_margins(con):
    fill(con)
    low, high = (core.analyze(con, "08", "renters", c).set_index("tract").margin[A] for c in (90, 99))
    assert high / low == pytest.approx(2.576 / 1.645, rel=1e-3)


def test_other_states_and_topics_stay_out(con):
    fill(con)
    add(con, 2024, "09001000001", 1, 100), add(con, 2024, A, 1, 100, topic="poverty")
    assert len(core.analyze(con, "08", "renters")) == 5


def test_survey_file_is_read_correctly(con, tmp_path):
    head = "GEO_ID|" + "|".join(f"C17002_{k}00{n}" for n in range(1, 9) for k in "EM")
    row = lambda geo, values: geo + "|" + "|".join(map(str, values))
    f = tmp_path / "t.dat"
    f.write_text("\n".join([head, row(f"1400000US{A}", [100, 16.45, 10, 3.29, 20, -555555555] + [0, 5] * 5),
                            row("0400000US08", [1] * 16), row(f"1500000US{B}1", [100, -222222222] + [1, 1] * 7)]))
    data.load_survey(con, "poverty", 2024, f)
    assert con.execute("SELECT * FROM survey ORDER BY area").fetchall() == [
        ("poverty", 2024, A, 30, pytest.approx(4), 100, pytest.approx(100)),
        ("poverty", 2024, B + "1", 2, pytest.approx(2 / 1.645 ** 2), 100, None)]


def test_boundary_table_is_complete():
    b = duckdb.read_parquet(str(data.BOUNDARIES)).df()
    for w in ("w_people", "w_homes"):
        t = b.groupby("source")[w].sum()
        assert (t - 1).abs().lt(1e-4).all()
    assert not b.duplicated(["source", "tract"]).any() and b.tract.str[:2].nunique() == 51


def test_states_and_bad_input():
    assert find_state("new york") == find_state("NY") == find_state("36") and find_state("New_York")[1] == "36"
    with pytest.raises(ValueError, match="unknown state"):
        core.compare("Narnia", "renters")
    with pytest.raises(ValueError, match="unknown topic"):
        core.compare("CO", "cats")
    with pytest.raises(ValueError, match="confidence"):
        core.compare("CO", "renters", 0.9)


@pytest.fixture
def offline(con, monkeypatch):
    fill(con)
    monkeypatch.setattr(data, "open_database", lambda topic: con)
    tracts = gpd.GeoDataFrame({"tract": [A, B, C, D, E, "08001999999"], "name": "Tract", "county": "Adams County"},
                              geometry=[box(k, 0, k + 1, 1) for k in range(6)], crs=4269)
    monkeypatch.setattr(data, "shapes", lambda fips: tracts)


def test_command_line_map(offline, tmp_path, capsys):
    out = tmp_path / "map.gpkg"
    assert main(["CO", "renters", "-o", str(out)]) == 0
    assert "increase" in capsys.readouterr().out and len(gpd.read_file(out)) == 6
    assert gpd.read_file(out).set_index("tract").result["08001999999"] == "no data"
    assert main(["CO", "renters", "-o", str(out)]) == 2 and "already exists" in capsys.readouterr().err
    assert not list(tmp_path.glob("*.partial*"))


def test_command_line_table(offline, tmp_path):
    out = tmp_path / "table.csv"
    assert main(["CO", "renters", "-o", str(out)]) == 0
    assert list(pd.read_csv(out, dtype={"tract": str}).tract) == [A, B, C, D, E, "08001999999"]


def test_bad_output_is_refused_before_any_work(tmp_path, capsys):
    assert main(["CO", "renters", "-o", str(tmp_path / "x.shp")]) == 2
    assert main(["CO", "renters", "-o", str(tmp_path / "missing" / "x.csv")]) == 2


def test_summary_says_how_many_could_be_chance(offline):
    text = summary(core.compare("CO", "renters"))
    assert text.startswith(TOPICS["renters"].title + ", Colorado") and "by chance" in text


def test_topics_from_one_table_are_downloaded_together(monkeypatch, tmp_path):
    monkeypatch.setenv("REALCHANGE_HOME", str(tmp_path / "it's here"))
    urls = []

    def fake(url, target, what):
        urls.append(url)
        lines = "|".join(f"B01001_{k}{n:03d}" for n in range(1, 50) for k in "EM")
        target.write_text(f"GEO_ID|{lines}\n1400000US{A}|" + "|".join(["5"] * 98))

    monkeypatch.setattr(data, "download", fake)
    data.open_database("over_65").close(), data.open_database("under_18").close()
    assert len(urls) == 2


def test_damaged_database_gives_a_clear_message(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("REALCHANGE_HOME", str(tmp_path))
    (tmp_path / "surveys.duckdb").write_bytes(b"not a database" * 1000)
    assert main(["CO", "renters", "-o", str(tmp_path / "x.csv")]) == 2 and "delete it" in capsys.readouterr().err
