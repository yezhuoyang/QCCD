"""The official service's one error class, in a module of its own.

The api runs as ``python -m qccd.official.service serve``, so the module that maps errors to HTTP
answers is ``__main__``.  A class defined there and imported back by ``campaigns.py`` (``from
.service import OfficialError``) was a SECOND class, which the handlers' ``except OfficialError``
did not catch: every refusal raised by the campaign code (sign in, closed campaign, unknown case,
bad input) reached the reader as a bare 500 (found 2026-12-01, closing goal3-6ms@1).  Defined here,
it is one class however the service is started.
"""


class OfficialError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status
