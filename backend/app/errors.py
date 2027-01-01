class AppError(Exception):
    """Помилка, яку безпечно показати користувачеві."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_request", **extra):
        super().__init__(message)
        self.message, self.status, self.code, self.extra = message, status, code, extra


class NotFound(AppError):
    def __init__(self, message: str = "Не знайдено", **extra):
        super().__init__(message, 404, "not_found", **extra)


class Forbidden(AppError):
    def __init__(self, message: str = "Недостатньо прав", **extra):
        super().__init__(message, 403, "forbidden", **extra)


class Conflict(AppError):
    def __init__(self, message: str, **extra):
        super().__init__(message, 409, "conflict", **extra)


class Unavailable(AppError):
    """Зовнішній сервіс не налаштований або не відповідає."""

    def __init__(self, message: str, **extra):
        super().__init__(message, 503, "unavailable", **extra)
