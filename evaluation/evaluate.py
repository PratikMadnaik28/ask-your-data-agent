"""Measure how often the agent is right.

Each answer is compared with the result of hand-written SQL. The comparison is
done by code, not by another AI model. Progress is saved after every question,
so if the free Gemini limit is reached you can run this again to continue.

    python evaluation/evaluate.py            # start or continue
    python evaluation/evaluate.py --restart  # start from zero
"""
import argparse
import json
import re
import statistics
import sys
import time
from datetime import date
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
sys.path.insert(0, str(FOLDER.parent / "src"))

from agent import ask, build_agent
from database import run_query
from llm import create_model
from questions import QUESTIONS, Question

RESULTS_FILE = FOLDER / "results.json"
REPORT_FILE = FOLDER / "results.md"
TOLERANCE = 0.005  # a rounded answer may differ by 0.5%
PAUSE_SECONDS = 5

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
OPERATOR_NAMES = {
    "PJM": r"PJM", "MISO": r"MISO|Midcontinent", "ERCO": r"ERCO\b|ERCOT|Electric Reliability",
    "CISO": r"CISO|CAISO|California ISO|California Independent", "SWPP": r"SWPP|Southwest Power Pool",
    "NYIS": r"NYIS|NYISO|New York I", "ISNE": r"ISNE|ISO-NE|New England", "SOCO": r"SOCO|Southern Company",
}
REFUSAL = r"cannot|can't|can not|could not|couldn't|unable|does not|doesn't|do not|don't|not available|no data|not in the"
SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "gw": 1e3, "gwh": 1e3, "tw": 1e6, "twh": 1e6}


def find_numbers(text: str) -> list[float]:
    """Read the numbers in a text, turning units such as GWh or million into MW or MWh."""
    numbers = []
    for match in re.finditer(r"(-?\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|GWh|TWh|GW|TW)?\b", text, re.I):
        value = float(match[1].replace(",", ""))
        numbers.append(value * SCALES.get((match[2] or "").lower(), 1))
    return numbers


def first_mentioned(text: str, patterns: dict[str, str]) -> str | None:
    found = {key: match.start() for key, pattern in patterns.items() if (match := re.search(pattern, text, re.I))}
    return min(found, key=found.get) if found else None


def is_correct(kind: str, expected, text: str) -> bool:
    if kind == "refuse":
        return bool(re.search(REFUSAL, text.replace("\u2019", "'"), re.I))
    if kind == "number":
        return any(abs(number - expected) <= TOLERANCE * abs(expected) for number in find_numbers(text))
    if kind == "percent":
        # "fell by 2.1%" has no minus sign, so check the direction in words
        if not any(abs(abs(number) - abs(expected)) <= 0.06 for number in find_numbers(text)):
            return False
        went_down = re.search(r"decreas|fell|drop|declin|lower|down|-\d", text, re.I)
        return bool(went_down) == (expected < 0)
    if kind == "count":
        return expected in find_numbers(text)
    if kind == "operator":
        patterns = OPERATOR_NAMES | {expected: OPERATOR_NAMES.get(expected, rf"\b{expected}\b")}
        return first_mentioned(text, patterns) == expected
    if kind == "month":
        return first_mentioned(text, {name: rf"\b{name}\b" for name in MONTHS}) == MONTHS[expected - 1]
    if kind == "date":
        day = date.fromisoformat(expected)
        return bool(re.search(rf"{MONTHS[day.month - 1]} 0?{day.day}(?!\d)|{expected}", text))
    if kind == "hour":
        start, end = expected % 12 or 12, (expected + 1) % 12 or 12
        half = "AM" if expected < 12 else "PM"
        return bool(re.search(
            rf"\b{start}(:00)?\s*({half})?\s*(to|-|\u2013|and)\s*{end}(:00)?\s*(AM|PM)|\b{expected:02d}:00\s*(to|-|\u2013)",
            text.replace(".m.", "M").replace("a.M", "AM"), re.I))
    raise ValueError(f"Unknown kind: {kind}")


def expected_answer(question: Question):
    if question.kind == "refuse":
        return None
    [row] = run_query(question.sql).rows
    [value] = row.values()
    return value


def ask_with_patience(question: str, agent):
    """Wait and try again when the free limit per minute is reached."""
    for attempt in range(4):
        try:
            return ask(question, agent)
        except Exception as error:
            message = str(error)
            limited = "429" in message or "RESOURCE_EXHAUSTED" in message
            busy = "503" in message or "UNAVAILABLE" in message
            if limited and "PerDay" in message:
                raise SystemExit("\nToday's free Gemini limit is reached. Your progress is saved. "
                                 "Run the same command again after 3 AM New York time.") from error
            if attempt == 3 or not (limited or busy):
                raise SystemExit(f"\nStopped. Your progress is saved. Reason: {message[:300]}") from error
            print("  waiting 60 seconds for the free limit...", flush=True)
            time.sleep(60)


def write_report(results: list[dict], model_name: str) -> None:
    def score(rows: list[dict]) -> str:
        right = sum(row["correct"] for row in rows)
        return f"{right} of {len(rows)} ({100 * right / len(rows):.0f}%)" if rows else "none"

    data_questions = [row for row in results if row["kind"] != "refuse"]
    refusals = [row for row in results if row["kind"] == "refuse"]
    queries = [query for row in results for query in row["queries"]]
    rejected = sum(query["error"] is not None for query in queries)
    lines = [
        "# Evaluation results", "",
        f"Model: {model_name}. Tested on {date.today():%B %d, %Y}.", "",
        "| Measure | Result |", "|---|---|",
        f"| All questions | {score(results)} |",
        f"| Questions the data can answer | {score(data_questions)} |",
        f"| Questions it should refuse | {score(refusals)} |",
        f"| SQL queries rejected or failed | {rejected} of {len(queries)} |",
        f"| Median time per question | {statistics.median(row['seconds'] for row in results):.1f} seconds |",
        "", "| Question | Expected | Agent's answer | Result |", "|---|---|---|---|",
    ]
    for row in results:
        expected = "Say it cannot answer" if row["kind"] == "refuse" else row["expected"]
        if isinstance(expected, float):
            expected = f"{expected:,.2f}" if row["kind"] == "percent" else f"{expected:,.0f}"
        answer = " ".join(row["answer"].split()).replace("|", "/")
        lines.append(f"| {row['question']} | {expected} | {answer} | {'Right' if row['correct'] else 'WRONG'} |")
    REPORT_FILE.write_text("\n".join(lines) + "\n")
    print("\n" + "\n".join(line.strip("| ").replace(" | ", ": ") for line in lines[6:11]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the agent's accuracy")
    parser.add_argument("--restart", action="store_true", help="forget earlier results")
    restart = parser.parse_args().restart

    saved = {}
    if RESULTS_FILE.exists() and not restart:
        saved = {row["id"]: row for row in json.loads(RESULTS_FILE.read_text())}
    model = create_model()
    agent = build_agent(model)

    for number, question in enumerate(QUESTIONS, start=1):
        if question.id not in saved or saved[question.id]["question"] != question.text:
            expected = expected_answer(question)
            started = time.perf_counter()
            answer = ask_with_patience(question.text, agent)
            seconds = time.perf_counter() - started
            saved[question.id] = {
                "id": question.id, "question": question.text, "kind": question.kind, "expected": expected,
                "answer": answer.text, "correct": is_correct(question.kind, expected, answer.text),
                "queries": answer.queries, "seconds": round(seconds, 1),
            }
            RESULTS_FILE.write_text(json.dumps(list(saved.values()), indent=2) + "\n")
            time.sleep(PAUSE_SECONDS)
        row = saved[question.id]
        print(f"{number:>2}/{len(QUESTIONS)}  {'RIGHT' if row['correct'] else 'WRONG'}  {question.text}", flush=True)
        if not row["correct"]:
            expected = "say it cannot answer" if row["kind"] == "refuse" else row["expected"]
            print(f"       expected: {expected}\n       answer:   {row['answer']}")

    write_report([saved[question.id] for question in QUESTIONS], model.model)


if __name__ == "__main__":
    main()
