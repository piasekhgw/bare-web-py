"""Errors of the bare-web-py CLI, each with its stable exit code (also in --json results)."""

OK = 0
CHECK_FAILED = 1
USAGE = 2
APPROVAL = 3
ENVIRONMENT = 4
IMPLEMENTATION = 5


class BareError(Exception):
    exit_code = CHECK_FAILED

    def __init__(self, message: str, *, details: list[str] | None = None):
        super().__init__(message)
        self.details = details or []


class ValidationError(BareError):
    """Invalid design input: graph, specs or change artifacts."""


class UsageError(BareError):
    exit_code = USAGE


class ApprovalError(BareError):
    """Approval missing, invalid or invalidated by a material change."""

    exit_code = APPROVAL


class ToolError(BareError):
    """A required tool or repository state is missing (openspec, git, uv, ...)."""

    exit_code = ENVIRONMENT


class ImplementationError(BareError):
    """A task failed or is blocked; `needs_design` asks for a return to design."""

    exit_code = IMPLEMENTATION

    def __init__(self, message: str, *, details: list[str] | None = None, needs_design: bool = False):
        super().__init__(message, details=details)
        self.needs_design = needs_design
