from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from common.fields import ChoiceField

User = get_user_model()


class PublicUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "display_name", "role"]
        read_only_fields = fields


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({"non_field_errors": ["Unknown fields: " + ", ".join(sorted(unknown))]})
        return super().to_internal_value(data)


class UsernameField(serializers.CharField):
    def run_validation(self, data=serializers.empty):
        username = super().run_validation(data)
        normalized = User.normalize_username(username)
        # Normalization can expand the value or introduce disallowed characters.
        if normalized != username:
            self.run_validators(normalized)
        return normalized


class RegisterSerializer(StrictSerializer):
    username = UsernameField(min_length=3, max_length=150, validators=[UnicodeUsernameValidator()])
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)
    role = ChoiceField(choices=User.Role.choices)
    display_name = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def validate(self, attrs):
        attrs["email"] = attrs["email"].lower()
        if not attrs.get("display_name"):
            max_length = self.fields["display_name"].max_length
            attrs["display_name"] = attrs["username"][:max_length]
        user = User(username=attrs["username"], email=attrs["email"])
        try:
            validate_password(attrs["password"], user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs


class LoginSerializer(StrictSerializer):
    username = UsernameField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)
