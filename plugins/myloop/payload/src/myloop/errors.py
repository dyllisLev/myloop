class MyLoopError(Exception):
    """Base error with a stable machine-readable code."""

    code = "myloop_error"

    def __init__(self, message: str, *, details: object | None = None) -> None:
        super().__init__(message)
        self.details = details


class ValidationError(MyLoopError):
    code = "validation_error"


class ConflictError(MyLoopError):
    code = "conflict"


class NotFoundError(MyLoopError):
    code = "not_found"


class TransitionError(MyLoopError):
    code = "invalid_transition"


class PermissionDenied(MyLoopError):
    code = "permission_denied"


class PreflightError(MyLoopError):
    code = "preflight_failed"
