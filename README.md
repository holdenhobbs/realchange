# realchange

Find which U.S. census tracts really changed between the 2015-2019 and 2020-2024 surveys, and which only look like it.

![Denver census tracts, colored by whether the share of adults with a bachelor's degree really changed](docs/example.png)

Tract numbers from the American Community Survey (ACS) have margins of error, and many tract boundaries were redrawn in 2020. realchange accounts for both, and downloads the free census data for you.

## Installation

```
pip install https://github.com/holdenhobbs/realchange/archive/refs/heads/main.zip
```

## Usage

Pick any state and [topic](#topics):

```
realchange Texas poverty
```

This saves `Texas_poverty.gpkg`, a map layer that opens in ArcGIS Pro or QGIS. Color it by the `result` field.

If Windows can't find `realchange`, use `python -m realchange` instead.

Or from Python:

```python
from realchange import compare, summary

result = compare("Texas", "poverty")      # a GeoDataFrame, one row per tract
print(summary(result))
```

The first run for each topic downloads 50 to 390 MB. Later runs take seconds.

## Results

| Result | Meaning |
|---|---|
| increase, decrease | the change is bigger than its margin of error |
| can't tell | it would look real if you ignored the boundary change |
| no clear change | too small to tell apart from survey noise |
| no data | fewer than 50 people or homes, or nothing to compare with |

At the usual 90% confidence, about 1 in 10 tracts with no change will still be marked by chance. To act on single tracts, use `--confidence 99`.

## Topics

| Topic | What it measures |
|---|---|
| `poverty` | people below the poverty line |
| `renters` | homes that are rented |
| `rent_burden` | renters paying 30% or more of their income in rent |
| `college` | adults 25 and older with a bachelor's degree or higher |
| `no_car` | homes without a vehicle |
| `over_65` | people 65 and older |
| `under_18` | people under 18 |

## Accuracy

In tracts with redrawn boundaries where nothing had changed, the usual method marked 21% as changed. realchange marked 10%, which is what chance alone gives. This was tested on three states it wasn't developed on.

See [the details](docs/details.md) for the full test, the method and what the output columns mean.

## Limitations

- Poverty, rent burden, college and vehicles can't be checked against block counts, so their boundary margins are informed estimates.
- The 2020 survey year was disrupted by the pandemic.
- It covers the 50 states and Washington, D.C.

## License

MIT. Data: U.S. Census Bureau. This project is not endorsed or certified by the Census Bureau.
