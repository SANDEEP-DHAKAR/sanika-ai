"""Everything needed to reach one AI service."""

from dataclasses import dataclass, field

from app.services.preferences import Provider


@dataclass(frozen=True)
class AIConfig:
    provider: Provider
    base_url: str
    model: str
    api_key: str = field(repr=False)
    thinking: str = "low"
