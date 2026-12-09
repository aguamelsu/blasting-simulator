class ExtractionError(Exception):
    """The file is recognised but cannot be extracted reliably (recorded as a parse failure)."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail
