"""Laravel's MessageBag: the errors a validator collected, by field."""

from __future__ import annotations

import fnmatch
from typing import Any, Iterator


class MessageBag:
    def __init__(this, messages: dict[str, list[str] | str] | None = None) -> None:
        this._messages: dict[str, list[str]] = {}
        this.format = ":message"
        for key, value in (messages or {}).items():
            for message in (value if isinstance(value, list) else [value]):
                this.add(key, message)

    def add(this, key: str, message: str) -> "MessageBag":
        this._messages.setdefault(key, [])
        if message not in this._messages[key]:
            this._messages[key].append(message)
        return this

    def addIf(this, condition: Any, key: str, message: str) -> "MessageBag":
        return this.add(key, message) if condition else this

    def merge(this, other: "MessageBag | dict") -> "MessageBag":
        items = other.messages() if isinstance(other, MessageBag) else other
        for key, value in items.items():
            for message in (value if isinstance(value, list) else [value]):
                this.add(key, message)
        return this

    def keys(this) -> list[str]:
        return list(this._messages)

    def has(this, key: str | list[str] | None = None) -> bool:
        if key is None:
            return this.any()
        keys = key if isinstance(key, list) else [key]
        return all(this._matching(single) for single in keys)

    def hasAny(this, *keys: str) -> bool:
        return any(this._matching(key) for key in keys)

    def missing(this, key: str) -> bool:
        return not this.has(key)

    def first(this, key: str | None = None, format: str | None = None) -> str:
        messages = this.all(format) if key is None else this.get(key, format)
        if isinstance(messages, dict):
            messages = [message for group in messages.values() for message in group]
        return messages[0] if messages else ""

    def get(this, key: str, format: str | None = None) -> list[str] | dict[str, list[str]]:
        if key in this._messages:
            return [this._format(message, format) for message in this._messages[key]]
        if "*" in key:
            return {name: [this._format(message, format) for message in messages]
                    for name, messages in this._messages.items() if fnmatch.fnmatchcase(name, key)}
        return []

    def all(this, format: str | None = None) -> list[str]:
        return [this._format(message, format) for messages in this._messages.values() for message in messages]

    def unique(this, format: str | None = None) -> list[str]:
        seen: list[str] = []
        for message in this.all(format):
            if message not in seen:
                seen.append(message)
        return seen

    def forget(this, key: str) -> "MessageBag":
        this._messages.pop(key, None)
        return this

    def messages(this) -> dict[str, list[str]]:
        return {key: list(value) for key, value in this._messages.items()}

    def getMessages(this) -> dict[str, list[str]]:
        return this.messages()

    def toDict(this) -> dict[str, list[str]]:
        return this.messages()

    def toArray(this) -> dict[str, list[str]]:
        return this.messages()

    def toJson(this) -> str:
        import json

        return json.dumps(this.messages())

    def isEmpty(this) -> bool:
        return not this.any()

    def isNotEmpty(this) -> bool:
        return this.any()

    def any(this) -> bool:
        return this.count() > 0

    def count(this) -> int:
        return sum(len(messages) for messages in this._messages.values())

    def setFormat(this, format: str = ":message") -> "MessageBag":
        this.format = format
        return this

    def getFormat(this) -> str:
        return this.format

    def _matching(this, key: str) -> bool:
        if key in this._messages:
            return True
        return "*" in key and any(fnmatch.fnmatchcase(name, key) for name in this._messages)

    def _format(this, message: str, format: str | None) -> str:
        chosen = format or this.format
        return chosen.replace(":message", message) if chosen != ":message" else message

    def __len__(this) -> int:
        return this.count()

    def __bool__(this) -> bool:
        return this.any()

    def __iter__(this) -> Iterator[str]:
        return iter(this._messages)

    def __contains__(this, key: str) -> bool:
        return this.has(key)

    def __getitem__(this, key: str) -> list[str]:
        value = this.get(key)
        return value if isinstance(value, list) else [message for group in value.values() for message in group]

    def __repr__(this) -> str:
        return f"MessageBag({this._messages!r})"
