"""Shared HTTPS-only URL and redirect refusal helpers.

Downloads must start with https and must not follow a redirect away from
https. Callers keep their own plain-language error types for URL validation.
"""

from __future__ import annotations

import urllib.error
import urllib.request


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).lower().startswith("https://"):
            raise urllib.error.URLError("request redirect to a non-https address was refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def https_opener() -> urllib.request.OpenerDirector:
    """Build an opener that refuses any redirect away from https."""
    return urllib.request.build_opener(HttpsOnlyRedirect)
