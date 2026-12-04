from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from common.fields import ChoiceField, StrictTextField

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
                names = ", ".join(sorted(unknown)).encode("utf-8", "backslashreplace").decode("utf-8")
                raise serializers.ValidationError({"non_field_errors": [f"Unknown fields: {names}"]})
        return super().to_internal_value(data)


class UsernameField(StrictTextField):
    def run_validation(self, data=serializers.empty):
        username = super().run_validation(data)
        normalized = User.normalize_username(username)
        # Normalization can expand the value or introduce disallowed characters.
        if normalized != username:
            self.run_validators(normalized)
        return normalized


class RegistrationEmailField(serializers.EmailField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)

    def run_validation(self, data=serializers.empty):
        email = super().run_validation(data).lower()
        if len(email) > self.max_length:
            self.fail("max_length", max_length=self.max_length)
        return email


class RegisterSerializer(StrictSerializer):
    username = UsernameField(min_length=3, max_length=150, validators=[UnicodeUsernameValidator()])
    email = RegistrationEmailField(max_length=User._meta.get_field("email").max_length)
    password = StrictTextField(max_length=128, trim_whitespace=False, write_only=True)
    role = ChoiceField(choices=User.Role.choices)
    display_name = StrictTextField(max_length=100, required=False, allow_blank=True)

    def validate_password(self, password):
        if "\r" in password or "\n" in password:
            raise serializers.ValidationError("Password must not contain line breaks.")
        return password

    def validate(self, attrs):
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
    password = StrictTextField(max_length=128, trim_whitespace=False, write_only=True)
