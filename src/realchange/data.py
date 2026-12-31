"""Get the free Census Bureau files and keep the needed numbers in a small DuckDB database."""
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

import duckdb
import geopandas as gpd

from .topics import TOPICS

WEB = "https://www2.census.gov"
SURVEY = {2019: WEB + "/programs-surveys/acs/summary_file/2019/prototype/5YRData/acsdt5y2019-{}.dat",
          2024: WEB + "/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/acsdt5y2024-{}.dat"}
SHAPES = WEB + "/geo/tiger/GENZ2024/shp/cb_2024_{}_tract_500k.zip"
BOUNDARIES = Path(__file__).with_name("boundaries.parquet")


def home():
    """Where downloads are kept. Set REALCHANGE_HOME to use another folder."""
    folder = Path(os.environ.get("REALCHANGE_HOME", Path.home() / ".realchange"))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def download(url, target, what):
    """Download to a temporary name first, so a broken download is never mistaken for a finished one."""
    part = Path(f"{target}.part")
    try:
        with urllib.request.urlopen(url, timeout=60) as web, open(part, "wb") as f:
            size = web.headers.get("Content-Length")
            print(f"Downloading {what}" + (f" ({int(size) / 1e6:,.0f} MB)" if size else "") + ". This is only needed once.", file=sys.stderr)
            shutil.copyfileobj(web, f, 1 << 20)
        if size and part.stat().st_size != int(size):
            raise OSError("the download was cut short")
        part.replace(target)
    except OSError as e:
        raise OSError(f"could not download {url} ({e}). Check your internet connection and try again.") from e
    finally:
        part.unlink(missing_ok=True)


def prepare(con):
    """Create the tables if this is a new database."""
    con.execute("""CREATE TABLE IF NOT EXISTS survey (topic VARCHAR, year INTEGER, area VARCHAR,
                   part DOUBLE, part_var DOUBLE, total DOUBLE, total_var DOUBLE)""")


def load_survey(con, topic, year, file):
    """Add one topic and year to the database: tracts (11 digits) and block groups (12 digits) only."""
    t = TOPICS[topic]
    name = t.table.upper()
    count = lambda lines: " + ".join(f"greatest({name}_E{k:03d}, 0)" for k in lines)
    # Published margins are 90%: dividing by 1.645 gives the standard error. -555555555 marks an exact figure.
    var = lambda lines: " + ".join(f"power(CASE {name}_M{k:03d} WHEN -555555555 THEN 0 ELSE if({name}_M{k:03d} < 0, NULL, {name}_M{k:03d}) END / 1.645, 2)" for k in lines)
    con.execute(f"""INSERT INTO survey
        SELECT '{topic}', {year}, split_part(GEO_ID, 'US', 2), {count(t.part)}, {var(t.part)}, {count(t.total)}, {var(t.total)}
        FROM read_csv(?, delim = '|', header = true)
        WHERE left(GEO_ID, 9) IN ('1400000US', '1500000US')""", [str(file)])


def add_missing(con, topic):
    """Download whatever the topic still needs. Topics from the same survey table are loaded together."""
    table = TOPICS[topic].table
    for year, url in SURVEY.items():
        have = {r[0] for r in con.execute("SELECT DISTINCT topic FROM survey WHERE year = ?", [year]).fetchall()}
        if topic in have:
            continue
        with tempfile.TemporaryDirectory(dir=home()) as tmp:
            file = Path(tmp) / "table.dat"
            download(url.format(table), file, f"the {year - 4}-{year} survey table")
            for k, t in TOPICS.items():
                if t.table == table and k not in have:
                    load_survey(con, k, year, file)


def open_database(topic):
    """The database, with the given topic loaded for both years."""
    file = home() / "surveys.duckdb"
    try:
        con = duckdb.connect(str(file))
    except duckdb.Error as e:
        raise OSError(f"could not open {file}. If realchange is running somewhere else, wait for it to finish. "
                      "If not, the file is damaged: delete it and run this again.") from e
    try:
        prepare(con)
        add_missing(con, topic)
        path = BOUNDARIES.as_posix().replace("'", "''")
        con.execute(f"CREATE TEMP VIEW boundaries AS SELECT * FROM read_parquet('{path}')")
        return con
    except BaseException:
        con.close()
        raise


def shapes(fips):
    """Tract shapes for one state."""
    file = home() / f"tracts_{fips}.zip"
    if not file.exists():
        download(SHAPES.format(fips), file, "the state's tract map")
    try:
        tracts = gpd.read_file(file)
    except Exception as e:
        raise OSError(f"could not read {file}. Delete it and run this again.") from e
    return tracts[["GEOID", "NAMELSAD", "NAMELSADCO", "geometry"]].rename(
        columns={"GEOID": "tract", "NAMELSAD": "name", "NAMELSADCO": "county"})
