"""Errors that are safe to show to the person using the app."""


class AppError(Exception):
    """The message is written for the user and never contains internal details."""

    status = 400

    def __init__(self, message: str, status: int | None = None, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field
        if status:
            self.status = status


class NotFound(AppError):
    status = 404

    def __init__(self, what: str = "This item"):
        super().__init__(f"{what} was not found, or you do not have access to it.")


class Forbidden(AppError):
    status = 403


class DataError(AppError):
    """A file or a request that the data code cannot handle, with the reason."""

    status = 422


class AiUnavailable(AppError):
    status = 503


def place_of(error: BaseException) -> str:
    """Where an unexpected error happened, for the log. Its message is left out: it can quote cell values."""
    trace = error.__traceback__
    while trace and trace.tb_next:
        trace = trace.tb_next
    return f"{trace.tb_frame.f_code.co_name}:{trace.tb_lineno}" if trace else "?"
