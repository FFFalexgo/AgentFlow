"""Provider-neutral model response errors."""


class MalformedModelOutputError(RuntimeError):
    """Raised when a model response cannot be decoded for validation."""
