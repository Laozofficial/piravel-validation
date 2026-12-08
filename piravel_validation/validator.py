"""Laravel's Validator in Python.

    validator = Validator(request.all(), {
        'title': 'required|string|max:255',
        'tags.*': 'string|distinct',
        'status': ['required', Rule.in_(['draft', 'published'])],
    })
    if validator.fails():
        return back().withErrors(validator).withInput()
    post = Post.create(validator.validated())

Or in one line, raising ValidationException (which the framework turns into 422 JSON or a
redirect back): `data = Validator(request.all(), rules).validate()`.
"""

from __future__ import annotations

import copy
import fnmatch
import inspect
import re
from typing import Any, Callable, Iterable

from piravel_validation.bag import MessageBag
from piravel_validation.exceptions import ValidationException
from piravel_validation.messages import FALLBACK, MESSAGES
from piravel_validation.rule import CompiledRule, ValidationRule, When
from piravel_validation.rules import (
    DEPENDENT, EXCLUDING, IMPLICIT, MISSING, RULES, SIZE_RULES, _phpToPython, getSize, isEmptyValue, shouldExclude,
    sizeKind,
)


class ParsedRule:
    __slots__ = ("name", "parameters", "object", "raw")

    def __init__(this, name: str, parameters: list[Any], object: Any = None, raw: Any = None) -> None:
        this.name = name
        this.parameters = parameters
        this.object = object
        this.raw = raw

    def __repr__(this) -> str:
        return f"ParsedRule({this.name!r}, {this.parameters!r})"


class Validator:
    _extensions: dict[str, tuple[Callable, bool]] = {}
    _extensionMessages: dict[str, str] = {}
    _replacers: dict[str, Callable] = {}
    _messageOverrides: dict[str, Any] = {}
    presenceVerifier: Any = None

    def __init__(this, data: dict[str, Any] | None, rules: dict[str, Any] | None, messages: dict[str, str] | None = None,
                 attributes: dict[str, str] | None = None) -> None:
        this.data: dict[str, Any] = dict(data or {})
        this.initialRules: dict[str, Any] = dict(rules or {})
        this.customMessages: dict[str, str] = dict(messages or {})
        this.customAttributes: dict[str, str] = dict(attributes or {})
        this.customValues: dict[str, dict[str, str]] = {}
        this.rules: dict[str, list[ParsedRule]] = {}
        this.implicitAttributes: dict[str, list[str]] = {}
        this.messages: MessageBag | None = None
        this.failedRules: dict[str, dict[str, list[Any]]] = {}
        this.excludeAttributes: set[str] = set()
        this.afterCallbacks: list[Callable[["Validator"], Any]] = []
        this.conditionalRules: list[tuple[str, Any, Callable]] = []
        this.stopOnFirstFailureFlag = False
        this.currentRule: ParsedRule | None = None

    # Facade-style constructors -----------------------------------------------------------------------

    @classmethod
    def make(cls, data: dict[str, Any] | None, rules: dict[str, Any] | None, messages: dict[str, str] | None = None,
             attributes: dict[str, str] | None = None) -> "Validator":
        return cls(data, rules, messages, attributes)

    # Running -----------------------------------------------------------------------------------------

    def passes(this) -> bool:
        this.messages = MessageBag()
        this.failedRules = {}
        this.excludeAttributes = set()
        this.implicitAttributes = {}
        this.rules = this._explodeRules(this.initialRules)
        this._applyConditionalRules()
        for attribute in list(this.rules):
            if this._isExcluded(attribute):
                continue
            for rule in list(this.rules[attribute]):
                this._validateAttribute(attribute, rule)
                if this._isExcluded(attribute) or this._shouldStopValidating(attribute):
                    break
            if this.stopOnFirstFailureFlag and this.messages.isNotEmpty():
                break
        for callback in this.afterCallbacks:
            callback(this)
        return this.messages.isEmpty()

    def fails(this) -> bool:
        return not this.passes()

    def validate(this) -> dict[str, Any]:
        if this.fails():
            raise ValidationException(this)
        return this.validated()

    def validateWithBag(this, errorBag: str) -> dict[str, Any]:
        if this.fails():
            raise ValidationException(this, errorBag=errorBag)
        return this.validated()

    def validated(this) -> dict[str, Any]:
        if this.messages is None:
            this.passes()
        if this.messages.isNotEmpty():
            raise ValidationException(this)
        result: dict[str, Any] = {}
        for attribute in this.rules:
            if "*" in attribute or this._isExcluded(attribute):
                continue
            value = this.getValue(attribute)
            if value is MISSING:
                continue
            dataSet(result, attribute, copy.deepcopy(value) if isinstance(value, (list, dict)) else value)
        for excluded in this.excludeAttributes:
            dataForget(result, excluded)
        return result

    def safe(this, keys: Iterable[str] | None = None) -> "ValidatedInput | dict[str, Any]":
        validated = ValidatedInput(this.validated())
        return validated.only(*keys) if keys else validated

    def errors(this) -> MessageBag:
        if this.messages is None:
            this.passes()
        return this.messages

    def getMessageBag(this) -> MessageBag:
        return this.errors()

    def failed(this) -> dict[str, dict[str, list[Any]]]:
        if this.messages is None:
            this.passes()
        return this.failedRules

    def invalid(this) -> dict[str, Any]:
        if this.messages is None:
            this.passes()
        return {key: this.getValue(key) for key in this.messages.keys() if this.getValue(key) is not MISSING}

    def valid(this) -> dict[str, Any]:
        if this.messages is None:
            this.passes()
        result: dict[str, Any] = {}
        for attribute in this.rules:
            if "*" in attribute or this.messages.has(attribute) or this._isExcluded(attribute):
                continue
            value = this.getValue(attribute)
            if value is not MISSING:
                dataSet(result, attribute, value)
        return result

    # Configuring -------------------------------------------------------------------------------------

    def after(this, callback: Callable[["Validator"], Any]) -> "Validator":
        this.afterCallbacks.append(callback)
        return this

    def sometimes(this, attribute: str | list[str], rules: Any, callback: Callable) -> "Validator":
        for name in (attribute if isinstance(attribute, list) else [attribute]):
            this.conditionalRules.append((name, rules, callback))
        return this

    def stopOnFirstFailure(this, stop: bool = True) -> "Validator":
        this.stopOnFirstFailureFlag = stop
        return this

    def setAttributeNames(this, attributes: dict[str, str]) -> "Validator":
        this.customAttributes.update(attributes)
        return this

    def addCustomAttributes(this, attributes: dict[str, str]) -> "Validator":
        return this.setAttributeNames(attributes)

    def setCustomMessages(this, messages: dict[str, str]) -> "Validator":
        this.customMessages.update(messages)
        return this

    def addCustomValues(this, values: dict[str, dict[str, str]]) -> "Validator":
        this.customValues.update(values)
        return this

    def setData(this, data: dict[str, Any]) -> "Validator":
        this.data = dict(data)
        this.messages = None
        return this

    def getData(this) -> dict[str, Any]:
        return this.data

    def setRules(this, rules: dict[str, Any]) -> "Validator":
        this.initialRules = dict(rules)
        this.messages = None
        return this

    def addRules(this, rules: dict[str, Any]) -> "Validator":
        for attribute, newRules in rules.items():
            existing = this.initialRules.get(attribute)
            if existing is None:
                this.initialRules[attribute] = newRules
            else:
                this.initialRules[attribute] = _asList(existing) + _asList(newRules)
        this.messages = None
        return this

    def getRules(this) -> dict[str, Any]:
        return this.initialRules

    def addFailure(this, attribute: str, rule: str, parameters: list[Any] | None = None) -> None:
        if this.messages is None:
            this.messages = MessageBag()
        parameters = list(parameters or [])
        name = _snake(rule)
        message = this._makeReplacements(this._getMessage(attribute, name), attribute, name, parameters)
        this.messages.add(attribute, message)
        this.failedRules.setdefault(attribute, {})[name] = parameters

    # Class-level extension points -------------------------------------------------------------------

    @classmethod
    def extend(cls, rule: str, callback: Callable, message: str | None = None) -> None:
        """Validator.extend('foo', lambda attribute, value, parameters, validator: ..., 'The :attribute must be foo.')"""
        cls._extensions[_snake(rule)] = (callback, False)
        if message is not None:
            cls._extensionMessages[_snake(rule)] = message

    @classmethod
    def extendImplicit(cls, rule: str, callback: Callable, message: str | None = None) -> None:
        cls._extensions[_snake(rule)] = (callback, True)
        if message is not None:
            cls._extensionMessages[_snake(rule)] = message

    @classmethod
    def replacer(cls, rule: str, callback: Callable) -> None:
        """Validator.replacer('foo', lambda message, attribute, rule, parameters: message.replace(':foo', parameters[0]))"""
        cls._replacers[_snake(rule)] = callback

    @classmethod
    def messagesFrom(cls, messages: dict[str, Any]) -> None:
        """Override the default English messages, for translation or house style."""
        cls._messageOverrides.update(messages)

    @classmethod
    def usePresenceVerifier(cls, verifier: Any) -> None:
        cls.presenceVerifier = verifier

    @classmethod
    def useConnection(cls, connectionResolver: Callable[[str | None], Any]) -> None:
        """Give exists/unique a database: a callable that returns a connection with `.table(name)`."""
        from piravel_validation.database import DatabasePresenceVerifier

        cls.presenceVerifier = DatabasePresenceVerifier(connectionResolver)

    def getPresenceVerifier(this) -> Any:
        if Validator.presenceVerifier is None:
            raise RuntimeError("The exists and unique rules need a database. Call Validator.useConnection(DB.connection) "
                               "or Validator.usePresenceVerifier(...) first; Piravel does this at boot.")
        return Validator.presenceVerifier

    # Values ------------------------------------------------------------------------------------------

    def getValue(this, attribute: str) -> Any:
        return dataGet(this.data, attribute, MISSING)

    def hasAttribute(this, attribute: str) -> bool:
        return this.getValue(attribute) is not MISSING

    def hasRule(this, attribute: str, names: str | Iterable[str]) -> bool:
        wanted = {names} if isinstance(names, str) else set(names)
        return any(rule.name in wanted for rule in this.rules.get(attribute, []))

    def getRule(this, attribute: str, names: str | Iterable[str]) -> ParsedRule | None:
        wanted = {names} if isinstance(names, str) else set(names)
        for rule in this.rules.get(attribute, []):
            if rule.name in wanted:
                return rule
        return None

    def dateFormatFor(this, attribute: str) -> str | None:
        rule = this.getRule(attribute, "date_format")
        return _phpToPython(str(rule.parameters[0])) if rule and rule.parameters else None

    def valuesMatching(this, pattern: str) -> list[Any]:
        values = [dataGet(this.data, key, MISSING) for key in matchingKeys(this.data, pattern)]
        return [value for value in values if value is not MISSING]

    def siblingValues(this, attribute: str) -> list[Any]:
        for pattern, concrete in this.implicitAttributes.items():
            if attribute in concrete:
                return [this.getValue(key) for key in concrete]
        return [this.getValue(attribute)]

    def attributesThatMatch(this, pattern: str) -> list[str]:
        return matchingKeys(this.data, pattern)

    # Parsing -----------------------------------------------------------------------------------------

    def _explodeRules(this, rules: dict[str, Any]) -> dict[str, list[ParsedRule]]:
        exploded: dict[str, list[ParsedRule]] = {}
        for attribute, raw in rules.items():
            parsed = this._parseRules(raw)
            if "*" in attribute:
                concrete = matchingKeys(this.data, attribute)
                this.implicitAttributes.setdefault(attribute, [])
                for key in concrete:
                    if key not in this.implicitAttributes[attribute]:
                        this.implicitAttributes[attribute].append(key)
                    exploded.setdefault(key, []).extend(parsed)
            else:
                exploded.setdefault(attribute, []).extend(parsed)
        return exploded

    def _parseRules(this, raw: Any) -> list[ParsedRule]:
        parsed: list[ParsedRule] = []
        for rule in _asList(raw):
            parsed.extend(this._parseRule(rule))
        return parsed

    def _parseRule(this, rule: Any) -> list[ParsedRule]:
        if isinstance(rule, str):
            return [this._parseStringRule(piece) for piece in _splitRules(rule) if piece.strip()]
        if isinstance(rule, When):
            return this._parseRules(rule.resolve(this.data))
        if isinstance(rule, CompiledRule) and not isinstance(rule, ValidationRule):
            name, parameters = rule.toRule()
            return [ParsedRule(_snake(name), parameters, None, rule)] if name else []
        if isinstance(rule, ValidationRule) or callable(rule) or hasattr(rule, "validate"):
            return [ParsedRule(_objectRuleName(rule), [], rule, rule)]
        if isinstance(rule, (list, tuple)):
            return this._parseRules(list(rule))
        if rule is None:
            return []
        raise TypeError(f"Unknown validation rule: {rule!r}")

    def _parseStringRule(this, rule: str) -> ParsedRule:
        name, _, rest = rule.partition(":")
        name = _snake(name.strip())
        if not rest:
            return ParsedRule(name, [], None, rule)
        if name in ("regex", "not_regex"):
            return ParsedRule(name, [rest], None, rule)
        return ParsedRule(name, [piece.strip() for piece in rest.split(",")], None, rule)

    def _applyConditionalRules(this) -> None:
        for attribute, rules, callback in this.conditionalRules:
            targets = matchingKeys(this.data, attribute) if "*" in attribute else [attribute]
            for target in targets:
                item = this._wildcardItem(attribute, target) if "*" in attribute else None
                arguments = [Fluent(this.data)] + ([Fluent(item) if isinstance(item, dict) else item] if "*" in attribute else [])
                try:
                    wanted = callback(*arguments[: _arity(callback)])
                except TypeError:
                    wanted = callback(arguments[0])
                if wanted:
                    this.rules.setdefault(target, []).extend(this._parseRules(rules))
                    if "*" in attribute:
                        this.implicitAttributes.setdefault(attribute, [])
                        if target not in this.implicitAttributes[attribute]:
                            this.implicitAttributes[attribute].append(target)

    def _wildcardItem(this, pattern: str, concrete: str) -> Any:
        """For sometimes('items.*.price', ..., lambda input, item: ...): the item that `*` matched."""
        patternParts = pattern.split(".")
        concreteParts = concrete.split(".")
        lastStar = max(index for index, part in enumerate(patternParts) if part == "*")
        return dataGet(this.data, ".".join(concreteParts[: lastStar + 1]))

    # Validating one attribute ------------------------------------------------------------------------

    def _validateAttribute(this, attribute: str, rule: ParsedRule) -> None:
        this.currentRule = rule
        value = this.getValue(attribute)

        if rule.object is not None:
            this._validateUsingCustomRule(attribute, value, rule)
            return

        name, parameters = rule.name, rule.parameters
        if name in EXCLUDING:
            if shouldExclude(this, name, attribute, value, parameters):
                this.excludeAttributes.add(attribute)
            return
        if name in ("nullable", "sometimes", "bail"):
            return
        if not this._isValidatable(name, attribute, value):
            return

        if name in Validator._extensions:
            callback, _implicit = Validator._extensions[name]
            passed = _callExtension(callback, attribute, value, parameters, this)
        elif name in RULES:
            passed = RULES[name](this, attribute, value, parameters)
        else:
            raise ValueError(f"Validation rule {name} does not exist.")
        if not passed:
            this.addFailure(attribute, name, parameters)

    def _validateUsingCustomRule(this, attribute: str, value: Any, rule: ParsedRule) -> None:
        obj = rule.object
        implicit = bool(getattr(obj, "implicit", False))
        if not implicit and (isEmptyValue(value) or (value is None and this.hasRule(attribute, "nullable"))):
            return
        if this.hasRule(attribute, "sometimes") and value is MISSING:
            return
        if hasattr(obj, "setData"):
            obj.setData(this.data)
        if hasattr(obj, "setValidator"):
            obj.setValidator(this)
        failures: list[str] = []

        def fail(message: str) -> None:
            failures.append(message)

        if hasattr(obj, "validate"):
            obj.validate(attribute, value if value is not MISSING else None, fail)
        else:
            obj(attribute, value if value is not MISSING else None, fail)
        for message in failures:
            this.messages.add(attribute, this._makeReplacements(message, attribute, rule.name, []))
        if failures:
            this.failedRules.setdefault(attribute, {})[rule.name] = []

    def _isValidatable(this, name: str, attribute: str, value: Any) -> bool:
        implicit = name in IMPLICIT or (name in Validator._extensions and Validator._extensions[name][1])
        if isinstance(value, str) and value.strip() == "":
            presentOrImplicit = implicit
        else:
            presentOrImplicit = value is not MISSING or implicit
        if not presentOrImplicit:
            return False
        if this.hasRule(attribute, "sometimes") and value is MISSING:
            return False
        if not implicit and this.hasRule(attribute, "nullable") and value is None:
            return False
        if name in ("unique", "exists") and this.messages.has(attribute):
            return False
        return True

    def _shouldStopValidating(this, attribute: str) -> bool:
        if this.hasRule(attribute, "bail") or this.stopOnFirstFailureFlag:
            return this.messages.has(attribute)
        failed = this.failedRules.get(attribute)
        if not failed:
            return False
        return any(name in IMPLICIT for name in failed)

    def _isExcluded(this, attribute: str) -> bool:
        return attribute in this.excludeAttributes or any(
            attribute.startswith(excluded + ".") for excluded in this.excludeAttributes)

    # Messages ----------------------------------------------------------------------------------------

    def _getMessage(this, attribute: str, rule: str) -> str:
        custom = this._customMessageFor(attribute, rule)
        if custom is not None:
            return custom
        if rule in Validator._extensionMessages:
            return Validator._extensionMessages[rule]
        source = Validator._messageOverrides.get(rule, MESSAGES.get(rule))
        if source is None:
            return FALLBACK
        if isinstance(source, dict):
            if rule in SIZE_RULES:
                return source.get(sizeKind(this, attribute, this.getValue(attribute)), FALLBACK)
            return source.get("string", FALLBACK)
        return source

    def _customMessageFor(this, attribute: str, rule: str) -> str | None:
        candidates = [f"{attribute}.{rule}"]
        for pattern, concrete in this.implicitAttributes.items():
            if attribute in concrete:
                candidates.append(f"{pattern}.{rule}")
        candidates.append(rule)
        for candidate in candidates:
            if candidate in this.customMessages:
                return this.customMessages[candidate]
        for key, message in this.customMessages.items():
            if "*" in key and (fnmatch.fnmatchcase(f"{attribute}.{rule}", key) or fnmatch.fnmatchcase(attribute, key)):
                return message
        return None

    def getDisplayableAttribute(this, attribute: str) -> str:
        if attribute in this.customAttributes:
            return this.customAttributes[attribute]
        for pattern, concrete in this.implicitAttributes.items():
            if attribute in concrete and pattern in this.customAttributes:
                return this.customAttributes[pattern]
        for key, name in this.customAttributes.items():
            if "*" in key and fnmatch.fnmatchcase(attribute, key):
                return name
        last = attribute
        return _snake(last).replace("_", " ").replace("-", " ")

    def getDisplayableValue(this, attribute: str, value: Any) -> str:
        if attribute in this.customValues and str(value) in this.customValues[attribute]:
            return this.customValues[attribute][str(value)]
        if value is None or value is MISSING:
            return "empty"
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def _makeReplacements(this, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
        message = message.replace(":attribute", this.getDisplayableAttribute(attribute))
        message = message.replace(":ATTRIBUTE", this.getDisplayableAttribute(attribute).upper())
        message = message.replace(":Attribute", this.getDisplayableAttribute(attribute).capitalize())
        if rule in Validator._replacers:
            return Validator._replacers[rule](message, attribute, rule, parameters)
        replacer = REPLACERS.get(rule)
        if replacer is not None:
            message = replacer(this, message, attribute, rule, parameters)
        if ":input" in message:
            value = this.getValue(attribute)
            message = message.replace(":input", "" if value is MISSING else str(value))
        return message


# Replacers ------------------------------------------------------------------------------------------

def _replaceSize(v: Validator, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
    names = {"size": [":size"], "min": [":min"], "max": [":max"], "between": [":min", ":max"],
             "digits": [":digits"], "digits_between": [":min", ":max"], "min_digits": [":min"], "max_digits": [":max"],
             "decimal": [":decimal"], "multiple_of": [":value"]}
    for placeholder, parameter in zip(names.get(rule, []), parameters):
        message = message.replace(placeholder, str(parameter))
    if rule == "decimal" and len(parameters) > 1:
        message = message.replace(":decimal", f"{parameters[0]} to {parameters[1]}")
    return message


def _replaceOther(v: Validator, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
    if not parameters:
        return message
    other = str(parameters[0])
    message = message.replace(":other", v.getDisplayableAttribute(other))
    if len(parameters) > 1:
        message = message.replace(":values", ", ".join(v.getDisplayableValue(other, value) for value in parameters[1:]))
        message = message.replace(":value", v.getDisplayableValue(other, parameters[1]))
    return message


def _replaceValues(v: Validator, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
    if rule in ("required_with", "required_with_all", "required_without", "required_without_all", "present_with",
                "present_with_all", "missing_with", "missing_with_all", "prohibits"):
        shown = ", ".join(v.getDisplayableAttribute(str(field)) for field in parameters)
        return message.replace(":values", shown).replace(":other", shown)
    return message.replace(":values", ", ".join(str(value) for value in parameters))


def _replaceComparison(v: Validator, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
    if not parameters:
        return message
    other = v.getValue(str(parameters[0]))
    if other is MISSING:
        return message.replace(":value", str(parameters[0]))
    return message.replace(":value", str(getSize(v, str(parameters[0]), other)))


def _replaceDate(v: Validator, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
    if not parameters:
        return message
    other = str(parameters[0])
    shown = v.getDisplayableAttribute(other) if v.hasAttribute(other) else other
    return message.replace(":date", shown).replace(":other", shown)


def _replaceFormat(v: Validator, message: str, attribute: str, rule: str, parameters: list[Any]) -> str:
    return message.replace(":format", ", ".join(str(parameter) for parameter in parameters))


REPLACERS: dict[str, Callable] = {
    **{rule: _replaceSize for rule in ("size", "min", "max", "between", "digits", "digits_between", "min_digits",
                                       "max_digits", "decimal", "multiple_of")},
    **{rule: _replaceOther for rule in ("required_if", "required_unless", "required_if_accepted",
                                        "required_if_declined", "prohibited_if", "prohibited_unless",
                                        "prohibited_if_accepted", "prohibited_if_declined", "missing_if",
                                        "missing_unless", "present_if", "present_unless", "accepted_if", "declined_if",
                                        "same", "different", "in_array", "exclude_if", "exclude_unless")},
    **{rule: _replaceValues for rule in ("in", "not_in", "required_with", "required_with_all", "required_without",
                                         "required_without_all", "present_with", "present_with_all", "missing_with",
                                         "missing_with_all", "prohibits", "starts_with", "ends_with",
                                         "doesnt_start_with", "doesnt_end_with", "mimes", "mimetypes", "extensions",
                                         "required_array_keys", "contains")},
    **{rule: _replaceComparison for rule in ("gt", "gte", "lt", "lte")},
    **{rule: _replaceDate for rule in ("after", "after_or_equal", "before", "before_or_equal", "date_equals")},
    "date_format": _replaceFormat,
}


# Validated input ------------------------------------------------------------------------------------

class ValidatedInput:
    """What safe() returns: the validated data with only(), exclude(), merge() and dict access."""

    def __init__(this, data: dict[str, Any]) -> None:
        this._data = dict(data)

    def only(this, *keys: str | Iterable[str]) -> dict[str, Any]:
        wanted = _flatKeys(keys)
        result: dict[str, Any] = {}
        for key in wanted:
            value = dataGet(this._data, key, MISSING)
            if value is not MISSING:
                dataSet(result, key, value)
        return result

    def exclude(this, *keys: str | Iterable[str]) -> dict[str, Any]:
        result = copy.deepcopy(this._data)
        for key in _flatKeys(keys):
            dataForget(result, key)
        return result

    def except_(this, *keys: str | Iterable[str]) -> dict[str, Any]:
        return this.exclude(*keys)

    def merge(this, items: dict[str, Any]) -> "ValidatedInput":
        return ValidatedInput({**this._data, **items})

    def all(this) -> dict[str, Any]:
        return dict(this._data)

    def toDict(this) -> dict[str, Any]:
        return this.all()

    def toArray(this) -> dict[str, Any]:
        return this.all()

    def has(this, key: str) -> bool:
        return dataGet(this._data, key, MISSING) is not MISSING

    def missing(this, key: str) -> bool:
        return not this.has(key)

    def get(this, key: str, default: Any = None) -> Any:
        return dataGet(this._data, key, default)

    def input(this, key: str | None = None, default: Any = None) -> Any:
        return this.all() if key is None else this.get(key, default)

    def keys(this):
        return this._data.keys()

    def items(this):
        return this._data.items()

    def values(this):
        return this._data.values()

    def __getitem__(this, key: str) -> Any:
        return this._data[key]

    def __getattr__(this, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        return this._data.get(key)

    def __contains__(this, key: str) -> bool:
        return this.has(key)

    def __iter__(this):
        return iter(this._data)

    def __len__(this) -> int:
        return len(this._data)

    def __eq__(this, other: Any) -> bool:
        return this._data == (other._data if isinstance(other, ValidatedInput) else other)

    def __repr__(this) -> str:
        return f"ValidatedInput({this._data!r})"


class Fluent:
    """The `input` passed to a sometimes() callback: input.game or input['game']."""

    def __init__(this, data: dict[str, Any]) -> None:
        this._data = data if isinstance(data, dict) else {}

    def __getattr__(this, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        return this._data.get(key)

    def __getitem__(this, key: str) -> Any:
        return dataGet(this._data, key)

    def get(this, key: str, default: Any = None) -> Any:
        return dataGet(this._data, key, default)

    def all(this) -> dict[str, Any]:
        return this._data

    def toDict(this) -> dict[str, Any]:
        return this._data


# Nested data ----------------------------------------------------------------------------------------

def dataGet(data: Any, key: str | None, default: Any = None) -> Any:
    if key is None or key == "":
        return data
    current = data
    for segment in str(key).split("."):
        if isinstance(current, dict):
            if segment in current:
                current = current[segment]
            elif segment.lstrip("-").isdigit() and int(segment) in current:
                current = current[int(segment)]
            else:
                return default
        elif isinstance(current, (list, tuple)):
            if segment.lstrip("-").isdigit() and -len(current) <= int(segment) < len(current):
                current = current[int(segment)]
            else:
                return default
        elif hasattr(current, segment) and not segment.startswith("_"):
            current = getattr(current, segment)
        else:
            return default
    return current


def dataSet(data: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    segments = str(key).split(".")
    current: Any = data
    for index, segment in enumerate(segments[:-1]):
        nextSegment = segments[index + 1]
        if isinstance(current, list):
            position = int(segment)
            while len(current) <= position:
                current.append(None)
            if current[position] is None:
                current[position] = [] if nextSegment.isdigit() else {}
            current = current[position]
        else:
            if segment not in current or current[segment] is None:
                current[segment] = [] if nextSegment.isdigit() else {}
            current = current[segment]
    last = segments[-1]
    if isinstance(current, list):
        position = int(last)
        while len(current) <= position:
            current.append(None)
        current[position] = value
    else:
        current[last] = value
    return data


def dataForget(data: Any, key: str) -> None:
    segments = str(key).split(".")
    parent = dataGet(data, ".".join(segments[:-1])) if len(segments) > 1 else data
    last = segments[-1]
    if isinstance(parent, dict):
        parent.pop(last, None)
    elif isinstance(parent, list) and last.isdigit() and int(last) < len(parent):
        parent.pop(int(last))


def matchingKeys(data: Any, pattern: str) -> list[str]:
    """Concrete dotted keys that `items.*.name` stands for. Every `*` expands over what the data
    holds; a literal segment after it is kept even when that item lacks it, so `items.*.price`
    still says the second item has no price (Laravel initialises those keys the same way)."""
    results: list[str] = []

    def walk(current: Any, segments: list[str], path: list[str]) -> None:
        if not segments:
            results.append(".".join(path))
            return
        segment, rest = segments[0], segments[1:]
        if segment == "*":
            if isinstance(current, dict):
                for key, child in current.items():
                    walk(child, rest, path + [str(key)])
            elif isinstance(current, (list, tuple)):
                for index, child in enumerate(current):
                    walk(child, rest, path + [str(index)])
            return
        if isinstance(current, dict):
            walk(current.get(segment, MISSING), rest, path + [segment])
        elif isinstance(current, (list, tuple)) and segment.isdigit() and int(segment) < len(current):
            walk(current[int(segment)], rest, path + [segment])
        elif "*" in path or current is MISSING:
            walk(MISSING, rest, path + [segment])

    walk(data, pattern.split("."), [])
    return results


# Small helpers ----------------------------------------------------------------------------------------

def _asList(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (list, tuple)):
        return list(raw)
    return [raw]


def _splitRules(rule: str) -> list[str]:
    """`required|regex:/^a|b$/` keeps the regex whole: anything after regex: is one rule."""
    pieces: list[str] = []
    for piece in rule.split("|"):
        if pieces and re.match(r"^(not_)?regex:", pieces[-1]) and not re.match(r"^[a-z_]+(:|$)", piece):
            pieces[-1] += "|" + piece
        else:
            pieces.append(piece)
    return pieces


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def _objectRuleName(rule: Any) -> str:
    if hasattr(rule, "__name__"):
        return _snake(rule.__name__)
    return _snake(type(rule).__name__)


def _arity(function: Callable) -> int:
    try:
        return len(inspect.signature(function).parameters)
    except (TypeError, ValueError):
        return 1


def _callExtension(callback: Callable, attribute: str, value: Any, parameters: list[Any], validator: Validator) -> bool:
    arity = _arity(callback)
    arguments = [attribute, value, parameters, validator][:arity]
    return bool(callback(*arguments))


def _flatKeys(keys: tuple) -> list[str]:
    flat: list[str] = []
    for key in keys:
        if isinstance(key, str):
            flat.append(key)
        else:
            flat.extend(key)
    return flat


def validate(data: dict[str, Any], rules: dict[str, Any], messages: dict[str, str] | None = None,
             attributes: dict[str, str] | None = None) -> dict[str, Any]:
    """The one-liner: validated data back, or ValidationException."""
    return Validator(data, rules, messages, attributes).validate()
