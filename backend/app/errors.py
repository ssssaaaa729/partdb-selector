from __future__ import annotations


class UpstreamError(Exception):
    """A Part-DB upstream failure that is safe to show to authenticated users.

    HTTP status and messages are deliberately coarse: raw upstream bodies, URLs and
    credentials must not leak into responses or logs.
    """

    def __init__(self, code: str, message: str, http_status: int = 503) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


class ResourceNotFound(Exception):
    def __init__(self, message: str = "未找到该资源") -> None:
        super().__init__(message)
        self.message = message
