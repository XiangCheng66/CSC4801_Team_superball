from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore


class SessionStore(DatabaseSessionStore):
    def _validate_session_key(self, key):
        # PostgreSQL cannot receive NUL in a text query parameter.
        return super()._validate_session_key(key) and "\x00" not in key
