"""What a failed validation raises."""

from __future__ import annotations

from typing import Any

from piravel_validation.bag import MessageBag


class ValidationException(Exception):
    """Carries the validator so the framework can answer with 422 JSON or redirect back with the errors."""

    status = 422

    def __init__(this, validator: Any = None, response: Any = None, errorBag: str = "default") -> None:
        this.validator = validator
        this.response = response
        this.errorBag = errorBag
        this.redirectTo: str | None = None
        super().__init__(this.summary())

    @classmethod
    def withMessages(cls, messages: dict[str, list[str] | str]) -> "ValidationException":
        from piravel_validation.validator import Validator

        validator = Validator({}, {})
        for key, value in messages.items():
            for message in (value if isinstance(value, list) else [value]):
                validator.errors().add(key, message)
        return cls(validator)

    def errors(this) -> dict[str, list[str]]:
        return this.validator.errors().messages() if this.validator is not None else {}

    def bag(this) -> MessageBag:
        return this.validator.errors() if this.validator is not None else MessageBag()

    def summary(this) -> str:
        bag = this.bag()
        if bag.isEmpty():
            return "The given data was invalid."
        first = bag.first()
        extra = bag.count() - 1
        return first if extra <= 0 else f"{first} (and {extra} more error{'s' if extra > 1 else ''})"

    def setStatus(this, status: int) -> "ValidationException":
        this.status = status
        return this

    def redirectTo_(this, url: str) -> "ValidationException":
        this.redirectTo = url
        return this

    def withErrorBag(this, name: str) -> "ValidationException":
        this.errorBag = name
        return this


class UnauthorizedException(Exception):
    """A FormRequest's authorize() said no."""

    status = 403

    def __init__(this, message: str = "This action is unauthorized.") -> None:
        super().__init__(message)
