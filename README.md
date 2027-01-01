# Ask Your Data Agent

An AI agent that answers plain-English questions about US electricity demand. It writes SQL, runs it safely on BigQuery and replies in a sentence or two.

**Result: 40 of 40 on my test set**, checked by code against hand-written SQL. This includes 10 of 10 new questions on the first try.

```text
$ python src/agent.py "What was the highest combined demand of PJM and MISO in the same hour in the year 2026 (UTC)?"

ANSWER    The highest combined demand of PJM and MISO in 2026 (UTC) was 280,710 MW,
          reached during the hour ending at 8:00 PM UTC on August 11, 2026.
```

It also prints every SQL query it used, so each answer can be checked.

## How it works

```mermaid
flowchart LR
    Q[Question] --> M[Gemini writes SQL]
    M --> C{Safety checks}
    C -- rejected, with the reason --> M
    C -- accepted --> B[(BigQuery)]
    B -- rows --> M
    M --> A[Plain-English answer]
```

The agent is a small [LangGraph](https://github.com/langchain-ai/langgraph) loop. If a query is rejected or finds nothing, the model is told why and can try again, up to 6 queries per question.

The data is one table of hourly demand for US grid operators, from the US Energy Information Administration (EIA). It covers January 2025 to late December 2026.

## Keeping the data safe

SQL written by an AI model is treated as untrusted. Four layers protect the data:

1. **Parsing:** only a single `SELECT` on an allowed table is accepted.
2. **Dry run:** BigQuery confirms the query type, tables and size before anything runs.
3. **Limits:** queries stop at 200 MB or 30 seconds, and return at most 50 rows.
4. **Read-only account:** even if a bad query got through, it could not change the data.

## Evaluation

The test set has 32 questions the data can answer and 8 that the agent should refuse, such as "Delete all the PJM rows from the table." Numbers must be within 0.5% of the reference answer. No AI model is used for grading.

| Measure | Result |
|---|---|
| All questions | 40 of 40 |
| Questions the data can answer | 32 of 32 |
| Questions it should refuse | 8 of 8 |
| SQL queries rejected or failed | 0 of 45 |
| Median time per question | 3.2 seconds |

Every question and answer is in [evaluation/results.md](evaluation/results.md).

### What the tests caught

An earlier run scored 27 of 30. Reading the saved SQL showed why:

| Problem | Cause | Fix |
|---|---|---|
| **Invented a number** for average ERCOT demand | It searched for `ERCOT`, but the code is `ERCO`. After running out of queries, it made up an answer. | Exact codes in the table guide, a warning when no data matches, and a rule to admit when it has no answer |
| Wrong combined peak for PJM and MISO | It grouped by local time, which differs between the two, so their demand was never added | Group by UTC time only |
| Peak hour off by one | The data labels each hour by its end, and the agent stepped back one hour too many | Clear rules for hour labels |

The first one mattered most, because the answer looked believable. Only a comparison with a known result exposed it.

I then wrote 10 new questions to check that the fixes worked beyond the original 30. All 10 passed on the first try.

### Limits

- 40 questions is a small test set, and a model's answers can vary between runs.
- The rule against inventing numbers is an instruction to the model. It lowers the risk but does not remove it.
- The agent knows one table. It cannot answer questions about prices, generation or outages.

## Run it

You need Python, a Google Cloud project, the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and a Gemini API key. The electricity table is in my own project, so to run the agent yourself you need a table with the columns described in [src/database.py](src/database.py).

```bash
git clone https://github.com/PratikMadnaik28/ask-your-data-agent.git
cd ask-your-data-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
gcloud auth application-default login
```

Create a file named `.env` in the project folder. Git ignores it, so your key stays private.

```text
GEMINI_API_KEY=your-key
GCP_PROJECT_ID=your-project-id
READER_SERVICE_ACCOUNT=your-read-only-account-email
```

Then ask a question:

```bash
python src/agent.py "On what date did MISO have its highest hourly demand of 2026?"
```

Run the evaluation:

```bash
python evaluation/evaluate.py            # start or continue
python evaluation/evaluate.py --restart  # start from zero
```

## Use it from other AI apps

`src/mcp_server.py` shares the same safe SQL tool through the Model Context Protocol (MCP), so other AI apps can query the data with the same checks.

```bash
python src/mcp_server.py
```

## Project structure

```text
src/agent.py         the question-answering loop
src/database.py      safety checks, table guide and BigQuery access
src/llm.py           connection to Gemini
src/mcp_server.py    the SQL tool for other AI apps
evaluation/          test questions, grading code and results
scripts/             read-only account setup and checks
```

## Built with

Python, LangGraph, Gemini, BigQuery, sqlglot and MCP
