class AppError(Exception):
    """Expected failure with a message that is safe to show the user."""

    def __init__(self, message: str, status: int = 400, code: str = "BAD_REQUEST", data: dict | None = None):
        super().__init__(message)
        self.message, self.status, self.code, self.data = message, status, code, data
