from collections.abc import Mapping

from rest_framework import serializers


class ChoiceField(serializers.ChoiceField):
    """Return an encodable validation message for any unsupported value."""

    default_error_messages = {"invalid_choice": "Select one of the allowed values."}


def identifiable_id(serializer, name):
    """Validate a required ID on its own for an early ownership check."""
    data = serializer.initial_data
    if not isinstance(data, Mapping) or name not in data:
        return None
    try:
        return serializer.fields[name].run_validation(data[name])
    except serializers.ValidationError:
        return None
