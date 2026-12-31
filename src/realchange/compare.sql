-- Did each tract's percentage really change?
-- Inputs:  survey      one row per topic, year and area: the counts and their sampling variances
--          boundaries  which old areas make up each of today's tracts, and how much of each old area belongs to it
-- Settings: $topic, $state (two-digit code), $weight ('people' or 'homes'), $z (1.645 for 90% confidence)

WITH old AS (
    SELECT * FROM survey WHERE topic = $topic AND year = 2019 AND left(area, 2) = $state
),
new AS (
    SELECT * FROM survey WHERE topic = $topic AND year = 2024 AND left(area, 2) = $state AND length(area) = 11
),

-- How different are neighborhoods in this state? 0 = all alike, 1 = completely separated.
statewide AS (
    SELECT sum(part) / sum(total) AS state_p,
           coalesce(var_samp(part / total) / nullif(state_p * (1 - state_p), 0), 0) AS separation
    FROM old
    WHERE length(area) = 12 AND total >= 50
),

-- Each old area's contribution to each of today's tracts.
-- When only a share w moves, the people who moved may differ from those who stayed. That is the boundary error.
pieces AS (
    SELECT b.tract, b.w,
           o.part * b.w  AS part,   o.part_var  * b.w * b.w AS part_var,
           o.total * b.w AS total,  o.total_var * b.w * b.w AS total_var,
           (o.part + 2 * s.state_p) / (o.total + 2) AS area_p,
           power(o.total * b.w * (1 - b.w), 2) * s.separation * area_p * (1 - area_p) AS boundary_var
    FROM (SELECT source, tract, CASE $weight WHEN 'homes' THEN w_homes ELSE w_people END AS w FROM boundaries) AS b
    JOIN old AS o ON o.area = b.source
    CROSS JOIN statewide AS s
    WHERE b.w > 0
),
earlier AS (
    SELECT tract, sum(part) AS part, sum(part_var) AS part_var, sum(total) AS total, sum(total_var) AS total_var,
           sqrt(sum(boundary_var)) / nullif(sum(total), 0) AS boundary_se
    FROM pieces GROUP BY tract
),

-- Percentages and their standard errors (Census Bureau ACS handbook, chapter 8).
-- At exactly 0% or 100% the usual formula can give no error at all, so the handbook's larger one is used instead.
both_years AS (
    SELECT n.area AS tract,
           e.part / nullif(e.total, 0) AS p_old,
           n.part / nullif(n.total, 0) AS p_new,
           e.part_var - p_old * p_old * e.total_var AS v_old,
           n.part_var - p_new * p_new * n.total_var AS v_new,
           (CASE WHEN v_old > 0 THEN v_old ELSE e.part_var + p_old * p_old * e.total_var END) / (e.total * e.total)
         + (CASE WHEN v_new > 0 THEN v_new ELSE n.part_var + p_new * p_new * n.total_var END) / (n.total * n.total) AS survey_var,
           e.boundary_se,
           coalesce(e.total, 0) >= 50 AND coalesce(n.total, 0) >= 50 AS enough
    FROM new AS n LEFT JOIN earlier AS e ON e.tract = n.area
),
answer AS (
    SELECT *, 100 * (p_new - p_old) AS change,
           100 * $z * sqrt(survey_var) AS survey_margin,
           100 * $z * boundary_se AS boundary_margin,
           sqrt(survey_margin * survey_margin + boundary_margin * boundary_margin) AS margin
    FROM both_years
)
SELECT tract,
       CASE WHEN NOT enough OR margin IS NULL   THEN 'no data'
            WHEN abs(change) <= survey_margin   THEN 'no clear change'
            WHEN abs(change) <= margin          THEN 'can''t tell'
            WHEN change > 0                     THEN 'increase'
            ELSE 'decrease' END AS result,
       100 * p_old AS pct_2019,
       100 * p_new AS pct_2024,
       CASE WHEN result <> 'no data' THEN change END AS change,
       CASE WHEN result <> 'no data' THEN margin END AS margin,
       CASE WHEN result <> 'no data' THEN survey_margin END AS survey_margin,
       CASE WHEN result <> 'no data' THEN boundary_margin END AS boundary_margin
FROM answer
ORDER BY tract
