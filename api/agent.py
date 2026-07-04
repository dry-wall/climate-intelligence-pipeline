"""
LangChain SQL agent wired to BigQuery via the sqlalchemy-bigquery dialect,
powered by Gemini through Vertex AI. Translates natural language questions
into BigQuery SQL, executes them, and returns a plain-English answer.
"""
from dotenv import load_dotenv
load_dotenv()

import os
from langchain_community.utilities import SQLDatabase
from langchain_community.agent_toolkits import SQLDatabaseToolkit
from langchain_community.agent_toolkits.sql.base import create_sql_agent
from langchain_google_vertexai import ChatVertexAI

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
BQ_DATASET = os.environ["BQ_DATASET"]
VERTEX_LOCATION = os.environ["VERTEX_LOCATION"]
VERTEX_MODEL = os.environ["VERTEX_MODEL"]

_agent_executor = None  # lazy-initialized singleton


def get_agent():
    """
    Builds (once) and returns the SQL agent executor. Lazy init avoids
    connecting to BigQuery/Vertex AI at import time, which slows down
    FastAPI's startup and every test that imports this module.
    """
    global _agent_executor
    if _agent_executor is not None:
        return _agent_executor

    db_uri = f"bigquery://{PROJECT_ID}/{BQ_DATASET}"
    db = SQLDatabase.from_uri(db_uri)

    llm = ChatVertexAI(
        model=VERTEX_MODEL,
        project=PROJECT_ID,
        location=VERTEX_LOCATION,
        temperature=0,  # deterministic SQL generation, not creative writing
    )

    toolkit = SQLDatabaseToolkit(db=db, llm=llm)

    _agent_executor = create_sql_agent(
        llm=llm,
        toolkit=toolkit,
        agent_type="tool-calling",
        verbose=True,   # prints the agent's SQL + reasoning to your terminal — great for demos
        top_k=50,       # cap rows the agent pulls back per query, keeps costs sane
    )
    return _agent_executor


def ask_question(question: str) -> str:
    """Runs a natural language question through the SQL agent and returns the answer text."""
    agent = get_agent()
    result = agent.invoke({"input": question})
    output = result["output"]

    if isinstance(output, str):
        return output.strip()

    if isinstance(output, list):
        # Gemini's thinking-enabled models can return the answer as a list of
        # content blocks (dicts with 'type': 'text') interleaved with plain
        # string fragments — reassemble them in order, no separator, since
        # the model can split mid-word/mid-number across chunks.
        parts = []
        for block in output:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts).strip()

    return str(output).strip()