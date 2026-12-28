"""Chunk data shared by structural and model-backed splitting owners."""
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class Chunk:
    """Chunk representation."""
    text: str
    start_index: int
    end_index: int
    metadata: Dict[str, Any] = field(default_factory=dict)
    id: Optional[str] = None
