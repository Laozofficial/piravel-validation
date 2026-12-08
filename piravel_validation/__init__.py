"""piravel-validation: Laravel's validator, in Python.

    from piravel_validation import Validator, Rule, Password, ValidationException

    Validator(data, {'email': 'required|email|unique:users', 'age': 'nullable|integer|between:18,120'}).validate()
"""

from piravel_validation.bag import MessageBag
from piravel_validation.database import DatabasePresenceVerifier, MemoryPresenceVerifier
from piravel_validation.exceptions import UnauthorizedException, ValidationException
from piravel_validation.files import UploadedFile, imageDimensions, sniffMime
from piravel_validation.rule import (
    Dimensions, EnumRule, Exists, File, ImplicitRule, In, NotIn, Password, Rule, Unique, ValidationRule, When,
)
from piravel_validation.rules import IMPLICIT, MISSING, RULES, isEmptyValue, parseDate
from piravel_validation.validator import (
    Fluent, ParsedRule, ValidatedInput, Validator, dataForget, dataGet, dataSet, matchingKeys, validate,
)

__version__ = "0.0.1"

__all__ = [
    "DatabasePresenceVerifier", "Dimensions", "EnumRule", "Exists", "File", "Fluent", "IMPLICIT", "ImplicitRule", "In",
    "MISSING", "MemoryPresenceVerifier", "MessageBag", "NotIn", "ParsedRule", "Password", "RULES", "Rule",
    "UnauthorizedException", "Unique", "UploadedFile", "ValidatedInput", "ValidationException", "ValidationRule",
    "Validator", "When", "dataForget", "dataGet", "dataSet", "imageDimensions", "isEmptyValue", "matchingKeys",
    "parseDate", "sniffMime", "validate",
]
