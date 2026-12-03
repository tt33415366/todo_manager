class DomainError(Exception):
    """A rule violation to be reported back to the Actor."""


class NotFoundError(DomainError):
    pass


class RuleViolation(DomainError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


class PermissionDenied(DomainError):
    pass
