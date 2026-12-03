from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Actor:
    kind: Literal["human", "agent"]
    name: str

    @classmethod
    def human(cls) -> "Actor":
        return cls("human", "Human")

    @classmethod
    def agent(cls, name: str) -> "Actor":
        return cls("agent", name)

    @property
    def is_agent(self) -> bool:
        return self.kind == "agent"

    @property
    def label(self) -> str:
        return f"agent:{self.name}" if self.is_agent else "human"
