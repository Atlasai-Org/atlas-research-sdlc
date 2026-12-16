"""The inner agent harness: ATLAS's own loop around every agent turn.

LangGraph is the *outer* harness (stages, gates, resume). This package is the *inner* one: it runs
one agent until it produces an artifact that passes a deterministic verifier, or fails honestly.
"""
