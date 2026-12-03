"""Domain errors.

Convention: services raise DomainError subclasses before mutating anything,
so callers may commit or roll back after catching one.
"""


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
