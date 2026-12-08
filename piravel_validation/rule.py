"""Rule objects, for rules that read better built than spelled:

    Rule.in_(['draft', 'published'])
    Rule.unique('users').ignore(user.id)
    Rule.exists('posts', 'id').where(lambda query: query.where('published', True))
    Rule.requiredIf(lambda: user.isAdmin())
    Password.min(8).letters().mixedCase().numbers().symbols()

A rule object either compiles to a built-in rule (`toRule()` returns a name and parameters)
or validates on its own (`validate(attribute, value, fail)`), the shape a custom rule class
takes too.
"""

from __future__ import annotations

import hashlib
import re
from enum import Enum
from typing import Any, Callable, Iterable


class ValidationRule:
    """Base for custom rules: implement validate(attribute, value, fail)."""

    implicit = False

    def validate(this, attribute: str, value: Any, fail: Callable[[str], Any]) -> None:
        raise NotImplementedError

    def setData(this, data: dict) -> "ValidationRule":
        this.data = data
        return this

    def setValidator(this, validator: Any) -> "ValidationRule":
        this.validator = validator
        return this


class ImplicitRule(ValidationRule):
    """A custom rule that also runs when the field is missing or empty."""

    implicit = True


class CompiledRule:
    """A rule object that stands for a built-in rule with parameters."""

    def toRule(this) -> tuple[str, list[Any]]:
        raise NotImplementedError


class In(CompiledRule):
    def __init__(this, values: Iterable[Any]) -> None:
        this.values = _flattenValues(values)

    def toRule(this) -> tuple[str, list[Any]]:
        return "in", list(this.values)

    def __str__(this) -> str:
        return "in:" + ",".join(str(value) for value in this.values)


class NotIn(CompiledRule):
    def __init__(this, values: Iterable[Any]) -> None:
        this.values = _flattenValues(values)

    def toRule(this) -> tuple[str, list[Any]]:
        return "not_in", list(this.values)


def _flattenValues(values: Iterable[Any]) -> list[Any]:
    out = []
    for value in ([values] if isinstance(values, (str, bytes)) else values):
        if isinstance(value, type) and issubclass(value, Enum):
            out.extend(member.value for member in value)
        elif isinstance(value, Enum):
            out.append(value.value)
        else:
            out.append(value)
    return out


class DatabaseRule(CompiledRule):
    """Shared by exists and unique: a table, a column and extra where clauses."""

    name = ""

    def __init__(this, table: str, column: str | None = None) -> None:
        this.table = _tableName(table)
        this.column = column
        this.wheres: list[tuple] = []
        this.using: Callable[[Any], Any] | None = None

    def where(this, column: Any, value: Any = None) -> "DatabaseRule":
        if callable(column):
            this.using = column
        elif isinstance(column, (list, tuple, set)) or (value is not None and isinstance(value, (list, tuple, set))):
            this.wheres.append(("in", column, list(value)))
        else:
            this.wheres.append(("=", column, value))
        return this

    def whereNot(this, column: str, value: Any) -> "DatabaseRule":
        this.wheres.append(("!=", column, value))
        return this

    def whereNull(this, column: str) -> "DatabaseRule":
        this.wheres.append(("null", column, None))
        return this

    def whereNotNull(this, column: str) -> "DatabaseRule":
        this.wheres.append(("notnull", column, None))
        return this

    def whereIn(this, column: str, values: Iterable[Any]) -> "DatabaseRule":
        this.wheres.append(("in", column, list(values)))
        return this

    def whereNotIn(this, column: str, values: Iterable[Any]) -> "DatabaseRule":
        this.wheres.append(("notin", column, list(values)))
        return this

    def withoutTrashed(this, column: str = "deleted_at") -> "DatabaseRule":
        return this.whereNull(column)

    def onlyTrashed(this, column: str = "deleted_at") -> "DatabaseRule":
        return this.whereNotNull(column)

    def extra(this) -> dict[str, Any]:
        return {"wheres": list(this.wheres), "using": this.using}


class Exists(DatabaseRule):
    name = "exists"

    def toRule(this) -> tuple[str, list[Any]]:
        return "exists", [this.table, this.column or "NULL", this.extra()]


class Unique(DatabaseRule):
    name = "unique"

    def __init__(this, table: str, column: str | None = None) -> None:
        super().__init__(table, column)
        this.ignoreId: Any = None
        this.idColumn = "id"

    def ignore(this, identifier: Any, idColumn: str | None = None) -> "Unique":
        if hasattr(identifier, "getKey"):
            this.idColumn = idColumn or getattr(identifier, "getKeyName", lambda: "id")()
            this.ignoreId = identifier.getKey()
        else:
            this.ignoreId = identifier
            this.idColumn = idColumn or "id"
        return this

    def ignoreModel(this, model: Any, idColumn: str | None = None) -> "Unique":
        return this.ignore(model, idColumn)

    def toRule(this) -> tuple[str, list[Any]]:
        ignoreId = "NULL" if this.ignoreId is None else this.ignoreId
        return "unique", [this.table, this.column or "NULL", ignoreId, this.idColumn, this.extra()]


def _tableName(table: Any) -> str:
    """A Model class, a model instance or a plain table name."""
    if isinstance(table, str):
        return table
    name = getattr(table, "table", None) or getattr(table, "getTable", lambda: None)()
    if callable(name):
        name = name()
    return str(name) if name else str(table)


class Conditional(CompiledRule):
    """requiredIf / excludeIf / prohibitedIf with a bool or a callable."""

    def __init__(this, name: str, condition: Any) -> None:
        this.name = name
        this.condition = condition

    def toRule(this) -> tuple[str, list[Any]]:
        truth = this.condition() if callable(this.condition) else bool(this.condition)
        return (this.name if truth else "", [])


class EnumRule(ValidationRule):
    def __init__(this, enumClass: type[Enum]) -> None:
        this.enumClass = enumClass
        this._only: list[Any] | None = None
        this._exclude: list[Any] = []

    def only(this, members: Iterable[Any]) -> "EnumRule":
        this._only = list(members)
        return this

    def exclude(this, members: Iterable[Any]) -> "EnumRule":
        this._exclude = list(members)
        return this

    def toRule(this) -> tuple[str, list[Any]]:
        return "enum", [this.enumClass]

    def validate(this, attribute: str, value: Any, fail: Callable[[str], Any]) -> None:
        from piravel_validation.rules import validateEnum

        if not validateEnum(None, attribute, value, [this.enumClass]):
            fail(_message("enum"))
            return
        member = value if isinstance(value, this.enumClass) else _memberFor(this.enumClass, value)
        if this._only is not None and member not in this._only:
            fail(_message("enum"))
        elif member in this._exclude:
            fail(_message("enum"))


def _memberFor(enumClass: type[Enum], value: Any) -> Enum | None:
    try:
        return enumClass(value)
    except (ValueError, TypeError):
        pass
    if isinstance(value, str) and value in enumClass.__members__:
        return enumClass.__members__[value]
    for member in enumClass:
        if str(member.value) == str(value):
            return member
    return None


class Dimensions(CompiledRule):
    def __init__(this, constraints: dict[str, Any] | None = None) -> None:
        this.constraints = dict(constraints or {})

    def width(this, value: int) -> "Dimensions":
        this.constraints["width"] = value
        return this

    def height(this, value: int) -> "Dimensions":
        this.constraints["height"] = value
        return this

    def minWidth(this, value: int) -> "Dimensions":
        this.constraints["min_width"] = value
        return this

    def minHeight(this, value: int) -> "Dimensions":
        this.constraints["min_height"] = value
        return this

    def maxWidth(this, value: int) -> "Dimensions":
        this.constraints["max_width"] = value
        return this

    def maxHeight(this, value: int) -> "Dimensions":
        this.constraints["max_height"] = value
        return this

    def ratio(this, value: float | str) -> "Dimensions":
        this.constraints["ratio"] = value
        return this

    def toRule(this) -> tuple[str, list[Any]]:
        return "dimensions", [f"{key}={value}" for key, value in this.constraints.items()]


class File(ValidationRule):
    """Rule.file() / File.types(['pdf']).min(10).max(1024); File.image() adds the image check."""

    def __init__(this) -> None:
        this._image = False
        this._types: list[str] = []
        this._min: float | None = None
        this._max: float | None = None
        this._dimensions: Dimensions | None = None

    @classmethod
    def types(cls, mimetypes: Iterable[str] | str) -> "File":
        return cls().withTypes(mimetypes)

    @classmethod
    def image(cls) -> "File":
        rule = cls()
        rule._image = True
        return rule

    def withTypes(this, mimetypes: Iterable[str] | str) -> "File":
        this._types = [mimetypes] if isinstance(mimetypes, str) else list(mimetypes)
        return this

    def extensions(this, extensions: Iterable[str] | str) -> "File":
        return this.withTypes(extensions)

    def min(this, kilobytes: float | str) -> "File":
        this._min = _toKilobytes(kilobytes)
        return this

    def max(this, kilobytes: float | str) -> "File":
        this._max = _toKilobytes(kilobytes)
        return this

    def size(this, kilobytes: float | str) -> "File":
        this._min = this._max = _toKilobytes(kilobytes)
        return this

    def dimensions(this, dimensions: Dimensions) -> "File":
        this._dimensions = dimensions
        return this

    def rules(this) -> list[Any]:
        rules: list[Any] = ["image"] if this._image else ["file"]
        if this._types:
            if any("/" in kind for kind in this._types):
                rules.append("mimetypes:" + ",".join(this._types))
            else:
                rules.append("mimes:" + ",".join(this._types))
        if this._min is not None:
            rules.append(f"min:{this._min:g}")
        if this._max is not None:
            rules.append(f"max:{this._max:g}")
        if this._dimensions is not None:
            rules.append(this._dimensions)
        return rules

    def validate(this, attribute: str, value: Any, fail: Callable[[str], Any]) -> None:
        validator = this.validator.__class__(this.data if hasattr(this, "data") else {attribute: value},
                                             {attribute: this.rules()}, this.validator.customMessages,
                                             this.validator.customAttributes)
        if validator.fails():
            for message in validator.errors().all():
                fail(message)


def _toKilobytes(size: float | str) -> float:
    if isinstance(size, (int, float)):
        return float(size)
    text = str(size).strip().lower()
    match = re.fullmatch(r"([\d.]+)\s*(kb|mb|gb|b)?", text)
    if not match:
        raise ValueError(f"Unknown file size: {size}")
    amount = float(match.group(1))
    return amount * {"b": 1 / 1024, "kb": 1, "mb": 1024, "gb": 1024 * 1024, None: 1}[match.group(2)]


class Password(ValidationRule):
    """Laravel's Password rule: Password.min(8).letters().mixedCase().numbers().symbols().uncompromised()."""

    _defaults: Callable[[], "Password"] | None = None
    compromisedChecker: Callable[[str, int], bool] | None = None

    def __init__(this, minimum: int = 8) -> None:
        this._min = minimum
        this._max: int | None = None
        this._letters = False
        this._mixedCase = False
        this._numbers = False
        this._symbols = False
        this._uncompromised = False
        this._threshold = 0
        this._customRules: list[Any] = []

    @classmethod
    def min(cls, minimum: int) -> "Password":
        return cls(minimum)

    @classmethod
    def defaults(cls, callback: Callable[[], "Password"] | None = None) -> "Password | None":
        if callback is not None:
            cls._defaults = callback
            return None
        return cls._defaults() if cls._defaults else cls(8)

    @classmethod
    def default(cls) -> "Password":
        return cls.defaults() or cls(8)

    @classmethod
    def required(cls) -> list[Any]:
        return ["required", cls.default()]

    @classmethod
    def sometimes(cls) -> list[Any]:
        return ["sometimes", cls.default()]

    def max(this, maximum: int) -> "Password":
        this._max = maximum
        return this

    def letters(this) -> "Password":
        this._letters = True
        return this

    def mixedCase(this) -> "Password":
        this._mixedCase = True
        return this

    def numbers(this) -> "Password":
        this._numbers = True
        return this

    def symbols(this) -> "Password":
        this._symbols = True
        return this

    def uncompromised(this, threshold: int = 0) -> "Password":
        this._uncompromised = True
        this._threshold = threshold
        return this

    def rules(this, rules: Iterable[Any]) -> "Password":
        this._customRules.extend(rules)
        return this

    def validate(this, attribute: str, value: Any, fail: Callable[[str], Any]) -> None:
        from piravel_validation.messages import MESSAGES

        passwordMessages = MESSAGES["password"]
        if not isinstance(value, str):
            fail(MESSAGES["string"])
            return
        if len(value) < this._min:
            fail(MESSAGES["min"]["string"].replace(":min", str(this._min)))
        if this._max is not None and len(value) > this._max:
            fail(MESSAGES["max"]["string"].replace(":max", str(this._max)))
        if this._letters and not re.search(r"[^\W\d_]", value):
            fail(passwordMessages["letters"])
        if this._mixedCase and not (re.search(r"[a-z]", value) and re.search(r"[A-Z]", value)):
            fail(passwordMessages["mixed"])
        if this._numbers and not re.search(r"\d", value):
            fail(passwordMessages["numbers"])
        if this._symbols and not re.search(r"[^\w\s]|_", value):
            fail(passwordMessages["symbols"])
        if this._uncompromised and this.isCompromised(value):
            fail(passwordMessages["uncompromised"])
        if this._customRules:
            validator = this.validator.__class__({attribute: value}, {attribute: this._customRules},
                                                 this.validator.customMessages, this.validator.customAttributes)
            if validator.fails():
                for message in validator.errors().all():
                    fail(message)

    def isCompromised(this, value: str) -> bool:
        checker = Password.compromisedChecker or haveIBeenPwned
        return checker(value, this._threshold)


def haveIBeenPwned(value: str, threshold: int = 0) -> bool:
    """k-anonymity lookup against Have I Been Pwned: only the first five hash characters leave the machine."""
    import urllib.request

    digest = hashlib.sha1(value.encode("utf-8")).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    request = urllib.request.Request(f"https://api.pwnedpasswords.com/range/{prefix}",
                                     headers={"User-Agent": "piravel-validation", "Add-Padding": "true"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read().decode("utf-8", "ignore")
    except OSError:
        return False
    for line in body.splitlines():
        candidate, _, count = line.strip().partition(":")
        if candidate == suffix:
            return int(count or 0) > threshold
    return False


class Rule:
    """Laravel's Rule facade."""

    @staticmethod
    def in_(values: Iterable[Any], *more: Any) -> In:
        return In(list(values) + list(more) if more else values)

    @staticmethod
    def notIn(values: Iterable[Any], *more: Any) -> NotIn:
        return NotIn(list(values) + list(more) if more else values)

    @staticmethod
    def exists(table: Any, column: str | None = None) -> Exists:
        return Exists(table, column)

    @staticmethod
    def unique(table: Any, column: str | None = None) -> Unique:
        return Unique(table, column)

    @staticmethod
    def requiredIf(condition: Any) -> Conditional:
        return Conditional("required", condition)

    @staticmethod
    def excludeIf(condition: Any) -> Conditional:
        return Conditional("exclude", condition)

    @staticmethod
    def prohibitedIf(condition: Any) -> Conditional:
        return Conditional("prohibited", condition)

    @staticmethod
    def enum(enumClass: type[Enum]) -> EnumRule:
        return EnumRule(enumClass)

    @staticmethod
    def dimensions(constraints: dict[str, Any] | None = None) -> Dimensions:
        return Dimensions(constraints)

    @staticmethod
    def file() -> File:
        return File()

    @staticmethod
    def imageFile() -> File:
        return File.image()

    @staticmethod
    def when(condition: Any, rules: Any, defaultRules: Any = None) -> "When":
        return When(condition, rules, defaultRules)

    @staticmethod
    def unless(condition: Any, rules: Any, defaultRules: Any = None) -> "When":
        return When(lambda: not (condition() if callable(condition) else condition), rules, defaultRules)

    @staticmethod
    def array(keys: Iterable[str] | None = None) -> str:
        return "array" if not keys else "array:" + ",".join(keys)

    @staticmethod
    def password() -> type[Password]:
        return Password


class When:
    """Rule.when(cond, 'required|min:3', 'nullable'): expands into whichever branch applies."""

    def __init__(this, condition: Any, rules: Any, defaultRules: Any = None) -> None:
        this.condition = condition
        this.rules = rules
        this.defaultRules = defaultRules

    def resolve(this, data: dict) -> list[Any]:
        truth = this.condition(data) if callable(this.condition) and _accepts(this.condition, 1) else (
            this.condition() if callable(this.condition) else bool(this.condition))
        chosen = this.rules if truth else this.defaultRules
        if chosen is None:
            return []
        if isinstance(chosen, str):
            return chosen.split("|")
        return list(chosen) if isinstance(chosen, (list, tuple)) else [chosen]


def _accepts(function: Callable, count: int) -> bool:
    import inspect

    try:
        return len(inspect.signature(function).parameters) >= count
    except (TypeError, ValueError):
        return False


def _message(rule: str) -> str:
    from piravel_validation.messages import MESSAGES

    message = MESSAGES.get(rule, "The :attribute field is invalid.")
    return message if isinstance(message, str) else message["string"]
