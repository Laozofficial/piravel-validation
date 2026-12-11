"""Each built-in rule against the values Laravel's own tests use."""

from datetime import date, datetime, timedelta
from enum import Enum

import pytest

from venom_validator import Rule, UploadedFile, Validator

PNG_1x1 = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
           b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x01\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82")


def passes(data, rules, **options):
    return Validator(data, rules, **options).passes()


def fails(data, rules, **options):
    return Validator(data, rules, **options).fails()


class Status(Enum):
    DRAFT = "draft"
    PUBLISHED = "published"


# Presence -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, ok", [("hello", True), ("", False), ("   ", False), (None, False), ([], False),
                                       ({}, False), (0, True), (False, True), ([1], True)])
def test_required(value, ok):
    assert passes({"name": value}, {"name": "required"}) is ok


def test_required_when_the_key_is_missing():
    assert fails({}, {"name": "required"})
    assert Validator({}, {"name": "required"}).errors().first("name") == "The name field is required."


def test_required_if_unless_with_without():
    assert fails({"type": "company", "vat": ""}, {"vat": "required_if:type,company,ngo"})
    assert passes({"type": "person", "vat": ""}, {"vat": "required_if:type,company"})
    assert fails({"type": "person"}, {"vat": "required_unless:type,company"})
    assert passes({"type": "company"}, {"vat": "required_unless:type,company"})
    assert fails({"a": "x"}, {"b": "required_with:a"})
    assert passes({}, {"b": "required_with:a"})
    assert fails({"a": "x", "c": "y"}, {"b": "required_with_all:a,c"})
    assert passes({"a": "x"}, {"b": "required_with_all:a,c"})
    assert fails({}, {"b": "required_without:a"})
    assert passes({"a": "x"}, {"b": "required_without:a"})
    assert fails({}, {"b": "required_without_all:a,c"})
    assert passes({"c": "z"}, {"b": "required_without_all:a,c"})
    assert fails({"terms": "yes"}, {"name": "required_if_accepted:terms"})
    assert fails({"terms": "no"}, {"name": "required_if_declined:terms"})
    message = Validator({"type": "company"}, {"vat": "required_if:type,company"}).errors().first("vat")
    assert message == "The vat field is required when type is company."


def test_required_array_keys_present_filled_missing_prohibited():
    assert passes({"opts": {"a": 1, "b": 2}}, {"opts": "required_array_keys:a,b"})
    assert fails({"opts": {"a": 1}}, {"opts": "required_array_keys:a,b"})
    assert passes({"name": ""}, {"name": "present"})
    assert fails({}, {"name": "present"})
    assert passes({}, {"name": "filled"})
    assert fails({"name": ""}, {"name": "filled"})
    assert passes({}, {"name": "missing"})
    assert fails({"name": "x"}, {"name": "missing"})
    assert fails({"name": "x"}, {"name": "prohibited"})
    assert passes({"name": ""}, {"name": "prohibited"})
    assert fails({"role": "admin", "promo": "x"}, {"promo": "prohibited_if:role,admin"})
    assert fails({"role": "guest", "promo": "x"}, {"promo": "prohibited_unless:role,admin"})
    assert fails({"a": "1", "b": "2"}, {"a": "prohibits:b"})
    assert passes({"a": "1"}, {"a": "prohibits:b"})


def test_accepted_and_declined():
    for value in ("yes", "on", "1", 1, True, "true"):
        assert passes({"terms": value}, {"terms": "accepted"}), value
    for value in ("no", "off", "0", 0, False, "false"):
        assert passes({"terms": value}, {"terms": "declined"}), value
    assert fails({}, {"terms": "accepted"})
    assert fails({"plan": "pro", "terms": "no"}, {"terms": "accepted_if:plan,pro"})
    assert passes({"plan": "free", "terms": "no"}, {"terms": "accepted_if:plan,pro"})


# Types ----------------------------------------------------------------------------------------------

def test_scalar_types():
    assert passes({"a": "x"}, {"a": "string"}) and fails({"a": 1}, {"a": "string"})
    assert passes({"a": "12.5"}, {"a": "numeric"}) and fails({"a": "12.5.1"}, {"a": "numeric"})
    assert passes({"a": "-12"}, {"a": "integer"}) and fails({"a": "12.0"}, {"a": "integer"})
    assert passes({"a": "12.50"}, {"a": "decimal:2"}) and fails({"a": "12.5"}, {"a": "decimal:2"})
    assert passes({"a": "12.5"}, {"a": "decimal:1,3"})
    for value in (True, False, 0, 1, "0", "1", "true", "false"):
        assert passes({"a": value}, {"a": "boolean"})
    assert fails({"a": "yes"}, {"a": "boolean"})
    assert passes({"a": [1, 2]}, {"a": "array"}) and fails({"a": "x"}, {"a": "array"})
    assert passes({"a": {"x": 1}}, {"a": "array:x,y"}) and fails({"a": {"z": 1}}, {"a": "array:x,y"})
    assert passes({"a": [1]}, {"a": "list"}) and fails({"a": {"x": 1}}, {"a": "list"})
    assert passes({"a": '{"x": 1}'}, {"a": "json"}) and fails({"a": "{x"}, {"a": "json"})
    assert passes({"a": "draft"}, {"a": [Rule.enum(Status)]})
    assert fails({"a": "archived"}, {"a": [Rule.enum(Status)]})
    assert fails({"a": "draft"}, {"a": [Rule.enum(Status).only([Status.PUBLISHED])]})


def test_null_without_nullable_fails_type_rules_and_nullable_skips_them():
    assert fails({"a": None}, {"a": "string"})
    assert passes({"a": None}, {"a": "nullable|string"})
    assert passes({"a": ""}, {"a": "string|min:3"})  # empty strings skip non-implicit rules
    assert passes({}, {"a": "sometimes|required"})
    assert fails({"a": ""}, {"a": "sometimes|required"})


# Strings --------------------------------------------------------------------------------------------

def test_string_shapes():
    assert passes({"a": "héllo"}, {"a": "alpha"}) and fails({"a": "h3llo"}, {"a": "alpha"})
    assert fails({"a": "héllo"}, {"a": "alpha:ascii"})
    assert passes({"a": "h3llo"}, {"a": "alpha_num"}) and fails({"a": "h3-llo"}, {"a": "alpha_num"})
    assert passes({"a": "h3-l_lo"}, {"a": "alpha_dash"}) and fails({"a": "h3 llo"}, {"a": "alpha_dash"})
    assert passes({"a": "abc"}, {"a": "ascii"}) and fails({"a": "ü"}, {"a": "ascii"})
    assert passes({"a": "abc"}, {"a": "lowercase"}) and fails({"a": "Abc"}, {"a": "lowercase"})
    assert passes({"a": "ABC"}, {"a": "uppercase"})
    assert passes({"a": "ada@example.com"}, {"a": "email"})
    for bad in ("ada@", "@example.com", "ada@@example.com", "ada example@example.com", "ada@example", "a..b@x.io"):
        assert fails({"a": bad}, {"a": "email"}), bad
    assert passes({"a": "https://example.com/path?q=1"}, {"a": "url"})
    assert fails({"a": "example.com"}, {"a": "url"})
    assert fails({"a": "ftp://example.com"}, {"a": "url:http,https"})
    assert passes({"a": "123e4567-e89b-12d3-a456-426614174000"}, {"a": "uuid"})
    assert fails({"a": "not-a-uuid"}, {"a": "uuid"})
    assert passes({"a": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}, {"a": "ulid"})
    assert passes({"a": "192.168.1.1"}, {"a": "ip|ipv4"}) and passes({"a": "::1"}, {"a": "ip|ipv6"})
    assert fails({"a": "::1"}, {"a": "ipv4"}) and fails({"a": "999.1.1.1"}, {"a": "ip"})
    assert passes({"a": "00:1B:44:11:3A:B7"}, {"a": "mac_address"})
    assert passes({"a": "#fff"}, {"a": "hex_color"}) and passes({"a": "#A1B2C3D4"}, {"a": "hex_color"})
    assert fails({"a": "fff"}, {"a": "hex_color"})
    assert passes({"a": "Africa/Lagos"}, {"a": "timezone"}) and fails({"a": "Mars/Olympus"}, {"a": "timezone"})
    assert passes({"a": "abc123"}, {"a": "regex:/^[a-z]+\\d+$/"}) and fails({"a": "123"}, {"a": "regex:/^[a-z]+\\d+$/"})
    assert passes({"a": "abc"}, {"a": ["regex:^a|b$"]})
    assert passes({"a": "xyz"}, {"a": "not_regex:/\\d/"}) and fails({"a": "x1"}, {"a": "not_regex:/\\d/"})
    assert passes({"a": "hello"}, {"a": "starts_with:he,x"}) and fails({"a": "hello"}, {"a": "starts_with:x"})
    assert passes({"a": "hello"}, {"a": "ends_with:lo"}) and passes({"a": "hello"}, {"a": "doesnt_start_with:x"})
    assert fails({"a": "hello"}, {"a": "doesnt_end_with:lo"})


# Sizes ----------------------------------------------------------------------------------------------

def test_sizes_know_strings_numbers_arrays_and_files():
    assert passes({"a": "abc"}, {"a": "size:3"}) and fails({"a": "ab"}, {"a": "size:3"})
    assert passes({"a": "3"}, {"a": "numeric|size:3"}) and fails({"a": "3"}, {"a": "size:3"})
    assert passes({"a": [1, 2, 3]}, {"a": "size:3"})
    assert passes({"a": "abcd"}, {"a": "min:3|max:5|between:2,6"})
    assert fails({"a": "ab"}, {"a": "min:3"}) and fails({"a": "abcdef"}, {"a": "max:5"})
    assert passes({"a": "10"}, {"a": "integer|min:3|max:50"}) and fails({"a": "100"}, {"a": "integer|max:50"})
    assert passes({"a": "2.5"}, {"a": "numeric|between:1,3"})
    big = UploadedFile("big.txt", b"x" * 2048, "text/plain")
    assert passes({"f": big}, {"f": "file|max:2"}) and fails({"f": big}, {"f": "file|max:1"})
    assert fails({"a": "ab"}, {"a": "gt:b", "b": "string"}) is True
    assert passes({"a": "abc", "b": "ab"}, {"a": "gt:b"})
    assert passes({"a": 5, "b": 3}, {"a": "numeric|gt:b|gte:b", "b": "numeric"})
    assert fails({"a": 2, "b": 3}, {"a": "numeric|gt:b"})
    assert passes({"a": 2, "b": 3}, {"a": "numeric|lt:b|lte:b"})
    assert passes({"a": "5"}, {"a": "numeric|gt:3|lt:10"}) and fails({"a": "5"}, {"a": "numeric|gte:6"})
    assert passes({"a": "12345"}, {"a": "digits:5|digits_between:3,6|min_digits:2|max_digits:8"})
    assert fails({"a": "1234"}, {"a": "digits:5"}) and fails({"a": "12a"}, {"a": "digits_between:1,5"})
    assert passes({"a": "15"}, {"a": "multiple_of:5"}) and fails({"a": "16"}, {"a": "multiple_of:5"})
    assert passes({"a": "0.3"}, {"a": "multiple_of:0.1"})


def test_size_messages_pick_the_right_wording():
    assert Validator({"a": "ab"}, {"a": "min:3"}).errors().first() == "The a field must be at least 3 characters."
    assert Validator({"a": "2"}, {"a": "integer|min:3"}).errors().first() == "The a field must be at least 3."
    assert Validator({"a": [1]}, {"a": "min:3"}).errors().first() == "The a field must have at least 3 items."
    assert Validator({"a": 1, "b": 3}, {"a": "numeric|gt:b"}).errors().first() == "The a field must be greater than 3."
    assert Validator({"a": "a"}, {"a": "between:2,4"}).errors().first() == "The a field must be between 2 and 4 characters."


# Sets and comparisons -------------------------------------------------------------------------------

def test_in_not_in_same_different_confirmed_distinct_contains():
    assert passes({"a": "x"}, {"a": "in:x,y"}) and fails({"a": "z"}, {"a": "in:x,y"})
    assert passes({"a": ["x", "y"]}, {"a": "array|in:x,y,z"}) and fails({"a": ["x", "w"]}, {"a": "array|in:x,y"})
    assert passes({"a": 1}, {"a": "in:1,2"}) and passes({"a": "z"}, {"a": "not_in:x,y"})
    assert passes({"a": "x"}, {"a": [Rule.in_(["x", "y"])]}) and passes({"a": "draft"}, {"a": [Rule.in_(Status)]})
    assert passes({"a": "x", "b": "x"}, {"a": "same:b"}) and fails({"a": "x", "b": "y"}, {"a": "same:b"})
    assert passes({"a": "x", "b": "y"}, {"a": "different:b"}) and fails({"a": "x", "b": "x"}, {"a": "different:b"})
    assert passes({"p": "s", "p_confirmation": "s"}, {"p": "confirmed"})
    assert fails({"p": "s", "p_confirmation": "t"}, {"p": "confirmed"}) and fails({"p": "s"}, {"p": "confirmed"})
    assert passes({"p": "s", "again": "s"}, {"p": "confirmed:again"})
    assert fails({"tags": ["a", "b", "a"]}, {"tags.*": "distinct"})
    assert passes({"tags": ["a", "b", "A"]}, {"tags.*": "distinct"})
    assert fails({"tags": ["a", "b", "A"]}, {"tags.*": "distinct:ignore_case"})
    assert fails({"tags": [1, "1"]}, {"tags.*": "distinct"}) and passes({"tags": [1, "1"]}, {"tags.*": "distinct:strict"})
    assert passes({"a": ["x", "y"], "b": "x"}, {"b": "in_array:a"}) and fails({"a": ["x"], "b": "z"}, {"b": "in_array:a"})
    assert passes({"a": [{"id": 1}, {"id": 2}], "b": 2}, {"b": "in_array:a.*.id"})
    assert passes({"a": ["x", "y"]}, {"a": "contains:x"}) and fails({"a": ["x"]}, {"a": "contains:x,y"})


# Dates ----------------------------------------------------------------------------------------------

def test_dates():
    assert passes({"d": "2026-12-08"}, {"d": "date"}) and passes({"d": date.today()}, {"d": "date"})
    assert fails({"d": "not a date"}, {"d": "date"}) and fails({"d": "1700000000"}, {"d": "date"})
    assert passes({"d": "08/12/2026"}, {"d": "date_format:d/m/Y"}) and fails({"d": "2026-12-08"}, {"d": "date_format:d/m/Y"})
    assert passes({"d": "2026-12-08 10:30"}, {"d": "date_format:%Y-%m-%d %H:%M"})
    assert passes({"d": "2026-12-09"}, {"d": "after:2026-12-08|after_or_equal:2026-12-09"})
    assert fails({"d": "2026-12-08"}, {"d": "after:2026-12-08"})
    assert passes({"d": "2026-12-07"}, {"d": "before:2026-12-08|before_or_equal:2026-12-07"})
    assert passes({"s": "2026-01-01", "e": "2026-01-05"}, {"e": "after:s"}) and fails({"s": "2026-01-05", "e": "2026-01-01"}, {"e": "after:s"})
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    assert passes({"d": tomorrow}, {"d": "after:today"}) and fails({"d": tomorrow}, {"d": "before:now"})
    assert passes({"d": "2026-12-08"}, {"d": "date_equals:2026-12-08"})
    assert passes({"s": "08/12/2026", "e": "09/12/2026"}, {"s": "date_format:d/m/Y", "e": "date_format:d/m/Y|after:s"})
    message = Validator({"s": "2026-01-05", "e": "2026-01-01"}, {"e": "after:s"}).errors().first("e")
    assert message == "The e field must be a date after s."


# Files ----------------------------------------------------------------------------------------------

def test_files_images_mimes_and_dimensions():
    png = UploadedFile("pixel.png", PNG_1x1, "image/png")
    text = UploadedFile("notes.txt", b"hello", "text/plain")
    assert passes({"f": png}, {"f": "required|file|image|mimes:png,jpg|mimetypes:image/*|extensions:png"})
    assert fails({"f": text}, {"f": "image"}) and fails({"f": text}, {"f": "mimes:png"})
    assert fails({"f": "a string"}, {"f": "file"})
    assert passes({"f": png}, {"f": "dimensions:width=1,height=1,max_width=2,ratio=1"})
    assert fails({"f": png}, {"f": "dimensions:min_width=2"})
    assert passes({"f": png}, {"f": [Rule.dimensions().maxWidth(1).ratio("1/1")]})
    assert passes({"f": png}, {"f": [Rule.imageFile().max(1)]})
    assert fails({"f": text}, {"f": [Rule.file().types(["png"])]})
    assert passes({"f": text}, {"f": [Rule.file().types(["text/plain"]).max("1kb")]})
    assert png.extension() == "png" and png.dimensions() == (1, 1) and text.getMimeType() == "text/plain"
    assert Validator({"f": text}, {"f": "mimes:png,jpg"}).errors().first() == "The f field must be a file of type: png, jpg."


# Database -------------------------------------------------------------------------------------------

def test_exists_and_unique_through_a_presence_verifier(memoryVerifier):
    assert passes({"email": "ada@example.com"}, {"email": "exists:users,email"})
    assert fails({"email": "nobody@example.com"}, {"email": "exists:users,email"})
    assert passes({"ids": [1, 2]}, {"ids": "array", "ids.*": "exists:users,id"}) and fails({"ids": [1, 9]}, {"ids.*": "exists:users,id"})
    assert fails({"email": "ada@example.com"}, {"email": "unique:users"})
    assert passes({"email": "ada@example.com"}, {"email": "unique:users,email,1"})
    assert passes({"email": "ada@example.com"}, {"email": [Rule.unique("users").ignore(1)]})
    assert fails({"email": "ada@example.com"}, {"email": [Rule.unique("users").ignore(2)]})
    assert fails({"email": "ada@example.com"}, {"email": [Rule.unique("users").where("role", "admin")]})
    assert passes({"email": "ada@example.com"}, {"email": [Rule.unique("users").where("role", "member")]})
    assert passes({"email": "grace@example.com"}, {"email": [Rule.exists("users", "email").whereNull("deleted_at")]})
    assert fails({"email": "linus@example.com"}, {"email": [Rule.exists("users", "email").withoutTrashed()]})
    assert Validator({"email": "ada@example.com"}, {"email": "unique:users"}).errors().first() == "The email has already been taken."


def test_database_rules_need_a_verifier(noVerifier):
    with pytest.raises(RuntimeError, match="useConnection"):
        Validator({"email": "x@y.z"}, {"email": "exists:users"}).passes()


def test_doesnt_contain():
    assert passes({"tags": ["news", "tech"]}, {"tags": "doesnt_contain:spam,ads"})
    assert fails({"tags": ["news", "ads"]}, {"tags": "doesnt_contain:spam,ads"})
    assert passes({"ids": [1, 2]}, {"ids": "doesnt_contain:3"}) and fails({"ids": [1, 3]}, {"ids": "doesnt_contain:3"})
    assert fails({"tags": "spam"}, {"tags": "doesnt_contain:ads"})
    validator = Validator({"tags": ["ads"]}, {"tags": "doesnt_contain:spam,ads"})
    assert validator.fails()
    assert validator.errors().first("tags") == "The tags field must not contain any of the following: spam, ads."
