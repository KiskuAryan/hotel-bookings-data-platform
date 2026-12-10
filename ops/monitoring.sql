/* =============================================================================
   Pipeline health checks. Run in Snowsight (any role that can read RAW, e.g. LOADER).
   These are the first queries to run when something looks wrong. See RUNBOOK.md.
   ============================================================================= */

-- 1. Latest run per pipeline: is anything stuck in 'running' or failing right now?
SELECT pipeline, partition_key, status, rows_loaded, started_at,
       DATEDIFF('second', started_at, COALESCE(finished_at, CURRENT_TIMESTAMP())) AS seconds,
       error_message
FROM RAW.OPS.PIPELINE_RUNS
QUALIFY ROW_NUMBER() OVER (PARTITION BY pipeline ORDER BY started_at DESC) <= 5
ORDER BY pipeline, started_at DESC;

-- 2. Failures in the last 7 days, newest first
SELECT started_at, pipeline, partition_key, error_message
FROM RAW.OPS.PIPELINE_RUNS
WHERE status = 'failed' AND started_at >= DATEADD('day', -7, CURRENT_TIMESTAMP())
ORDER BY started_at DESC;

-- 3. Days that failed and were never successfully re-run (need action)
SELECT partition_key, COUNT(*) AS failed_attempts, MAX(started_at) AS last_attempt
FROM RAW.OPS.PIPELINE_RUNS r
WHERE pipeline = 'bookings' AND status = 'failed'
  AND NOT EXISTS (SELECT 1 FROM RAW.OPS.PIPELINE_RUNS s
                  WHERE s.pipeline = 'bookings' AND s.status = 'success'
                    AND s.partition_key = r.partition_key)
GROUP BY partition_key
ORDER BY partition_key;

-- 4. Gaps: arrival dates between the first and last loaded day that have no data
WITH loaded AS (
    SELECT DISTINCT TRY_TO_DATE(partition_key) AS day
    FROM RAW.OPS.PIPELINE_RUNS WHERE pipeline = 'bookings' AND status = 'success'
), calendar AS (
    SELECT DATEADD('day', SEQ4(), (SELECT MIN(day) FROM loaded)) AS day
    FROM TABLE(GENERATOR(ROWCOUNT => 1000))
)
SELECT c.day AS missing_day
FROM calendar c LEFT JOIN loaded l ON c.day = l.day
WHERE c.day <= (SELECT MAX(day) FROM loaded) AND l.day IS NULL
ORDER BY 1;

-- 5. Reconciliation: rows in the table vs rows the last successful run reported, per file
WITH last_success AS (
    SELECT partition_key, rows_loaded
    FROM RAW.OPS.PIPELINE_RUNS
    WHERE pipeline = 'bookings' AND status = 'success'
    QUALIFY ROW_NUMBER() OVER (PARTITION BY partition_key ORDER BY started_at DESC) = 1
), in_table AS (
    SELECT REGEXP_SUBSTR(_source_file, '\\d{4}-\\d{2}-\\d{2}') AS partition_key, COUNT(*) AS row_count
    FROM RAW.BOOKINGS.HOTEL_BOOKINGS
    GROUP BY 1
)
SELECT COALESCE(s.partition_key, t.partition_key) AS partition_key,
       s.rows_loaded AS reported, t.row_count AS in_table
FROM last_success s FULL OUTER JOIN in_table t ON s.partition_key = t.partition_key
WHERE s.rows_loaded IS DISTINCT FROM t.row_count
ORDER BY 1;   -- expect no rows

-- 6. Daily volume: sudden drops or spikes in rows per day
SELECT TRY_TO_DATE(partition_key) AS day, rows_loaded,
       AVG(rows_loaded) OVER (ORDER BY TRY_TO_DATE(partition_key) ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING) AS avg_prev_7_days
FROM RAW.OPS.PIPELINE_RUNS
WHERE pipeline = 'bookings' AND status = 'success'
QUALIFY ROW_NUMBER() OVER (PARTITION BY partition_key ORDER BY started_at DESC) = 1
ORDER BY day DESC
LIMIT 30;
