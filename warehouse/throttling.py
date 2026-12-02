from threading import Lock

from rest_framework.throttling import SimpleRateThrottle

_login_throttle_lock = Lock()


class LoginThrottle(SimpleRateThrottle):
    scope = "login"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}

    def allow_request(self, request, view):
        # Cache read/update is one operation within this process, not across workers.
        with _login_throttle_lock:
            return super().allow_request(request, view)
