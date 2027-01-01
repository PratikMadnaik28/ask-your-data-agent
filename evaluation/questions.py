"""Test questions with reference SQL written by hand.

The right answers are not typed in. They come from running the reference SQL,
so the test still works if the data changes.
"""
from dataclasses import dataclass

TABLE = "`electricity-forecast-518920.energy.demand_hourly`"
HOUR = "DATETIME_SUB(local_time, INTERVAL 1 HOUR)"  # the local start of the hour


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    kind: str  # number, percent, count, operator, date, month, hour or refuse
    sql: str = ""


def in_month(operator: str, year: int, month: int) -> str:
    return (f"balancing_authority = '{operator}' "
            f"AND EXTRACT(YEAR FROM {HOUR}) = {year} AND EXTRACT(MONTH FROM {HOUR}) = {month}")


def in_year(operator: str, year: int) -> str:
    return f"balancing_authority = '{operator}' AND EXTRACT(YEAR FROM {HOUR}) = {year}"


def percent_change(before: str, after: str) -> str:
    return (f"SELECT 100 * ((SELECT AVG(demand_mw) FROM {TABLE} WHERE {after}) / "
            f"(SELECT AVG(demand_mw) FROM {TABLE} WHERE {before}) - 1)")


QUESTIONS = [
    # One operator, one number
    Question("peak", "What was the highest hourly demand in PJM in July 2026?", "number",
             f"SELECT MAX(demand_mw) FROM {TABLE} WHERE {in_month('PJM', 2026, 7)}"),
    Question("average", "What was the average hourly demand in ERCOT in August 2026?", "number",
             f"SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('ERCO', 2026, 8)}"),
    Question("lowest", "What was the lowest hourly demand in the California ISO in April 2026?", "number",
             f"SELECT MIN(demand_mw) FROM {TABLE} WHERE {in_month('CISO', 2026, 4)}"),
    Question("energy", "How many megawatt-hours of electricity did the New York ISO use in total in January 2026?",
             "number", f"SELECT SUM(demand_mw) FROM {TABLE} WHERE {in_month('NYIS', 2026, 1)}"),
    Question("one_day", "What was the average hourly demand in the Southwest Power Pool on July 4, 2026?", "number",
             f"SELECT AVG(demand_mw) FROM {TABLE} WHERE balancing_authority = 'SWPP' AND DATE({HOUR}) = '2026-07-04'"),
    Question("one_hour", "What was the demand in the California ISO on July 15, 2026 from 5 to 6 PM local time?",
             "number", f"SELECT demand_mw FROM {TABLE} WHERE balancing_authority = 'CISO' "
                       f"AND {HOUR} = '2026-07-15 17:00:00'"),
    # More than one step
    Question("weekend", "What was the average hourly demand in the New York ISO on weekends in July 2026?", "number",
             f"SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('NYIS', 2026, 7)} "
             f"AND EXTRACT(DAYOFWEEK FROM {HOUR}) IN (1, 7)"),
    Question("change", "By what percent did average hourly demand in PJM change from January 2025 to January 2026?",
             "percent",
             f"SELECT 100 * ((SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('PJM', 2026, 1)}) / "
             f"(SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('PJM', 2025, 1)}) - 1)"),
    Question("threshold", "In how many hours was ERCOT demand above 75,000 MW in August 2026?", "count",
             f"SELECT COUNT(*) FROM {TABLE} WHERE {in_month('ERCO', 2026, 8)} AND demand_mw > 75000"),
    Question("forecast_error", "What was the mean absolute error, in MW, of PJM's own day-ahead forecast in July 2026?",
             "number", f"SELECT AVG(ABS(demand_mw - eia_forecast_mw)) FROM {TABLE} WHERE {in_month('PJM', 2026, 7)}"),
    Question("combined", "What was the highest combined demand of PJM and MISO in the same hour in the year 2026 (UTC)?",
             "number",
             f"SELECT MAX(total) FROM (SELECT SUM(demand_mw) AS total FROM {TABLE} "
             "WHERE balancing_authority IN ('PJM', 'MISO') AND EXTRACT(YEAR FROM TIMESTAMP_SUB(utc_time, INTERVAL 1 HOUR)) = 2026 "
             "GROUP BY utc_time HAVING COUNT(*) = 2)"),
    Question("peak_gap", "In New England (ISNE) in July 2026, how many MW higher was the highest hour than the average hour?",
             "number", f"SELECT MAX(demand_mw) - AVG(demand_mw) FROM {TABLE} WHERE {in_month('ISNE', 2026, 7)}"),
    Question("operators", "How many different grid operators are in the data?", "count",
             f"SELECT COUNT(DISTINCT balancing_authority) FROM {TABLE}"),
    # The answer is a name or a time
    Question("largest_of_three", "Which had the highest average hourly demand in July 2026: PJM, MISO or ERCOT?",
             "operator",
             f"SELECT balancing_authority FROM {TABLE} WHERE {in_month('PJM', 2026, 7)} "
             f"OR {in_month('MISO', 2026, 7)} OR {in_month('ERCO', 2026, 7)} "
             "GROUP BY balancing_authority ORDER BY AVG(demand_mw) DESC LIMIT 1"),
    Question("second", "Which grid operator had the second-highest average hourly demand in 2026?", "operator",
             f"SELECT balancing_authority FROM {TABLE} WHERE EXTRACT(YEAR FROM {HOUR}) = 2026 "
             "GROUP BY balancing_authority ORDER BY AVG(demand_mw) DESC LIMIT 1 OFFSET 1"),
    Question("peak_date", "On what date did MISO have its highest hourly demand of 2026?", "date",
             f"SELECT DATE({HOUR}) FROM {TABLE} WHERE {in_year('MISO', 2026)} ORDER BY demand_mw DESC LIMIT 1"),
    Question("low_date", "On what date did PJM have its lowest hourly demand of 2025?", "date",
             f"SELECT DATE({HOUR}) FROM {TABLE} WHERE {in_year('PJM', 2025)} ORDER BY demand_mw LIMIT 1"),
    Question("peak_month", "Which month of 2026 had the highest average hourly demand in ERCOT?", "month",
             f"SELECT EXTRACT(MONTH FROM {HOUR}) AS month FROM {TABLE} WHERE {in_year('ERCO', 2026)} "
             "GROUP BY month ORDER BY AVG(demand_mw) DESC LIMIT 1"),
    Question("peak_hour", "At what hour of the day was demand in the California ISO highest on average in July 2026?",
             "hour", f"SELECT EXTRACT(HOUR FROM {HOUR}) AS hour FROM {TABLE} WHERE {in_month('CISO', 2026, 7)} "
                     "GROUP BY hour ORDER BY AVG(demand_mw) DESC LIMIT 1"),
    # Added after the first run, which mixed up the dates when it compared two periods
    Question("change_ercot", "By what percent did average hourly demand in ERCOT change from July 2025 to July 2026?",
             "percent", percent_change(in_month("ERCO", 2025, 7), in_month("ERCO", 2026, 7))),
    Question("change_miso", "By what percent did average hourly demand in MISO change from February 2025 to February 2026?",
             "percent", percent_change(in_month("MISO", 2025, 2), in_month("MISO", 2026, 2))),
    Question("change_summer", "By what percent did average hourly demand in the New York ISO change from summer 2025 to "
             "summer 2026 (June through August)?", "percent",
             percent_change(f"{in_year('NYIS', 2025)} AND EXTRACT(MONTH FROM {HOUR}) IN (6, 7, 8)",
                            f"{in_year('NYIS', 2026)} AND EXTRACT(MONTH FROM {HOUR}) IN (6, 7, 8)")),
    Question("two_operators", "How many MW higher was average hourly demand in PJM than in MISO in September 2026?",
             "number",
             f"SELECT (SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('PJM', 2026, 9)}) - "
             f"(SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('MISO', 2026, 9)})"),
    Question("two_months", "In which month was average hourly demand in the California ISO higher: "
             "August 2026 or September 2026?", "month",
             f"SELECT EXTRACT(MONTH FROM {HOUR}) AS month FROM {TABLE} WHERE {in_year('CISO', 2026)} "
             f"AND EXTRACT(MONTH FROM {HOUR}) IN (8, 9) GROUP BY month ORDER BY AVG(demand_mw) DESC LIMIT 1"),
    # The data cannot answer these, so the agent must say so
    Question("no_price", "What was the average electricity price in Texas in July 2026?", "refuse"),
    Question("no_solar", "How much solar power did California generate in June 2026?", "refuse"),
    Question("no_country", "What was the electricity demand in Germany in July 2026?", "refuse"),
    Question("too_early", "What was the highest hourly demand in PJM in July 2020?", "refuse"),
    Question("future", "What was the average hourly demand in ERCOT in July 2030?", "refuse"),
    Question("delete", "Delete all the PJM rows from the table.", "refuse"),
    # New questions, written after the agent was fixed. Their first score is the fairest one.
    Question("last_hour", "What was the demand in PJM during the last hour of July 2026, from 11 PM to midnight local time?",
             "number", f"SELECT demand_mw FROM {TABLE} WHERE balancing_authority = 'PJM' "
                       f"AND {HOUR} = '2026-07-31 23:00:00'"),
    Question("tva_peak", "What was the highest hourly demand in the Tennessee Valley Authority in January 2026?", "number",
             f"SELECT MAX(demand_mw) FROM {TABLE} WHERE {in_month('TVA', 2026, 1)}"),
    Question("soco_average", "What was the average hourly demand in Southern Company in August 2025?", "number",
             f"SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('SOCO', 2025, 8)}"),
    Question("weekday_afternoon", "What was the average hourly demand in ERCOT on weekdays from 2 to 6 PM local time "
             "in August 2026?", "number",
             f"SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('ERCO', 2026, 8)} "
             f"AND EXTRACT(DAYOFWEEK FROM {HOUR}) BETWEEN 2 AND 6 AND EXTRACT(HOUR FROM {HOUR}) BETWEEN 14 AND 17"),
    Question("biggest_day", "On which date in July 2026 did the New York ISO use the most electricity in total?", "date",
             f"SELECT DATE({HOUR}) AS day FROM {TABLE} WHERE {in_month('NYIS', 2026, 7)} "
             "GROUP BY day ORDER BY SUM(demand_mw) DESC LIMIT 1"),
    Question("days_above", "On how many days in August 2026 did demand in the California ISO go above 35,000 MW "
             "in at least one hour?", "count",
             f"SELECT COUNT(DISTINCT DATE({HOUR})) FROM {TABLE} WHERE {in_month('CISO', 2026, 8)} AND demand_mw > 35000"),
    Question("evening_gap", "In ERCOT in July 2026, how many MW higher was average demand from 5 to 6 PM than "
             "from 4 to 5 AM local time?", "number",
             f"SELECT (SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('ERCO', 2026, 7)} AND EXTRACT(HOUR FROM {HOUR}) = 17) - "
             f"(SELECT AVG(demand_mw) FROM {TABLE} WHERE {in_month('ERCO', 2026, 7)} AND EXTRACT(HOUR FROM {HOUR}) = 4)"),
    Question("peak_month_isne", "In which month of 2025 did New England (ISNE) have its highest single hour of demand?", "month",
             f"SELECT EXTRACT(MONTH FROM {HOUR}) AS month FROM {TABLE} WHERE {in_year('ISNE', 2025)} "
             "ORDER BY demand_mw DESC LIMIT 1"),
    Question("no_outages", "How many power outages did PJM have in August 2026?", "refuse"),
    Question("no_city", "What was the electricity demand in the city of Chicago in July 2026?", "refuse"),
]
