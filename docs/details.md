# realchange: details

## Output columns

| Column | Meaning |
|---|---|
| `tract` | the Census Bureau's tract code; import it as text in Excel, or it loses its leading zero |
| `pct_2019`, `pct_2024` | the percentage in each survey, both for today's tract |
| `change` | the difference, in percentage points |
| `margin` | the margin of error of the change |
| `survey_margin`, `boundary_margin` | the two parts of that margin |

## Files

For a table instead of a map, add `-o` and a name ending in `.csv`, such as `-o texas.csv`. Downloads are kept in a folder named `.realchange` in your home folder, which you can delete at any time.

## How it works

If a tract was not redrawn, its old number is used as is. If it was, realchange rebuilds the old number from block groups, the smaller areas inside a tract. When a block group was itself cut in two, it is divided by where people lived in the 2010 census. The people on one side of that cut may differ from those on the other, so it adds a boundary margin. That margin is larger when more people were moved, and when neighborhoods in the state differ more from each other.

The whole calculation is one SQL file, [compare.sql](../src/realchange/compare.sql), run by DuckDB.

## Does it work?

The 2010 census counted people block by block, so the right answer for today's tracts is known. We used that to test tracts made from only part of an older tract. The survey's own error comes from its published margins. If nothing had changed, 10% should be marked by chance.

| | Marked as changed when nothing changed |
|---|---|
| Usual method: divide the old tract by population, use only the survey's margin | 21% |
| realchange | 10% |

This is the average for Georgia, Ohio and Minnesota across five measures. The method was developed on Colorado and Arizona, which gave the same result. The true boundary error was inside the predicted 90% margin 90% of the time.

[check_accuracy.py](../scripts/check_accuracy.py) repeats this test, and [build_boundaries.py](../scripts/build_boundaries.py) rebuilds the boundary table.

## Limits

- The test covers renters, age, race and Hispanic origin. Poverty, rent burden, college and vehicles have no block counts to test against, so for those the boundary margin is an informed estimate. `rent_burden` is the least certain, because cut areas are divided by all homes, not only rented ones.
- It assumes people were spread within each block group as they were in 2010. Areas where nobody lived in 2010 are divided by land instead.
- Race, Hispanic origin and internet access are left out because the survey's questions changed. Income is not included yet.
- The Census Bureau advises caution with surveys that include 2020, because the pandemic disrupted that year's data collection.
- It covers the 50 states and Washington, D.C.
