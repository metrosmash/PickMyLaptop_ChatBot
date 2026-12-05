# PickMyLaptop_ChatBot

An AI-powered Laptop Advisor that helps you choose the perfect laptop tailored to your needs.


## Table of contents
- [Overview](#overview)
- [Features](#features)
- [Repository structure](#repository-structure)
- [Requirements](#requirements)
- [Setup & Configuration](#setup--configuration)
- [Database](#database)
- [Running locally](#running-locally)
- [How it works (architecture)](#how-it-works-architecture)
- [Available tools / agent capabilities](#available-tools--agent-capabilities)
- [Examples (user prompts)](#examples-user-prompts)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License & credits](#license--credits)


## Overview
PickMyLaptop_ChatBot is a Python-based conversational assistant that recommends laptops based on user requirements. It uses Google Gemini (via the LangChain adapter) with tool-calling to query a **Neon Postgres** laptop dataset and return curated results. The repository includes a Streamlit UI and an agent backend (LangGraph state graph) that runs structured search tools against the `laptop_dataset` table.


## Features
- Natural-language chat interface (Streamlit UI)
- LLM-driven assistant (Google Gemini 3.5 via `langchain-google-genai` 4.x)
- Database-backed recommendations (Neon Postgres, 2,952 laptops seeded from CSV)
- Tool-enabled agent for structured searches (attribute, keyword, range, combined)
- Tool results returned as proper `ToolMessage` turns and summarised by the LLM
- Provider-agnostic DB layer: switching databases is a config change, not a code change
- Modular code: backend agent, frontend UI, `database/` package, prompt file


## Repository structure
- Backend.py — Agent, LangChain tools, and LangGraph state graph
- streamlit_app.py — Streamlit application (UI entry point)
- frontend.py — Landing-page UI section rendered by the app
- bot_prompt.txt — System prompt used to configure assistant behavior
- requirements.txt — Python dependencies
- database/ — DB layer: `config.py` (settings), `db.py` (pooled connections + `run_query`), `repository.py` (the four search queries), `schema.py` (table/column allow-list + DDL), `seed.py` (CSV loader), `exceptions.py`
- database/certs/ — Legacy CA bundle from the previous MySQL provider (kept for reference; Neon needs no CA file)
- Data/laptop_dataset.csv — Canonical dataset (2,952 rows) used to seed the database
- .env.example — Documented config template (`DATABASE_URL`, `DB_*` settings)
- LICENSE — project license
- README.md — this file


## Requirements
- Python 3.10+ (3.12 used in development)
- A Neon Postgres database (see [Database](#database)), reachable via `DATABASE_URL`
- Internet access for the LLM API (Google Generative AI / Gemini)
- A Gemini API key (`API_key`)

Install dependencies:

pip install -r requirements.txt


## Setup & Configuration

1. Clone the repo:

   git clone https://github.com/metrosmash/PickMyLaptop_ChatBot.git
   cd PickMyLaptop_ChatBot

2. Create a virtual environment and install requirements:

   python -m venv chatbot_env
   source chatbot_env/bin/activate  # on Windows: chatbot_env\Scripts\activate
   pip install -r requirements.txt

3. Configure the database (pick one):

   Option A — single connection string (recommended):
   Copy the **direct** (non-pooled) URI from Neon Console → Connect for
   migrations/seeding, and the **pooled** (`-pooler`) URI for running the app:

   DATABASE_URL=postgresql://<user>:<password>@<endpoint>.neon.tech/neondb?sslmode=require

   Option B — individual settings (`DB_host`, `DB_port`, `DB_name`,
   `DB_username`, `DB_password`, `DB_sslmode`, `DB_timeout`, `DB_table`).
   See `.env.example` for the full list.

   Settings resolve in this order: `DATABASE_URL` → env vars → `.env` file →
   Streamlit secrets → code defaults (`localhost:5432 / neondb`).

4. Configure secrets used by the app:

   - `API_key` — Google/Gemini API key (read via `st.secrets` in Backend.py)
   - Database credentials — preferably just `DATABASE_URL` (same key works in
     `.env`, environment, or `.streamlit/secrets.toml`)

   Example `.streamlit/secrets.toml`:

   API_key = "your_google_api_key"
   DATABASE_URL = "postgresql://<user>:<password>@<endpoint>.neon.tech/neondb?sslmode=require"

5. Create the table and load the data:

   python -m database.seed             # create + insert (refuses if not empty)
   python -m database.seed --force     # truncate (RESTART IDENTITY) and reload

   Expected: `Table now has 2952 rows`.


## Database

- Provider: **Neon Postgres** (project `my-first-project`, database `neondb`)
- Table: `laptop_dataset`, seeded from `Data/laptop_dataset.csv` (2,952 rows)
- Columns: id, Brand, Product_Description, Screen_Size, RAM, Processor, GPU, GPU_Type, Resolution, Condition1, Price, SSD, HDD
- All SQL lives in `database/repository.py`; every query uses `%s` parameters and column names are validated against the allow-list in `database/schema.py`, so the LLM can never inject SQL — it only picks tools and fills arguments.
- Postgres DDL (see `database/schema.py` for the canonical version):

CREATE TABLE laptop_dataset (
  id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  "Brand" VARCHAR(255),
  "Product_Description" TEXT,
  "Screen_Size" DOUBLE PRECISION,
  "RAM" INTEGER,
  "Processor" VARCHAR(255),
  "GPU" VARCHAR(255),
  "GPU_Type" VARCHAR(255),
  "Resolution" VARCHAR(100),
  "Condition1" VARCHAR(255),
  "Price" NUMERIC(10,2),
  "SSD" INTEGER,
  "HDD" INTEGER
);


## Running locally

Start the Streamlit app:

streamlit run streamlit_app.py

Open the provided local URL (usually http://localhost:8501).


## How it works (architecture)

- The LLM (Gemini 3.5 via `langchain-google-genai` 4.x) drives the conversation and emits structured tool calls.
- Backend.py defines typed LangChain tools that delegate to `database/repository.py`, which runs parameterized SQL through the pooled `run_query()` in `database/db.py` (psycopg2 `SimpleConnectionPool`, max 5 connections).
- A LangGraph state graph composes a chatbot node and a tool node:
  - chatbot node: runs the LLM with the system prompt from bot_prompt.txt plus any accumulated tool results; sends the prompt as a `SystemMessage`
  - tool node: runs the requested DB queries, appends one `ToolMessage` per call (required by Gemini — a turn may not end on a model tool-call), and records structured entries in `state.tool_context`
  - `route_tools` sends the graph to the tool node when the last AI message has tool calls, and both nodes loop until the model answers directly
- `streamlit_app.py` appends the user message, invokes the graph with the carried-over session state, and renders the final AI turn (content blocks are flattened to text for display).


## Available tools / agent capabilities

- Attribute search (attribute, value)
  - Example: find laptops where Brand ~ "Dell"
- Specific search (keyword)
  - Example: search across Brand, Product_Description, Processor, Screen_Size, RAM, GPU, GPU_Type, Condition1 for "MacBook" (numeric columns are CAST to TEXT for Postgres `LIKE`)
- Range search (attribute, min_value, max_value)
  - Example: Price BETWEEN 500 AND 1000
- Attribute + Range (attribute, value, range_column, min_value, max_value)
  - Example: Brand = "Dell" AND Price BETWEEN 300 AND 800

These tools are implemented in Backend.py as:
- attribute_search / get_attribute_search_tool
- search_specific_laptop / get_specific_search_tool
- search_by_range / get_range_search_tool
- attribute_range_search / get_attribute_range_search


## Examples (user prompts)

- "I want a 14-inch laptop with 16GB RAM for under $1200."
- "Show me Dell laptops with an RTX GPU and price between 800 and 1500."
- "Recommend a value laptop for programming with at least 8GB of RAM."

The assistant will parse intent, call the appropriate tool(s), and present structured results.


## Troubleshooting

- Missing/invalid API key: verify `API_key` is set and valid for the Google Generative API.
- DB connection failures: check `DATABASE_URL` (or `DB_*` settings), network reachability, and that the `laptop_dataset` table exists (`python -m database.seed` to create/load it). With Neon, keep `sslmode=require` and do **not** point `DB_sslrootcert` at the legacy Aiven CA in `database/certs/`.
- `400 ... ending with a model turn` / `thought_signature` errors from Gemini: these come from malformed tool history or a pre-4.x `langchain-google-genai`; the pinned versions in requirements.txt already handle both.
- `operator does not exist: ... LIKE`: a query is running `LIKE` on a numeric column — cast it (`CAST("col" AS TEXT)`), as done in `search_specific_laptop`.
- LangGraph/LangChain compatibility: install exactly what requirements.txt pins (core 1.x / graph 1.x / google-genai 4.x move together).
- Streamlit secrets vs. env vars: Backend.py reads `st.secrets["API_key"]`; `database/config.py` additionally honours env vars, `.env`, and Streamlit secrets for all `DB_*` / `DATABASE_URL` settings.


## Contributing

- Open issues for feature requests or bugs.
- Submit PRs with clear descriptions and tests where applicable.
- Follow repository style conventions and update README if you add new tools or configuration options.


## License & credits
See the LICENSE file in the repository for licensing details.
