"""Every built-in rule, one function each: (validator, attribute, value, parameters) -> bool.

The names are Laravel's, so `required|email|max:255` reads the same here. Rules in
IMPLICIT run even when the field is missing or empty; every other rule is skipped
for a missing field, an empty string, or None on a `nullable` field.
"""

from __future__ import annotations

import ipaddress
import json
import math
import re
import uuid as uuidModule
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Callable
from urllib.parse import urlsplit

from venom_validator.files import EXTENSION_MIMES, IMAGE_MIMES, fileSizeKilobytes, imageDimensions, isUploadedFile

MISSING = object()

ACCEPTED_VALUES = ("yes", "on", "1", 1, True, "true")
DECLINED_VALUES = ("no", "off", "0", 0, False, "false")


# Helpers ------------------------------------------------------------------------------------------

def isEmptyValue(value: Any) -> bool:
    """Laravel's notion of "no value": missing, None, an empty string, an empty list or dict, an invalid file."""
    if value is MISSING or value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    if isinstance(value, (list, tuple, dict, set)) and len(value) == 0:
        return True
    if isUploadedFile(value) and not value.isValid():
        return True
    return False


def isNumeric(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float, Decimal)):
        return not (isinstance(value, float) and (math.isnan(value) or math.isinf(value)))
    if isinstance(value, str):
        return re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", value.strip()) is not None
    return False


def toNumber(value: Any) -> float | int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    text = str(value).strip()
    if re.fullmatch(r"[+-]?\d+", text):
        return int(text)
    return float(text)


def isInteger(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()) is not None


def getSize(validator: Any, attribute: str, value: Any) -> float | int:
    """A number's value, a string's length, an array's count, a file's kilobytes."""
    if isNumeric(value) and validator.hasRule(attribute, NUMERIC_RULES):
        return toNumber(value)
    if isinstance(value, (list, tuple, dict, set)):
        return len(value)
    if isUploadedFile(value):
        return fileSizeKilobytes(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return len(str(value))


def sizeKind(validator: Any, attribute: str, value: Any) -> str:
    if isNumeric(value) and validator.hasRule(attribute, NUMERIC_RULES):
        return "numeric"
    if isinstance(value, (list, tuple, dict, set)):
        return "array"
    if isUploadedFile(value):
        return "file"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "numeric"
    return "string"


NUMERIC_RULES = ("numeric", "integer", "decimal")

_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y",
                 "%m/%d/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%f", "%d %b %Y",
                 "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%Y%m%d")


def parseDate(value: Any, format: str | None = None) -> datetime | None:
    """A datetime for anything a form can send: ISO strings, common formats, 'today', 'tomorrow', 'now'."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if format is not None:
        try:
            return datetime.strptime(text, format)
        except ValueError:
            return None
    lowered = text.lower()
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    relative = {"now": datetime.now(), "today": today, "tomorrow": today + timedelta(days=1),
                "yesterday": today - timedelta(days=1)}
    if lowered in relative:
        return relative[lowered]
    match = re.fullmatch(r"([+-]?\d+)\s*(day|days|week|weeks|month|months|year|years|hour|hours|minute|minutes)", lowered)
    if match:
        amount, unit = int(match.group(1)), match.group(2).rstrip("s")
        days = {"day": 1, "week": 7, "month": 30, "year": 365}
        if unit in days:
            return datetime.now() + timedelta(days=amount * days[unit])
        return datetime.now() + timedelta(**{unit + "s": amount})
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for candidate in _DATE_FORMATS:
        try:
            return datetime.strptime(text, candidate)
        except ValueError:
            continue
    return None


def _comparableDates(validator: Any, attribute: str, value: Any, parameter: str) -> tuple[datetime, datetime] | None:
    format = validator.dateFormatFor(attribute)
    first = parseDate(value, format)
    if first is None:
        return None
    otherValue = validator.getValue(parameter)
    if otherValue is not MISSING:
        second = parseDate(otherValue, validator.dateFormatFor(parameter) or format)
    else:
        second = parseDate(parameter, format) or parseDate(parameter)
    if second is None:
        return None
    if first.tzinfo is not None and second.tzinfo is None:
        second = second.replace(tzinfo=first.tzinfo)
    elif first.tzinfo is None and second.tzinfo is not None:
        first = first.replace(tzinfo=second.tzinfo)
    return first, second


def _requireCount(parameters: list, count: int, rule: str) -> None:
    if len(parameters) < count:
        raise ValueError(f"Validation rule {rule} requires at least {count} parameter{'s' if count > 1 else ''}.")


def _allPresent(validator: Any, fields: list[str]) -> bool:
    return all(not isEmptyValue(validator.getValue(field)) for field in fields)


def _anyPresent(validator: Any, fields: list[str]) -> bool:
    return any(not isEmptyValue(validator.getValue(field)) for field in fields)


def _looseEquals(left: Any, right: Any) -> bool:
    """How a form compares: '1' == 1, 'true' == True, None == 'null'."""
    if left is right:
        return True
    if isinstance(left, bool) or isinstance(right, bool):
        booleans = {"true": True, "false": False, "1": True, "0": False, 1: True, 0: False}
        left = booleans.get(left.lower() if isinstance(left, str) else left, left)
        right = booleans.get(right.lower() if isinstance(right, str) else right, right)
        return left == right
    if left is None or right is None:
        return str(left).lower() == "null" if right is None else str(right).lower() == "null" if left is None else False
    if isNumeric(left) and isNumeric(right):
        return toNumber(left) == toNumber(right)
    return str(left) == str(right)


def _otherMatches(validator: Any, parameters: list[str]) -> bool:
    """For required_if & friends: does `other` hold one of the listed values?"""
    other = validator.getValue(parameters[0])
    if other is MISSING:
        other = None
    return any(_looseEquals(other, candidate) for candidate in parameters[1:])


# Presence rules (implicit) ------------------------------------------------------------------------

def validateRequired(v, attribute, value, parameters):
    return not isEmptyValue(value)


def validateRequiredIf(v, attribute, value, parameters):
    _requireCount(parameters, 2, "required_if")
    if _otherMatches(v, parameters):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredIfAccepted(v, attribute, value, parameters):
    _requireCount(parameters, 1, "required_if_accepted")
    if validateAccepted(v, parameters[0], v.getValue(parameters[0]), []):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredIfDeclined(v, attribute, value, parameters):
    _requireCount(parameters, 1, "required_if_declined")
    if validateDeclined(v, parameters[0], v.getValue(parameters[0]), []):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredUnless(v, attribute, value, parameters):
    _requireCount(parameters, 2, "required_unless")
    if not _otherMatches(v, parameters):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredWith(v, attribute, value, parameters):
    if _anyPresent(v, parameters):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredWithAll(v, attribute, value, parameters):
    if _allPresent(v, parameters):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredWithout(v, attribute, value, parameters):
    if not _allPresent(v, parameters):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredWithoutAll(v, attribute, value, parameters):
    if not _anyPresent(v, parameters):
        return validateRequired(v, attribute, value, parameters)
    return True


def validateRequiredArrayKeys(v, attribute, value, parameters):
    if not isinstance(value, dict):
        return False
    return all(key in value for key in parameters)


def validatePresent(v, attribute, value, parameters):
    return value is not MISSING


def validatePresentIf(v, attribute, value, parameters):
    _requireCount(parameters, 2, "present_if")
    return validatePresent(v, attribute, value, parameters) if _otherMatches(v, parameters) else True


def validatePresentUnless(v, attribute, value, parameters):
    _requireCount(parameters, 2, "present_unless")
    return validatePresent(v, attribute, value, parameters) if not _otherMatches(v, parameters) else True


def validatePresentWith(v, attribute, value, parameters):
    return validatePresent(v, attribute, value, parameters) if _anyPresent(v, parameters) else True


def validatePresentWithAll(v, attribute, value, parameters):
    return validatePresent(v, attribute, value, parameters) if _allPresent(v, parameters) else True


def validateFilled(v, attribute, value, parameters):
    if value is MISSING:
        return True
    return validateRequired(v, attribute, value, parameters)


def validateMissing(v, attribute, value, parameters):
    return value is MISSING


def validateMissingIf(v, attribute, value, parameters):
    _requireCount(parameters, 2, "missing_if")
    return validateMissing(v, attribute, value, parameters) if _otherMatches(v, parameters) else True


def validateMissingUnless(v, attribute, value, parameters):
    _requireCount(parameters, 2, "missing_unless")
    return validateMissing(v, attribute, value, parameters) if not _otherMatches(v, parameters) else True


def validateMissingWith(v, attribute, value, parameters):
    return validateMissing(v, attribute, value, parameters) if _anyPresent(v, parameters) else True


def validateMissingWithAll(v, attribute, value, parameters):
    return validateMissing(v, attribute, value, parameters) if _allPresent(v, parameters) else True


def validateProhibited(v, attribute, value, parameters):
    return isEmptyValue(value)


def validateProhibitedIf(v, attribute, value, parameters):
    _requireCount(parameters, 2, "prohibited_if")
    return isEmptyValue(value) if _otherMatches(v, parameters) else True


def validateProhibitedIfAccepted(v, attribute, value, parameters):
    _requireCount(parameters, 1, "prohibited_if_accepted")
    if validateAccepted(v, parameters[0], v.getValue(parameters[0]), []):
        return isEmptyValue(value)
    return True


def validateProhibitedIfDeclined(v, attribute, value, parameters):
    _requireCount(parameters, 1, "prohibited_if_declined")
    if validateDeclined(v, parameters[0], v.getValue(parameters[0]), []):
        return isEmptyValue(value)
    return True


def validateProhibitedUnless(v, attribute, value, parameters):
    _requireCount(parameters, 2, "prohibited_unless")
    return isEmptyValue(value) if not _otherMatches(v, parameters) else True


def validateProhibits(v, attribute, value, parameters):
    if isEmptyValue(value):
        return True
    return not _anyPresent(v, parameters)


def validateAccepted(v, attribute, value, parameters):
    if isinstance(value, str):
        return value.lower() in ("yes", "on", "1", "true")
    return value in (1, True) and not isinstance(value, float)


def validateAcceptedIf(v, attribute, value, parameters):
    _requireCount(parameters, 2, "accepted_if")
    return validateAccepted(v, attribute, value, parameters) if _otherMatches(v, parameters) else True


def validateDeclined(v, attribute, value, parameters):
    if isinstance(value, str):
        return value.lower() in ("no", "off", "0", "false")
    return value in (0, False) and not isinstance(value, float)


def validateDeclinedIf(v, attribute, value, parameters):
    _requireCount(parameters, 2, "declined_if")
    return validateDeclined(v, attribute, value, parameters) if _otherMatches(v, parameters) else True


# Types --------------------------------------------------------------------------------------------

def validateString(v, attribute, value, parameters):
    return isinstance(value, str)


def validateNumeric(v, attribute, value, parameters):
    return isNumeric(value)


def validateInteger(v, attribute, value, parameters):
    return isInteger(value)


def validateDecimal(v, attribute, value, parameters):
    _requireCount(parameters, 1, "decimal")
    if not isNumeric(value):
        return False
    text = str(value).strip()
    if "e" in text.lower():
        return False
    places = len(text.split(".")[1]) if "." in text else 0
    low = int(parameters[0])
    high = int(parameters[1]) if len(parameters) > 1 else low
    return low <= places <= high


def validateBoolean(v, attribute, value, parameters):
    return value in (True, False, 0, 1, "0", "1", "true", "false") and not isinstance(value, float)


def validateArray(v, attribute, value, parameters):
    if not isinstance(value, (list, tuple, dict)):
        return False
    if parameters and isinstance(value, dict):
        return all(key in parameters for key in value)
    return True


def validateList(v, attribute, value, parameters):
    return isinstance(value, (list, tuple))


def validateJson(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    try:
        json.loads(value)
        return True
    except ValueError:
        return False


def validateFile(v, attribute, value, parameters):
    return isUploadedFile(value) and value.isValid()


def validateImage(v, attribute, value, parameters):
    if not validateFile(v, attribute, value, parameters):
        return False
    mime = value.getMimeType()
    if mime == "image/svg+xml" and "allow_svg" not in parameters:
        return False
    return mime in IMAGE_MIMES


def validateMimes(v, attribute, value, parameters):
    if not validateFile(v, attribute, value, parameters):
        return False
    extension = value.guessExtension() or value.getClientOriginalExtension()
    allowed = {ext.lower().lstrip(".") for ext in parameters}
    if "jpg" in allowed:
        allowed.add("jpeg")
    if "jpeg" in allowed:
        allowed.add("jpg")
    return extension.lower() in allowed


def validateMimetypes(v, attribute, value, parameters):
    if not validateFile(v, attribute, value, parameters):
        return False
    mime = value.getMimeType()
    for allowed in parameters:
        if allowed.endswith("/*") and mime.startswith(allowed[:-1]):
            return True
        if mime == allowed:
            return True
    return False


def validateExtensions(v, attribute, value, parameters):
    if not validateFile(v, attribute, value, parameters):
        return False
    return value.getClientOriginalExtension().lower() in {ext.lower().lstrip(".") for ext in parameters}


def validateDimensions(v, attribute, value, parameters):
    if not validateFile(v, attribute, value, parameters):
        return False
    size = imageDimensions(value.content())
    if size is None:
        return False
    width, height = size
    constraints: dict[str, str] = {}
    for parameter in parameters:
        if "=" in parameter:
            key, _, setting = parameter.partition("=")
            constraints[key.strip()] = setting.strip()
    checks = {
        "width": lambda expected: width == int(expected),
        "height": lambda expected: height == int(expected),
        "min_width": lambda expected: width >= int(expected),
        "min_height": lambda expected: height >= int(expected),
        "max_width": lambda expected: width <= int(expected),
        "max_height": lambda expected: height <= int(expected),
        "ratio": lambda expected: _ratioMatches(width, height, expected),
    }
    return all(checks[key](expected) for key, expected in constraints.items() if key in checks)


def _ratioMatches(width: int, height: int, expected: str) -> bool:
    if "/" in expected:
        numerator, denominator = expected.split("/", 1)
        wanted = float(numerator) / float(denominator)
    else:
        wanted = float(expected)
    precision = 1 / (min(width, height) + 1)
    return abs(wanted - width / height) <= precision


def validateEnum(v, attribute, value, parameters):
    enumClass = parameters[0] if parameters else None
    if not (isinstance(enumClass, type) and issubclass(enumClass, Enum)):
        return False
    if isinstance(value, enumClass):
        return True
    try:
        enumClass(value)
        return True
    except (ValueError, TypeError):
        pass
    if isinstance(value, str):
        if value in enumClass.__members__:
            return True
        for member in enumClass:
            if _looseEquals(member.value, value):
                return True
    return False


# Strings ------------------------------------------------------------------------------------------

def validateAlpha(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    if "ascii" in parameters:
        return re.fullmatch(r"[A-Za-z]+", value) is not None
    return value.isalpha()


def validateAlphaNum(v, attribute, value, parameters):
    if not isinstance(value, str) or not value:
        return False
    if "ascii" in parameters:
        return re.fullmatch(r"[A-Za-z0-9]+", value) is not None
    return value.isalnum()


def validateAlphaDash(v, attribute, value, parameters):
    if not isinstance(value, str) or not value:
        return False
    if "ascii" in parameters:
        return re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None
    return all(character.isalnum() or character in "-_" for character in value)


def validateAscii(v, attribute, value, parameters):
    return isinstance(value, str) and value.isascii()


def validateLowercase(v, attribute, value, parameters):
    return isinstance(value, str) and value == value.lower()


def validateUppercase(v, attribute, value, parameters):
    return isinstance(value, str) and value == value.upper()


_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def validateEmail(v, attribute, value, parameters):
    if not isinstance(value, str) or len(value) > 320:
        return False
    local, _, domain = value.rpartition("@")
    if not local or len(local) > 64 or ".." in value or local.startswith(".") or local.endswith("."):
        return False
    if "strict" in parameters or "rfc" in parameters or not parameters or "filter" in parameters:
        if not _EMAIL.match(value):
            return False
    if "dns" in parameters:
        import socket

        try:
            socket.getaddrinfo(domain, None)
        except OSError:
            return False
    if "spoof" in parameters and not value.isascii():
        return False
    return True


def validateUrl(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    schemes = [scheme.lower() for scheme in parameters] or ["http", "https", "ftp", "ftps", "mailto", "file", "ssh", "git"]
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    if parts.scheme.lower() not in schemes:
        return False
    if parts.scheme.lower() in ("mailto", "file"):
        return bool(parts.path)
    return bool(parts.netloc) and " " not in value


def validateActiveUrl(v, attribute, value, parameters):
    if not validateUrl(v, attribute, value, ["http", "https"]):
        return False
    import socket

    host = urlsplit(value).hostname or ""
    try:
        socket.getaddrinfo(host, None)
        return True
    except OSError:
        return False


def validateUuid(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    try:
        parsed = uuidModule.UUID(value)
    except ValueError:
        return False
    if str(parsed) != value.lower():
        return False
    if parameters and parameters[0] not in ("max",):
        return parsed.version == int(parameters[0])
    return True


_ULID = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")


def validateUlid(v, attribute, value, parameters):
    return isinstance(value, str) and _ULID.match(value.upper()) is not None


def validateIp(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def validateIpv4(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    try:
        ipaddress.IPv4Address(value)
        return True
    except ValueError:
        return False


def validateIpv6(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    try:
        ipaddress.IPv6Address(value)
        return True
    except ValueError:
        return False


_MAC = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^([0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}$")


def validateMacAddress(v, attribute, value, parameters):
    return isinstance(value, str) and _MAC.match(value) is not None


_HEX_COLOR = re.compile(r"^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")


def validateHexColor(v, attribute, value, parameters):
    return isinstance(value, str) and _HEX_COLOR.match(value) is not None


def validateTimezone(v, attribute, value, parameters):
    if not isinstance(value, str):
        return False
    if value.upper() == "UTC":
        return True
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:
        return True
    try:
        ZoneInfo(value)
        return True
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return False


def _compilePattern(parameters: list[str]) -> re.Pattern:
    raw = ",".join(str(piece) for piece in parameters)
    if isinstance(parameters[0], re.Pattern):
        return parameters[0]
    flags = 0
    match = re.fullmatch(r"(.)(.*)\1([imsxu]*)", raw, re.DOTALL)
    if match and not match.group(1).isalnum() and match.group(1) not in "\\":
        raw = match.group(2)
        for flag in match.group(3):
            flags |= {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL, "x": re.VERBOSE, "u": re.UNICODE}[flag]
    return re.compile(raw, flags)


def validateRegex(v, attribute, value, parameters):
    _requireCount(parameters, 1, "regex")
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return False
    return _compilePattern(parameters).search(str(value)) is not None


def validateNotRegex(v, attribute, value, parameters):
    _requireCount(parameters, 1, "not_regex")
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return False
    return _compilePattern(parameters).search(str(value)) is None


def validateStartsWith(v, attribute, value, parameters):
    return isinstance(value, str) and any(value.startswith(str(prefix)) for prefix in parameters)


def validateDoesntStartWith(v, attribute, value, parameters):
    return isinstance(value, str) and not any(value.startswith(str(prefix)) for prefix in parameters)


def validateEndsWith(v, attribute, value, parameters):
    return isinstance(value, str) and any(value.endswith(str(suffix)) for suffix in parameters)


def validateDoesntEndWith(v, attribute, value, parameters):
    return isinstance(value, str) and not any(value.endswith(str(suffix)) for suffix in parameters)


# Sizes --------------------------------------------------------------------------------------------

def validateSize(v, attribute, value, parameters):
    _requireCount(parameters, 1, "size")
    return getSize(v, attribute, value) == toNumber(parameters[0])


def validateMin(v, attribute, value, parameters):
    _requireCount(parameters, 1, "min")
    return getSize(v, attribute, value) >= toNumber(parameters[0])


def validateMax(v, attribute, value, parameters):
    _requireCount(parameters, 1, "max")
    if isUploadedFile(value) and not value.isValid():
        return False
    return getSize(v, attribute, value) <= toNumber(parameters[0])


def validateBetween(v, attribute, value, parameters):
    _requireCount(parameters, 2, "between")
    size = getSize(v, attribute, value)
    return toNumber(parameters[0]) <= size <= toNumber(parameters[1])


def _compareWith(v, attribute, value, parameters, compare: Callable[[Any, Any], bool], rule: str) -> bool:
    _requireCount(parameters, 1, rule)
    other = v.getValue(parameters[0])
    if other is MISSING:
        if isNumeric(parameters[0]):
            if not isNumeric(value):
                return False
            return compare(toNumber(value), toNumber(parameters[0]))
        return False
    if isNumeric(value) and isNumeric(other) and v.hasRule(attribute, NUMERIC_RULES):
        return compare(toNumber(value), toNumber(other))
    if isinstance(value, str) and isinstance(other, str) and isNumeric(value) and isNumeric(other):
        return compare(toNumber(value), toNumber(other))
    if type(value) is not type(other) and not (isinstance(value, (int, float)) and isinstance(other, (int, float))):
        if isinstance(value, str) and isinstance(other, (int, float)):
            return False
        if isinstance(other, str) and isinstance(value, (int, float)):
            return False
    return compare(getSize(v, attribute, value), getSize(v, parameters[0], other))


def validateGt(v, attribute, value, parameters):
    return _compareWith(v, attribute, value, parameters, lambda left, right: left > right, "gt")


def validateGte(v, attribute, value, parameters):
    return _compareWith(v, attribute, value, parameters, lambda left, right: left >= right, "gte")


def validateLt(v, attribute, value, parameters):
    return _compareWith(v, attribute, value, parameters, lambda left, right: left < right, "lt")


def validateLte(v, attribute, value, parameters):
    return _compareWith(v, attribute, value, parameters, lambda left, right: left <= right, "lte")


def validateDigits(v, attribute, value, parameters):
    _requireCount(parameters, 1, "digits")
    text = str(value)
    return text.isdigit() and len(text) == int(parameters[0])


def validateDigitsBetween(v, attribute, value, parameters):
    _requireCount(parameters, 2, "digits_between")
    text = str(value)
    return text.isdigit() and int(parameters[0]) <= len(text) <= int(parameters[1])


def validateMinDigits(v, attribute, value, parameters):
    _requireCount(parameters, 1, "min_digits")
    text = str(value).lstrip("+-")
    return text.isdigit() and len(text) >= int(parameters[0])


def validateMaxDigits(v, attribute, value, parameters):
    _requireCount(parameters, 1, "max_digits")
    text = str(value).lstrip("+-")
    return text.isdigit() and len(text) <= int(parameters[0])


def validateMultipleOf(v, attribute, value, parameters):
    _requireCount(parameters, 1, "multiple_of")
    if not isNumeric(value) or not isNumeric(parameters[0]):
        return False
    step = Decimal(str(parameters[0]))
    if step == 0:
        return False
    try:
        return Decimal(str(value)) % step == 0
    except InvalidOperation:
        return False


# Sets and comparisons -----------------------------------------------------------------------------

def validateIn(v, attribute, value, parameters):
    if isinstance(value, (list, tuple, set)):
        return all(any(_looseEquals(item, option) for option in parameters) for item in value)
    return any(_looseEquals(value, option) for option in parameters)


def validateNotIn(v, attribute, value, parameters):
    return not any(_looseEquals(value, option) for option in parameters)


def validateInArray(v, attribute, value, parameters):
    _requireCount(parameters, 1, "in_array")
    if "*" in parameters[0]:
        candidates = v.valuesMatching(parameters[0])
        return any(_looseEquals(value, candidate) for candidate in candidates)
    other = v.getValue(parameters[0])
    if other is MISSING:
        return False
    if isinstance(other, dict):
        candidates = list(other.values())
    elif isinstance(other, (list, tuple, set)):
        candidates = list(other)
    else:
        candidates = [other]
    return any(_looseEquals(value, candidate) for candidate in candidates)


def validateContains(v, attribute, value, parameters):
    if not isinstance(value, (list, tuple, set)):
        return False
    return all(any(_looseEquals(item, needle) for item in value) for needle in parameters)


def validateDoesntContain(v, attribute, value, parameters):
    """The array holds none of the given values: 'tags' => 'doesnt_contain:spam,ads'."""
    if not isinstance(value, (list, tuple, set)):
        return False
    return not any(_looseEquals(item, needle) for item in value for needle in parameters)


def validateDistinct(v, attribute, value, parameters):
    siblings = v.siblingValues(attribute)
    strict = "strict" in parameters
    ignoreCase = "ignore_case" in parameters

    def normalise(item):
        if ignoreCase and isinstance(item, str):
            return item.lower()
        return item

    matches = 0
    for other in siblings:
        if strict:
            same = type(other) is type(value) and normalise(other) == normalise(value)
        else:
            same = _looseEquals(normalise(other), normalise(value))
        if same:
            matches += 1
    return matches <= 1


def validateSame(v, attribute, value, parameters):
    _requireCount(parameters, 1, "same")
    other = v.getValue(parameters[0])
    return other is not MISSING and other == value


def validateDifferent(v, attribute, value, parameters):
    _requireCount(parameters, 1, "different")
    for other in parameters:
        otherValue = v.getValue(other)
        if otherValue is MISSING:
            continue
        if otherValue == value:
            return False
    return True


def validateConfirmed(v, attribute, value, parameters):
    confirmation = parameters[0] if parameters else f"{attribute}_confirmation"
    return validateSame(v, attribute, value, [confirmation])


# Dates --------------------------------------------------------------------------------------------

def validateDate(v, attribute, value, parameters):
    if isinstance(value, (datetime, date)):
        return True
    if not isinstance(value, str) or isNumeric(value):
        return False
    return parseDate(value) is not None


def validateDateFormat(v, attribute, value, parameters):
    _requireCount(parameters, 1, "date_format")
    if not isinstance(value, str):
        return False
    return any(parseDate(value, _phpToPython(format)) is not None for format in parameters)


_PHP_FORMAT = {"Y": "%Y", "y": "%y", "m": "%m", "n": "%m", "d": "%d", "j": "%d", "H": "%H", "G": "%H", "h": "%I",
               "g": "%I", "i": "%M", "s": "%S", "A": "%p", "a": "%p", "D": "%a", "l": "%A", "M": "%b", "F": "%B",
               "u": "%f", "T": "%Z", "e": "%Z", "P": "%z", "O": "%z", "U": "%s", "N": "%u", "w": "%w", "z": "%j"}


def _phpToPython(format: str) -> str:
    """Laravel writes date formats in PHP's letters; `%` means it is already Python's."""
    if "%" in format:
        return format
    out = []
    escaped = False
    for character in format:
        if escaped:
            out.append(character)
            escaped = False
        elif character == "\\":
            escaped = True
        else:
            out.append(_PHP_FORMAT.get(character, character))
    return "".join(out)


def validateAfter(v, attribute, value, parameters):
    _requireCount(parameters, 1, "after")
    pair = _comparableDates(v, attribute, value, parameters[0])
    return pair is not None and pair[0] > pair[1]


def validateAfterOrEqual(v, attribute, value, parameters):
    _requireCount(parameters, 1, "after_or_equal")
    pair = _comparableDates(v, attribute, value, parameters[0])
    return pair is not None and pair[0] >= pair[1]


def validateBefore(v, attribute, value, parameters):
    _requireCount(parameters, 1, "before")
    pair = _comparableDates(v, attribute, value, parameters[0])
    return pair is not None and pair[0] < pair[1]


def validateBeforeOrEqual(v, attribute, value, parameters):
    _requireCount(parameters, 1, "before_or_equal")
    pair = _comparableDates(v, attribute, value, parameters[0])
    return pair is not None and pair[0] <= pair[1]


def validateDateEquals(v, attribute, value, parameters):
    _requireCount(parameters, 1, "date_equals")
    pair = _comparableDates(v, attribute, value, parameters[0])
    return pair is not None and pair[0] == pair[1]


# Database -----------------------------------------------------------------------------------------

def validateExists(v, attribute, value, parameters):
    _requireCount(parameters, 1, "exists")
    verifier = v.getPresenceVerifier()
    table, column = _tableAndColumn(attribute, parameters)
    extra = parameters[2] if len(parameters) > 2 and isinstance(parameters[2], dict) else {}
    if isinstance(value, (list, tuple, set)):
        values = list(value)
        if not values:
            return True
        return verifier.getMultiCount(table, column, values, extra) >= len(set(values))
    return verifier.getCount(table, column, value, None, None, extra) > 0


def validateUnique(v, attribute, value, parameters):
    _requireCount(parameters, 1, "unique")
    verifier = v.getPresenceVerifier()
    table, column = _tableAndColumn(attribute, parameters)
    ignoreId = parameters[2] if len(parameters) > 2 and parameters[2] not in ("NULL", "null", None, "") else None
    idColumn = parameters[3] if len(parameters) > 3 else "id"
    extra = parameters[4] if len(parameters) > 4 and isinstance(parameters[4], dict) else {}
    return verifier.getCount(table, column, value, ignoreId, idColumn, extra) == 0


def _tableAndColumn(attribute: str, parameters: list) -> tuple[str, str]:
    table = str(parameters[0])
    column = parameters[1] if len(parameters) > 1 and parameters[1] not in ("NULL", "null", None, "") else attribute.split(".")[-1]
    if "." in table and len(parameters) < 2:
        table, column = table.rsplit(".", 1)
    return table, str(column)


# Flow ---------------------------------------------------------------------------------------------

def validateNullable(v, attribute, value, parameters):
    return True


def validateSometimes(v, attribute, value, parameters):
    return True


def validateBail(v, attribute, value, parameters):
    return True


def validateExclude(v, attribute, value, parameters):
    return True


def validateExcludeIf(v, attribute, value, parameters):
    return True


def validateExcludeUnless(v, attribute, value, parameters):
    return True


def validateExcludeWith(v, attribute, value, parameters):
    return True


def validateExcludeWithout(v, attribute, value, parameters):
    return True


RULES: dict[str, Callable] = {
    "accepted": validateAccepted, "accepted_if": validateAcceptedIf, "active_url": validateActiveUrl,
    "after": validateAfter, "after_or_equal": validateAfterOrEqual, "alpha": validateAlpha,
    "alpha_dash": validateAlphaDash, "alpha_num": validateAlphaNum, "array": validateArray, "ascii": validateAscii,
    "bail": validateBail, "before": validateBefore, "before_or_equal": validateBeforeOrEqual,
    "between": validateBetween, "boolean": validateBoolean, "confirmed": validateConfirmed,
    "contains": validateContains, "doesnt_contain": validateDoesntContain, "date": validateDate, "date_equals": validateDateEquals,
    "date_format": validateDateFormat, "decimal": validateDecimal, "declined": validateDeclined,
    "declined_if": validateDeclinedIf, "different": validateDifferent, "digits": validateDigits,
    "digits_between": validateDigitsBetween, "dimensions": validateDimensions, "distinct": validateDistinct,
    "doesnt_end_with": validateDoesntEndWith, "doesnt_start_with": validateDoesntStartWith, "email": validateEmail,
    "ends_with": validateEndsWith, "enum": validateEnum, "exclude": validateExclude, "exclude_if": validateExcludeIf,
    "exclude_unless": validateExcludeUnless, "exclude_with": validateExcludeWith,
    "exclude_without": validateExcludeWithout, "exists": validateExists, "extensions": validateExtensions,
    "file": validateFile, "filled": validateFilled, "gt": validateGt, "gte": validateGte,
    "hex_color": validateHexColor, "image": validateImage, "in": validateIn, "in_array": validateInArray,
    "integer": validateInteger, "ip": validateIp, "ipv4": validateIpv4, "ipv6": validateIpv6, "json": validateJson,
    "list": validateList, "lowercase": validateLowercase, "lt": validateLt, "lte": validateLte,
    "mac_address": validateMacAddress, "max": validateMax, "max_digits": validateMaxDigits, "mimes": validateMimes,
    "mimetypes": validateMimetypes, "min": validateMin, "min_digits": validateMinDigits, "missing": validateMissing,
    "missing_if": validateMissingIf, "missing_unless": validateMissingUnless, "missing_with": validateMissingWith,
    "missing_with_all": validateMissingWithAll, "multiple_of": validateMultipleOf, "not_in": validateNotIn,
    "not_regex": validateNotRegex, "nullable": validateNullable, "numeric": validateNumeric,
    "present": validatePresent, "present_if": validatePresentIf, "present_unless": validatePresentUnless,
    "present_with": validatePresentWith, "present_with_all": validatePresentWithAll, "prohibited": validateProhibited,
    "prohibited_if": validateProhibitedIf, "prohibited_if_accepted": validateProhibitedIfAccepted,
    "prohibited_if_declined": validateProhibitedIfDeclined, "prohibited_unless": validateProhibitedUnless,
    "prohibits": validateProhibits, "regex": validateRegex, "required": validateRequired,
    "required_array_keys": validateRequiredArrayKeys, "required_if": validateRequiredIf,
    "required_if_accepted": validateRequiredIfAccepted, "required_if_declined": validateRequiredIfDeclined,
    "required_unless": validateRequiredUnless, "required_with": validateRequiredWith,
    "required_with_all": validateRequiredWithAll, "required_without": validateRequiredWithout,
    "required_without_all": validateRequiredWithoutAll, "same": validateSame, "size": validateSize,
    "sometimes": validateSometimes, "starts_with": validateStartsWith, "string": validateString,
    "timezone": validateTimezone, "ulid": validateUlid, "unique": validateUnique, "uppercase": validateUppercase,
    "url": validateUrl, "uuid": validateUuid,
}

# Rules that run even when the field is missing or empty.
IMPLICIT = {
    "accepted", "accepted_if", "declined", "declined_if", "filled", "missing", "missing_if", "missing_unless",
    "missing_with", "missing_with_all", "present", "present_if", "present_unless", "present_with",
    "present_with_all", "required", "required_if", "required_if_accepted", "required_if_declined",
    "required_unless", "required_with", "required_with_all", "required_without", "required_without_all",
    "required_array_keys", "prohibited", "prohibited_if", "prohibited_if_accepted", "prohibited_if_declined",
    "prohibited_unless", "prohibits", "exclude", "exclude_if", "exclude_unless", "exclude_with", "exclude_without",
}

# Rules whose first parameter names another field; messages print it as :other.
DEPENDENT = {
    "accepted_if", "after", "after_or_equal", "before", "before_or_equal", "date_equals", "declined_if", "different",
    "exclude_if", "exclude_unless", "gt", "gte", "in_array", "lt", "lte", "missing_if", "missing_unless",
    "present_if", "present_unless", "prohibited_if", "prohibited_if_accepted", "prohibited_if_declined",
    "prohibited_unless", "prohibits", "required_if", "required_if_accepted", "required_if_declined",
    "required_unless", "same",
}

SIZE_RULES = {"size", "between", "min", "max", "gt", "gte", "lt", "lte"}

# Rules that stop later rules for the field when they fail (Laravel's $implicitRules presence check).
PRESENCE_RULES = {"required", "required_if", "required_unless", "required_with", "required_with_all",
                  "required_without", "required_without_all", "present", "filled"}

# Rules that need no value at all: validated against the raw array of inputs.
EXCLUDING = {"exclude", "exclude_if", "exclude_unless", "exclude_with", "exclude_without"}


def shouldExclude(v, name: str, attribute: str, value: Any, parameters: list) -> bool:
    """Whether an exclude_* rule removes the field from the validated data."""
    if name == "exclude":
        return True
    if name == "exclude_if":
        _requireCount(parameters, 2, "exclude_if")
        return _otherMatches(v, parameters)
    if name == "exclude_unless":
        _requireCount(parameters, 2, "exclude_unless")
        return not _otherMatches(v, parameters)
    if name == "exclude_with":
        return _anyPresent(v, parameters)
    if name == "exclude_without":
        return not _allPresent(v, parameters)
    return False
