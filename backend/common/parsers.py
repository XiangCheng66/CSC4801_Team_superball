from django.conf import settings
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser
from rest_framework.utils import json


class RequestJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        encoding = (parser_context or {}).get("encoding") or settings.DEFAULT_CHARSET
        data = stream.read()
        parse_constant = json.strict_constant if self.strict else None
        try:
            # bytes.decode accepts text encodings without invoking binary transforms.
            return json.loads(data.decode(encoding), parse_constant=parse_constant)
        except (LookupError, ValueError, RecursionError) as exc:
            raise ParseError("Invalid JSON body.") from exc
