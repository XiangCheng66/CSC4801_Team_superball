from rest_framework.exceptions import ParseError
from rest_framework.negotiation import DefaultContentNegotiation


class APIContentNegotiation(DefaultContentNegotiation):
    def select_renderer(self, request, renderers, format_suffix=None):
        try:
            return super().select_renderer(request, renderers, format_suffix)
        except (LookupError, ValueError) as exc:
            # Renderer selection parses both the query string and Accept metadata.
            raise ParseError("Invalid request encoding.") from exc
