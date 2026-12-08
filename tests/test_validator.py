"""The validator itself: nested data, wildcards, messages, custom rules, exclusions, validated()."""

import pytest

from piravel_validation import (
    ImplicitRule, MessageBag, Password, Rule, ValidatedInput, ValidationException, ValidationRule, Validator, validate,
)


def test_validate_returns_only_validated_data_and_raises_on_failure():
    data = validate({"title": "Hi", "body": "text", "extra": "dropped"}, {"title": "required", "body": "string"})
    assert data == {"title": "Hi", "body": "text"}
    with pytest.raises(ValidationException) as caught:
        validate({"title": ""}, {"title": "required|min:3"})
    assert caught.value.errors() == {"title": ["The title field is required."]}
    assert caught.value.status == 422
    assert str(caught.value) == "The title field is required."


def test_message_bag():
    validator = Validator({"name": "", "email": "nope"}, {"name": "required", "email": "required|email"})
    assert validator.fails()
    errors = validator.errors()
    assert isinstance(errors, MessageBag)
    assert errors.has("name") and errors.has(["name", "email"]) and not errors.has("other")
    assert errors.first("email") == "The email field must be a valid email address."
    assert errors.get("name") == ["The name field is required."]
    assert errors.count() == 2 and errors.any() and bool(errors)
    assert errors.toDict() == {"name": ["The name field is required."], "email": ["The email field must be a valid email address."]}
    assert errors.all(":message!")[0].endswith("!")
    assert "name" in errors and list(errors) == ["name", "email"]


def test_nested_and_wildcard_rules():
    data = {"user": {"name": "Ada", "emails": ["ada@example.com", "bad"]}, "items": [{"qty": 2}, {"qty": 0}]}
    validator = Validator(data, {
        "user.name": "required|string",
        "user.emails.*": "email",
        "items": "required|array|min:1",
        "items.*.qty": "required|integer|min:1",
        "items.*.price": "required",
    })
    assert validator.fails()
    assert validator.errors().keys() == ["user.emails.1", "items.1.qty", "items.0.price", "items.1.price"]
    assert validator.errors().first("items.1.qty") == "The items.1.qty field must be at least 1."
    assert validator.errors().has("items.*.price")
    assert validator.errors().get("items.*.qty") == {"items.1.qty": ["The items.1.qty field must be at least 1."]}


def test_wildcards_with_no_matching_data_pass():
    assert Validator({"items": []}, {"items.*.name": "required"}).passes()
    assert Validator({}, {"items.*.name": "required"}).passes()
    assert Validator({}, {"items": "required", "items.*.name": "required"}).fails()


def test_validated_builds_nested_data_and_drops_the_rest():
    data = {"title": "Hi", "tags": ["a", "b"], "meta": {"k": 1, "secret": 2}, "items": [{"n": 1, "x": 9}, {"n": 2}]}
    validator = Validator(data, {"title": "required", "tags.*": "string", "meta.k": "integer", "items.*.n": "integer"})
    assert validator.validated() == {"title": "Hi", "tags": ["a", "b"], "meta": {"k": 1}, "items": [{"n": 1}, {"n": 2}]}
    assert validator.safe().only("title") == {"title": "Hi"}
    assert validator.safe().exclude("title", "tags") == {"meta": {"k": 1}, "items": [{"n": 1}, {"n": 2}]}
    assert validator.safe().merge({"slug": "hi"}).all()["slug"] == "hi"
    assert validator.safe()["title"] == "Hi" and validator.safe().title == "Hi"
    assert isinstance(validator.safe(), ValidatedInput)
    assert validator.safe(["title"]) == {"title": "Hi"}


def test_validated_keeps_null_and_false_and_omits_missing():
    validator = Validator({"a": None, "b": False, "c": 0}, {"a": "nullable|string", "b": "boolean", "c": "integer", "d": "nullable"})
    assert validator.validated() == {"a": None, "b": False, "c": 0}


def test_exclude_rules_drop_fields_from_validated_data():
    data = {"kind": "person", "company": "Acme", "vat": "", "name": "Ada"}
    rules = {"kind": "required", "company": "exclude_if:kind,person|required", "vat": "exclude_unless:kind,company", "name": "required"}
    assert Validator(data, rules).validate() == {"kind": "person", "name": "Ada"}
    assert Validator({"a": 1, "b": 2}, {"a": "exclude_with:b", "b": "integer"}).validate() == {"b": 2}
    assert Validator({"a": 1}, {"a": "exclude_without:b"}).validate() == {}
    assert Validator({"a": 1}, {"a": "exclude"}).validate() == {}
    assert Validator({"a": 1}, {"a": [Rule.excludeIf(lambda: True)]}).validate() == {}
    assert Validator({"a": 1}, {"a": [Rule.excludeIf(False), "integer"]}).validate() == {"a": 1}


def test_bail_and_stop_on_first_failure():
    validator = Validator({"a": "x"}, {"a": "integer|min:3|alpha_num|max:0"})
    assert validator.fails() and len(validator.errors().get("a")) == 3
    validator = Validator({"a": "x"}, {"a": "bail|integer|min:3"})
    assert validator.fails() and len(validator.errors().get("a")) == 1
    validator = Validator({"a": "", "b": ""}, {"a": "required", "b": "required"}).stopOnFirstFailure()
    assert validator.fails() and validator.errors().keys() == ["a"]


def test_required_failure_stops_the_rest_of_the_rules():
    validator = Validator({}, {"a": "required|string|min:3"})
    assert validator.errors().get("a") == ["The a field is required."]


def test_custom_messages_and_attribute_names():
    validator = Validator({"email": "", "items": [{"n": ""}]}, {"email": "required", "items.*.n": "required|integer"},
                          messages={"email.required": "We need your email.", "items.*.n.required": "Item :attribute is needed.",
                                    "integer": ":attribute must be whole."},
                          attributes={"email": "email address", "items.*.n": "number"})
    assert validator.fails()
    assert validator.errors().first("email") == "We need your email."
    assert validator.errors().first("items.0.n") == "Item number is needed."
    validator = Validator({"n": "x"}, {"n": "integer"}, messages={"integer": ":attribute must be whole."})
    assert validator.errors().first("n") == "n must be whole."
    validator = Validator({"first_name": ""}, {"first_name": "required"})
    assert validator.errors().first() == "The first name field is required."


def test_messages_can_be_overridden_globally():
    Validator.messagesFrom({"required": "Le champ :attribute est obligatoire."})
    try:
        assert Validator({}, {"nom": "required"}).errors().first() == "Le champ nom est obligatoire."
    finally:
        Validator._messageOverrides.clear()


def test_closure_rules_custom_rule_objects_and_extensions():
    def uppercase(attribute, value, fail):
        if value != value.upper():
            fail("The :attribute must be uppercase.")

    class Even(ValidationRule):
        def validate(this, attribute, value, fail):
            if int(value) % 2:
                fail(f"The {attribute} must be even.")

    class AlwaysThere(ImplicitRule):
        def validate(this, attribute, value, fail):
            if value is None:
                fail("The :attribute is needed even when missing.")

    validator = Validator({"name": "ada", "n": 3}, {"name": [uppercase], "n": [Even()], "ghost": [AlwaysThere()]})
    assert validator.fails()
    assert validator.errors().first("name") == "The name must be uppercase."
    assert validator.errors().first("n") == "The n must be even."
    assert validator.errors().first("ghost") == "The ghost is needed even when missing."
    assert Validator({"name": "", "n": None}, {"name": [uppercase], "n": ["nullable", Even()]}).passes()

    Validator.extend("foo", lambda attribute, value, parameters: value == "foo", "The :attribute must be foo.")
    Validator.extend("startsWithParam", lambda attribute, value, parameters, validator: value.startswith(parameters[0]))
    Validator.replacer("foo", lambda message, attribute, rule, parameters: message.replace("foo", "FOO"))
    try:
        assert Validator({"a": "foo"}, {"a": "foo"}).passes()
        assert Validator({"a": "bar"}, {"a": "foo"}).errors().first() == "The a must be FOO."
        assert Validator({"a": "xy"}, {"a": "starts_with_param:x"}).passes()
        assert Validator({"a": "xy"}, {"a": "startsWithParam:y"}).fails()
    finally:
        Validator._extensions.clear()
        Validator._extensionMessages.clear()
        Validator._replacers.clear()


def test_unknown_rule_is_an_error():
    with pytest.raises(ValueError, match="does not exist"):
        Validator({"a": 1}, {"a": "no_such_rule"}).passes()


def test_sometimes_adds_rules_conditionally():
    validator = Validator({"games": 100, "reason": ""}, {"games": "required|integer"})
    validator.sometimes("reason", "required|max:500", lambda input: input.games >= 100)
    assert validator.fails() and validator.errors().has("reason")
    validator = Validator({"games": 5, "reason": ""}, {"games": "required|integer"})
    validator.sometimes("reason", "required", lambda input: input.games >= 100)
    assert validator.passes()
    validator = Validator({"channels": [{"type": "email", "address": ""}, {"type": "sms", "address": ""}]},
                          {"channels.*.type": "required"})
    validator.sometimes("channels.*.address", "required|email", lambda input, item: item.type == "email")
    assert validator.fails() and validator.errors().keys() == ["channels.0.address"]


def test_after_hooks_and_manual_failures():
    validator = Validator({"a": 1}, {"a": "integer"})
    validator.after(lambda v: v.errors().add("a", "Added afterwards."))
    assert validator.fails() and validator.errors().first("a") == "Added afterwards."
    validator = Validator({"a": "x"}, {"a": "string"})
    validator.after(lambda v: v.addFailure("a", "min", [3]))
    assert validator.errors().first("a") == "The a field must be at least 3 characters."


def test_rule_when_and_required_if_builders():
    assert Validator({"a": ""}, {"a": [Rule.requiredIf(lambda: True)]}).fails()
    assert Validator({"a": ""}, {"a": [Rule.requiredIf(False)]}).passes()
    assert Validator({"a": "ab"}, {"a": [Rule.when(True, "min:3", "nullable")]}).fails()
    assert Validator({"a": "ab"}, {"a": [Rule.when(False, "min:3", "max:5")]}).passes()
    assert Validator({"a": "ab"}, {"a": [Rule.unless(True, "min:3")]}).passes()
    assert Validator({"a": "abc"}, {"a": [Rule.when(lambda data: data["a"].startswith("a"), ["min:3"])]}).passes()
    assert Validator({"a": "x"}, {"a": [Rule.prohibitedIf(True)]}).fails()
    assert Validator({"a": {"x": 1}}, {"a": Rule.array(["x"])}).passes()


def test_password_rule():
    rule = Password.min(8).letters().mixedCase().numbers().symbols()
    validator = Validator({"p": "short"}, {"p": ["required", rule]})
    assert validator.fails()
    messages = validator.errors().get("p")
    assert "The p field must be at least 8 characters." in messages
    assert "The p field must contain at least one uppercase and one lowercase letter." in messages
    assert "The p field must contain at least one number." in messages
    assert "The p field must contain at least one symbol." in messages
    assert Validator({"p": "Str0ng!Pass"}, {"p": [rule]}).passes()
    Password.compromisedChecker = lambda value, threshold: value == "password123"
    try:
        assert Validator({"p": "password123"}, {"p": [Password.min(6).uncompromised()]}).fails()
        assert Validator({"p": "another-one"}, {"p": [Password.min(6).uncompromised()]}).passes()
    finally:
        Password.compromisedChecker = None
    Password.defaults(lambda: Password.min(12))
    try:
        assert Validator({"p": "elevenchars"}, {"p": Password.required()}).fails()
        assert Validator({"p": "twelve chars!"}, {"p": Password.required()}).passes()
    finally:
        Password._defaults = None


def test_validation_exception_with_messages_and_bags():
    error = ValidationException.withMessages({"field": "Something is off.", "other": ["One", "Two"]})
    assert error.errors() == {"field": ["Something is off."], "other": ["One", "Two"]}
    assert str(error) == "Something is off. (and 2 more errors)"
    validator = Validator({}, {"a": "required"})
    with pytest.raises(ValidationException) as caught:
        validator.validateWithBag("login")
    assert caught.value.errorBag == "login"


def test_valid_invalid_and_failed():
    validator = Validator({"a": "ok", "b": ""}, {"a": "required", "b": "required|min:2"})
    assert validator.fails()
    assert validator.valid() == {"a": "ok"}
    assert validator.invalid() == {"b": ""}
    assert validator.failed() == {"b": {"required": []}}


def test_rules_can_be_added_and_data_replaced():
    validator = Validator({"a": "x"}, {"a": "required"})
    validator.addRules({"a": "min:3", "b": "required"})
    assert validator.fails() and validator.errors().keys() == ["a", "b"]
    validator.setData({"a": "xyz", "b": 1})
    assert validator.passes()
