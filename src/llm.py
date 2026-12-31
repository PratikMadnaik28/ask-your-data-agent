"""Connect to Gemini on the free tier.

The key is read from the .env file, which is never uploaded to GitHub.
Run this file to see why the agent needs access to the data:
    python src/llm.py
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

DEFAULT_MODEL = "gemini-3.5-flash-lite"


def create_model() -> ChatGoogleGenerativeAI:
    if not os.getenv("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is missing. Add it to the .env file.")
    return ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", DEFAULT_MODEL),
        api_key=os.environ["GEMINI_API_KEY"],
        timeout=60,
        max_retries=3,
    )


QUESTION = "What was the highest hourly electricity demand in the PJM region in July 2026, in megawatts?"

TABLE = """BigQuery table `electricity-forecast-518920.energy.demand_hourly`, one row per operator per hour:
- balancing_authority STRING: the grid operator's code, such as PJM or ERCO
- local_time DATETIME: the end of the hour in local time
- demand_mw FLOAT64: electricity demand in megawatts
- year_month INT64: the partition, such as 202607 for July 2026"""


def main() -> None:
    model = create_model()
    print(f"Model: {model.model}\n")

    print("1. Without the data")
    print(model.invoke(f"{QUESTION} Answer in two sentences at most.").text)

    print("\n2. When it knows the table")
    print(model.invoke(f"{TABLE}\n\nWrite one BigQuery SQL query that answers this question. "
                       f"Return only the SQL.\n\n{QUESTION}").text)


if __name__ == "__main__":
    main()
