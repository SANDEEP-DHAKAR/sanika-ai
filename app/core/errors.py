"""Errors whose messages are safe and useful to show to the user."""


class SanikaError(Exception):
    """Base class for expected problems."""


class StartupError(SanikaError):
    """The app cannot start until this is fixed."""


class AIError(SanikaError):
    """The AI could not answer. The message says why."""


class VoiceError(SanikaError):
    """Listening or speaking failed. The message says why."""


class NoWords(VoiceError):
    """There was a sound, but no words in it."""


class CloudUnavailable(SanikaError):
    """The cloud database cannot be used now. Local work continues."""
