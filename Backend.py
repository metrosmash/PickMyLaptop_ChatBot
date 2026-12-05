# agent.py

import os
import json
from decimal import Decimal
import streamlit as st
from typing import Dict, Any
from typing import Annotated
from langgraph.graph.message import add_messages
from langgraph.graph import StateGraph, END
from typing import TypedDict
from langchain_core.messages.ai import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
# for the tools
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, ToolMessage
from langchain_core.tools import tool

# Provider-agnostic database layer (see database/ for the implementation).
# Backend.py no longer knows any host, user or password -- database/config.py resolves
# them from DATABASE_URL -> env vars -> .env -> Streamlit secrets -> defaults.
from database.db import get_db_connection as open_db_connection
from database.db import run_query as execute_db_query
from database.exceptions import DatabaseConnectionError
from database.repository import (
    attribute_range_search as repo_attribute_range_search,
    search_by_attribute as repo_search_by_attribute,
    search_by_range as repo_search_by_range,
    search_specific_laptop as repo_search_specific_laptop,
)


# Setting up the Api keys
Gemini_Api_key = st.secrets["API_key"]
# this GOOGLE_API_KEY  for the current python session
os.environ["GOOGLE_API_KEY"] = Gemini_Api_key


# Define the Bot prompt
with open("bot_prompt.txt", "r") as f:
    laptop_chatbot = f.read()

Welcome_msg = "Hello, What can i do for you"  # just for now i will change it later



def encode_extras(obj):
    """
    Postgres NUMERIC (Price) comes back as Decimal and json cant serialize them 
    so this function changes those values to floats when json finds a decimal type value
    """
    if isinstance(obj, Decimal):
        return float(obj)   # or str(obj) to keep exact precision
    raise TypeError(f"Type {type(obj).__name__} is not JSON serializable")


# --- Define the state ---

class ChatState(TypedDict):
    """State representing the customer's Laptop conversation."""

    # The chat conversation. This preserves the conversation history
    # between nodes. The `add_messages` annotation indicates to LangGraph
    # that state is updated by appending returned messages, not replacing
    # them.
    messages: Annotated[list, add_messages]

    # This Flag helps indicate to the human node that the tool is in use
    tool_in_use: bool
    query_type: str
    tool_context: []


def get_db_connection():
    """Checkout a pooled connection through the provider-agnostic database layer.

    The host, port, user, password, database and SSL settings are resolved by
    database/config.py, so moving from db4free -> Aiven -> anything else is a
    configuration change, not a code change.
    """
    try:
        return open_db_connection()
    except DatabaseConnectionError as error:
        st.error(f"Failed to connect to the database: {error}")
        raise


def query_sql_database(query: str, state: Dict = None, values=None):
    """Execute a parameterized SQL query through the shared database layer.

    Kept as a thin facade so the LangChain tools below never need to know about
    connections, pooling, reconnects or placeholder binding -- all of that lives in
    database/db.py::run_query. It still returns ``list[dict]`` or ``{"error": ...}``.
    """
    return execute_db_query(query, state=state, values=values)


# Setting up the tools that will be used
# Search by a common attribute
class AttributeSearch(BaseModel):
    attribute: str = Field(description="column of the database to search")
    value: object = Field(description="the value to search for ")


def attribute_search(attribute: str, value: object, state=None) -> dict:
    """
    Search laptops where a specific column matches a given value.
    Example: search_by_attribute("Brand", "Dell")
    """
    # Column validation and the SQL itself live in database/repository.py
    # (one source of truth -- no more duplicated allow-lists).
    return repo_search_by_attribute(attribute, value, state=state)


#  Search for a specific laptop (by name or description)
class SpecificSearch(BaseModel):
    keyword: object = Field(description = "specific keyword to search for on the database ")


def search_specific_laptop(keyword: object, state=None) -> dict:
    """
    Search for a laptop by brand, product description, or processor containing the keyword.
    Example: search_specific_laptop("MacBook")
    """
    return repo_search_specific_laptop(keyword, state=state)


#  Search by range of common attributes
class RangeSearch(BaseModel):
    attribute: str = Field(description = "column in the database which will be searched using range of min - max")
    min_value: int = Field(description = "the minimum value in the range of search")
    max_value: int = Field(description = "the maximum value in the range of search")


def search_by_range(attribute: str, min_value: int, max_value: int, state=None) -> dict:
    """
    Search Laptop where a numeric attribute falls between two values.
    Example: search_by_range("Price", 500, 1000)
    """
    return repo_search_by_range(attribute, min_value, max_value, state=state)


class AttributeRangeSearch(BaseModel):
    attribute: str = Field(description="The column name to match (e.g., Brand, GPU)")
    value: str = Field(description="The value to search for (e.g., Dell)")
    range_column: str = Field(description="The numeric column to filter by (e.g., Price, RAM)")
    min_value: int = Field(description="Minimum value for the range filter")
    max_value: int = Field(description="Maximum value for the range filter")


def attribute_range_search(
    attribute: str,
    value: str,
    range_column: str,
    min_value: int,
    max_value: int,
    state=None
) -> dict:
    """
    Search laptops where a specific attribute matches a value AND a numeric column falls within a range.
    Example:
        attribute_range_search(
            attribute="Brand", value="Dell",
            range_column="Price", min_value=100, max_value=500
        )
    """
    # Column validation and the SQL live in database/repository.py. Note the column
    # is `Condition1` in the dataset (the old inline allow-list said `Condition`).
    return repo_attribute_range_search(
        attribute, value, range_column, min_value, max_value, state=state
    )


@tool(args_schema=AttributeSearch)
def get_attribute_search_tool(attribute: str, value: object, state=None) -> dict:
    """
    Search laptops where a specific column matches a given value.
    Example: search_by_attribute("Brand", "Dell")
    """
    return attribute_search(attribute, value, state=state)

@tool(args_schema= SpecificSearch)
def get_specific_search_tool(keyword: object, state=None)-> dict:
    """
    Search for a laptop by brand, product description, or processor containing the keyword.
    Example: search_specific_laptop("MacBook")
    """
    return search_specific_laptop(keyword, state=state)

@tool(args_schema= RangeSearch)
def get_range_search_tool(attribute: str, min_value: int, max_value: int, state=None) -> dict:
    """
    Search Laptop where a numeric attribute falls between two values.
    Example: search_by_range("Price", 500, 1000)
    """
    return search_by_range(attribute, min_value, max_value, state=state)

@tool(args_schema= AttributeRangeSearch)
def get_attribute_range_search(
    attribute: str,
    value: str,
    range_column: str,
    min_value: int,
    max_value: int,
    state=None
) -> dict:
    """
      Search laptops where a text attribute matches and a numeric column is within a range.
    """

    return attribute_range_search(
        attribute, value, range_column, min_value, max_value, state
    )


# Setting up the tool Node
class BasicToolNode():
    """A node that runs the tools requested in the last AIMessage."""

    def __init__(self, tools: list) -> None:
        self.tools_by_name = {tool.name: tool for tool in tools}

    def __call__(self, inputs: dict):
        if messages := inputs.get("messages", []):
            message = messages[-1]
        else:
            raise ValueError("No message found in input")

        # Structured records for the system-prompt context (rebuilt fresh so we
        # never mutate the incoming state in place).
        tool_context = list(inputs.get("tool_context") or [])
        # Proper ToolMessage turns for the model history. Gemini (unlike some
        # providers) rejects a request whose last turn is a model turn with
        # tool_calls and no tool responses after it, so every tool call MUST
        # produce one of these.
        tool_messages: list = []

        for tool_call in message.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_result = self.tools_by_name[tool_name].invoke(tool_args)

            # ✅ Store a structured record
            tool_context.append({
                "tool": tool_name,
                "args": tool_args,
                "result": tool_result
            })
            tool_messages.append(ToolMessage(
                content=json.dumps(tool_result, indent=2, default=encode_extras),
                tool_call_id=tool_call["id"],
                name=tool_name,
            ))

        # Run EVERY tool call in the message, not just the first one.
        return {"messages": tool_messages, "tool_context": tool_context}


def route_tools(
        state: ChatState,
):
    """
    Use in the conditional_edge to route to the ToolNode if the last message
    has tool calls. Otherwise, route to the end.
    """
    if isinstance(state, list):
        ai_message = state[-1]
    elif messages := state.get("messages", []):
        ai_message = messages[-1]
    else:
        raise ValueError(f"No messages found in input state to tool_edge: {state}")
    if hasattr(ai_message, "tool_calls") and len(ai_message.tool_calls) > 0:

        if not ai_message.content:
            ai_message.content = "⏳ Let me check the database for you, please wait..."
        state["tool_in_use"] = True
        return "tools"
    return END


# --- Define chatbot node ---

llm = ChatGoogleGenerativeAI(model="gemini-3.5-flash-lite")

tools = [get_attribute_search_tool, get_specific_search_tool, get_range_search_tool, get_attribute_range_search]


def chatbot_with_welcome_msg(state: ChatState) -> ChatState:
    llm_with_tools = llm.bind_tools(tools)

    system_prompt = laptop_chatbot

    # Add tool context if available
    if state.get("tool_context"):
        context_summary = "\n\n[Tool Results So Far:]\n"
        for idx, ctx in enumerate(state["tool_context"], 1):
            context_summary += (
                f"\nTool {idx}: {ctx['tool']}\n"
                f"Args: {json.dumps(ctx['args'], indent=2)}\n"
                # encode extras function help here
                f"Result: {json.dumps(ctx['result'], indent=2, default=encode_extras)}\n"
            )
        system_prompt += context_summary

    if state["messages"]:
        new_output = llm_with_tools.invoke(
            [SystemMessage(content=system_prompt)] + state["messages"]
        )
    else:
        new_output = AIMessage(content=Welcome_msg)

    # Optionally reset or keep tool_context
    # state["tool_context"] = []  # clear if you only want the latest
    # (Or keep it if you want accumulated memory of all tools)

    return state | {"messages": [new_output]}


# --- Build graph ---

graph = StateGraph(ChatState)
tool_node = BasicToolNode(tools=tools)

graph.add_node("chatbot", chatbot_with_welcome_msg)
graph.add_node("tools", tool_node)
graph.set_entry_point("chatbot")

graph.add_conditional_edges(
    "chatbot",
    route_tools,
    # The following dictionary lets you tell the graph how to interpret the
    # condition's outputs as node names.
    {"tools": "tools", END: END},
)

# IMPORTANT: send the tool results back to the chatbot so the LLM can summarise
# them. Without this edge the graph ends right after the tools run and the user
# only ever sees the "Let me check the database for you..." placeholder.
graph.add_edge("tools", "chatbot")

agent_app = graph.compile()

# --- Exposed functions for frontend ---
def init_state() -> Dict[str, Any]:
    """Initialize memory state."""
    return {"messages": [],
            "finished": False,
            "tool_in_use": False,
            "tool_context": []}
