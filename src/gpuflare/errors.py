class GpuflareError(Exception):
    """A user-facing failure. The CLI prints `message`; the API returns {code, message}."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
