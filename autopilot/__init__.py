"""Kanal Studio autopilot."""
# Every network call gets a timeout unless it sets its own (2026-12-15 audit): one hung call
# used to hold the post job for up to 60 minutes and block the next slots.
try:
    import requests as _requests

    _request = _requests.sessions.Session.request

    def _with_timeout(self, method, url, **kw):
        if kw.get("timeout") is None:
            kw["timeout"] = 120
        return _request(self, method, url, **kw)

    if not getattr(_requests.sessions.Session.request, "_autopilot_timeout", False):
        _with_timeout._autopilot_timeout = True
        _requests.sessions.Session.request = _with_timeout
except ImportError:   # modules that need no network still import
    pass
