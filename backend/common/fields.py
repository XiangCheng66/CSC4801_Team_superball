from rest_framework import serializers


class ChoiceField(serializers.ChoiceField):
    """Return an encodable validation message for any unsupported value."""

    default_error_messages = {"invalid_choice": "Select one of the allowed values."}
