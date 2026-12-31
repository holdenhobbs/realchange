"""Command line: realchange Colorado poverty"""
import argparse
import sys
from pathlib import Path

from .core import compare, summary
from .topics import TOPICS


def build_parser():
    p = argparse.ArgumentParser(
        prog="realchange", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Did a neighborhood really change, or is it just survey noise?\nCompares census tracts between the 2015-2019 and 2020-2024 surveys.",
        epilog="topics:\n" + "\n".join(f"  {k:<12} {t.title}" for k, t in TOPICS.items()))
    p.add_argument("state", help='name or code, such as Colorado, "New York" or CO')
    p.add_argument("topic", choices=TOPICS, metavar="topic", help="one of the topics below")
    p.add_argument("-o", "--output", help="a .gpkg map or a .csv table (default: STATE_TOPIC.gpkg)")
    p.add_argument("--confidence", type=float, default=90, help="how sure to be, in percent (default: 90)")
    p.add_argument("--overwrite", action="store_true", help="replace the output file if it exists")
    return p


def write(result, out):
    """Write to a temporary name first, so a failure never damages an earlier result."""
    part = out.with_name(f"{out.stem}.partial{out.suffix}")
    try:
        part.unlink(missing_ok=True)
        if out.suffix.lower() == ".csv":
            result.drop(columns="geometry").round(2).to_csv(part, index=False)
        else:
            result.to_file(part, layer="tracts", driver="GPKG")
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)


def main(argv=None):
    args = build_parser().parse_args(argv)
    out = Path(args.output or f"{args.state}_{args.topic}.gpkg".replace(" ", "_"))
    try:
        if out.suffix.lower() not in (".gpkg", ".csv"):
            raise ValueError("--output must end in .gpkg or .csv")
        if not out.absolute().parent.is_dir():
            raise ValueError(f"the folder {out.absolute().parent} does not exist")
        if out.exists() and not args.overwrite:
            raise ValueError(f"{out} already exists; use --overwrite to replace it")
        result = compare(args.state, args.topic, args.confidence)
        write(result, out)
    except (ValueError, OSError) as e:
        print(f"realchange: {e}", file=sys.stderr)
        return 2
    print(summary(result))
    print(f"\nSaved to {out}")
    return 0
