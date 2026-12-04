from collections.abc import Mapping

from rest_framework import serializers


class ChoiceField(serializers.ChoiceField):
    """Return an encodable validation message for any unsupported value."""

    default_error_messages = {"invalid_choice": "Select one of the allowed values."}


class StrictTextField(serializers.CharField):
    """Accept JSON strings without coercing numbers into text."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class PositiveIntegerIdField(serializers.IntegerField):
    default_error_messages = {"invalid": "Use a positive JSON integer."}

    def __init__(self, **kwargs):
        super().__init__(min_value=1, max_value=2**63 - 1, **kwargs)

    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


def identifiable_id(serializer, name):
    """Validate a required ID on its own for an early ownership check."""
    data = serializer.initial_data
    if not isinstance(data, Mapping) or name not in data:
        return None
    try:
        return serializer.fields[name].run_validation(data[name])
    except serializers.ValidationError:
        return None
