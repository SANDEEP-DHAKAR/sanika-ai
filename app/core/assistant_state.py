"""What Sanika is doing. The avatar, visualizer and status pill all follow this."""

from enum import Enum


class AssistantState(Enum):
    OFFLINE = "AI not connected"
    IDLE = "Ready"
    LISTENING = "Listening"
    THINKING = "Thinking"
    WRITING = "Replying"
    SPEAKING = "Speaking"
