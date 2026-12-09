"""Nix Agent SDK: a model-agnostic agent harness (loop, tools, permissions, hooks, subagents, sessions, memory, skills)."""
from .agent import Agent, AgentOptions, AgentDefinition
from .tools import Tool, tool, ToolError, BUILTIN
from .providers import GeminiProvider, FallbackProvider, ScriptedProvider, ModelTurn, ToolCall, Provider
__version__ = "0.1.0"
