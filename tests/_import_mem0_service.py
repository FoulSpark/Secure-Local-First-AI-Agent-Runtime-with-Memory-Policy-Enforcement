import importlib
import sys
from typing import Type

def import_mem0_service() -> Type:
    """
    Try a few likely module paths so tests don't break if you move files.
    Update/extend this list to match your repo.
    """
    candidates = [
        "spark.services.memory.mem0_service",
        "spark.mem0_backend",
        "spark.memory.mem0_backend",
        "spark.services.mem0_backend",
        "spark.services.memory.mem0_backend",
        "spark.services.memory_mem0",
        "spark.memory_backends.mem0",
        "spark.memory_service.mem0_backend",
    ]

    last = None
    for modname in candidates:
        try:
            m = importlib.import_module(modname)
            if hasattr(m, "Mem0MemoryService"):
                return getattr(m, "Mem0MemoryService")
        except Exception as e:
            last = e

    raise ImportError(
        "Could not import Mem0MemoryService from any known module path. "
        "Update tests/_import_mem0_service.py candidates list. "
        f"Last error: {last}"
    )

def import_mem0_helpers():
    """
    Import helper functions for unit tests.
    """
    modname = "spark.services.memory.mem0_service"
    try:
        m = importlib.import_module(modname)
        return m
    except Exception as e:
        raise ImportError(f"Could not import mem0_service module for helpers: {e}")
