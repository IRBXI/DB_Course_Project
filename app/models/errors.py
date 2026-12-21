class ApplicationError(Exception):
    code = "application_error"


class InvalidInput(ApplicationError):
    code = "invalid_input"


class Unauthenticated(ApplicationError):
    code = "unauthenticated"


class Forbidden(ApplicationError):
    code = "forbidden"


class NotFound(ApplicationError):
    code = "not_found"


class Conflict(ApplicationError):
    code = "conflict"
