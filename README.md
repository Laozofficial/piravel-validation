# piravel-validation

Laravel's validator, with Laravel's names, in Python. The validation layer of
[Piravel](https://github.com/Laozofficial/piravel), usable on its own: it has no dependencies.

```python
from piravel_validation import Validator, Rule, Password

validator = Validator(request.all(), {
    'title': 'required|string|max:255',
    'email': 'required|email|unique:users,email',
    'status': ['required', Rule.in_(['draft', 'published'])],
    'tags': 'array|max:5',
    'tags.*': 'string|distinct',
    'password': ['required', 'confirmed', Password.min(8).mixedCase().numbers()],
    'published_at': 'nullable|date|after:today',
})

if validator.fails():
    errors = validator.errors()          # a MessageBag
    errors.first('email')                # "The email has already been taken."

post = Post.create(validator.validated())   # only the fields that had rules
```

One line, raising `ValidationException` when anything fails (Piravel turns that into
422 JSON or a redirect back with the errors and the old input):

```python
data = Validator(request.all(), rules).validate()
```

## What is here

| You want | Use | Laravel name |
| --- | --- | --- |
| Rules as strings | `'required\|email\|max:255'` | the same |
| Rules as a list | `['required', Rule.in_([...]), myRule]` | the same |
| Nested and wildcard fields | `'items.*.qty': 'required\|integer'` | the same |
| Conditional rules | `validator.sometimes('reason', 'required', lambda input: input.games >= 100)` | `sometimes` |
| Rule builders | `Rule.in_`, `Rule.notIn`, `Rule.exists`, `Rule.unique`, `Rule.requiredIf`, `Rule.excludeIf`, `Rule.prohibitedIf`, `Rule.enum`, `Rule.dimensions`, `Rule.file`, `Rule.imageFile`, `Rule.when`, `Rule.unless` | `Rule` |
| Passwords | `Password.min(8).letters().mixedCase().numbers().symbols().uncompromised()`, `Password.defaults(...)` | `Password` |
| Custom rules | a class with `validate(attribute, value, fail)`, a closure, or `Validator.extend('name', callback, message)` | the same |
| Messages | `messages={'email.required': '...'}`, `attributes={'email': 'email address'}`, `Validator.messagesFrom({...})` for a whole language | the same |
| Errors | `MessageBag`: `has`, `first`, `get`, `all`, `any`, `count`, `toDict`, wildcards like `get('items.*.qty')` | `MessageBag` |
| Database rules | `exists:users,email`, `unique:users,email,{id}`, `Rule.unique('users').ignore(user).where(...)` | the same |
| File rules | `file`, `image`, `mimes`, `mimetypes`, `extensions`, `dimensions`, `max` in kilobytes | the same |
| Validated data | `validated()`, `safe().only(...)`, `safe().exclude(...)`, `safe().merge({...})` | the same |

Every rule in Laravel's list is here with the same name and parameters: the presence
family (`required_if`, `required_unless`, `required_with`, `required_without_all`,
`present_*`, `missing_*`, `prohibited_*`, `prohibits`, `filled`, `exclude_*`), types
(`string`, `numeric`, `integer`, `decimal`, `boolean`, `array`, `list`, `json`, `enum`,
`file`, `image`), strings (`alpha`, `alpha_dash`, `alpha_num`, `ascii`, `email`, `url`,
`active_url`, `uuid`, `ulid`, `ip`, `ipv4`, `ipv6`, `mac_address`, `hex_color`, `timezone`,
`regex`, `not_regex`, `starts_with`, `ends_with`, `doesnt_start_with`, `doesnt_end_with`,
`lowercase`, `uppercase`), sizes (`size`, `min`, `max`, `between`, `gt`, `gte`, `lt`, `lte`,
`digits`, `digits_between`, `min_digits`, `max_digits`, `multiple_of`), sets (`in`,
`not_in`, `in_array`, `contains`, `distinct`, `same`, `different`, `confirmed`,
`required_array_keys`), dates (`date`, `date_format`, `date_equals`, `after`,
`after_or_equal`, `before`, `before_or_equal`), the database pair, and the flow words
(`bail`, `nullable`, `sometimes`).

## Rules that need a database

`exists` and `unique` ask a presence verifier. Piravel wires SnakeORM in at boot; on its
own, give it any connection with Laravel's `table()` builder, or an in-memory one for tests:

```python
Validator.useConnection(DB.connection)
Validator.usePresenceVerifier(MemoryPresenceVerifier({'users': [{'id': 1, 'email': 'ada@example.com'}]}))
```

## Custom rules

```python
from piravel_validation import ValidationRule, ImplicitRule

class Uppercase(ValidationRule):
    def validate(this, attribute, value, fail):
        if value != value.upper():
            fail('The :attribute must be uppercase.')

Validator(data, {'code': ['required', Uppercase()]})
Validator(data, {'code': [lambda attribute, value, fail: fail('No.') if value == 'no' else None]})

Validator.extend('even', lambda attribute, value, parameters: int(value) % 2 == 0, 'The :attribute must be even.')
Validator(data, {'count': 'even'})
```

A rule that should run even when the field is missing or empty extends `ImplicitRule`
(or is registered with `Validator.extendImplicit`).

## Files

Rules see uploads as `UploadedFile(filename, content, contentType)`: `getSize()`,
`getMimeType()` (sniffed from the bytes), `extension()`, `dimensions()`, `store(folder)`.
Image dimensions are read from PNG, GIF, JPEG, BMP, WebP and SVG headers without Pillow.

## Install

```
pip install piravel-validation
```

Until the first PyPI release: `pip install "git+https://github.com/Laozofficial/piravel-validation"`.

## License

MIT.
