# Changelog

Every release of venom-validator is listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/). Releases live on the branch of their line
(`0.x` now, `1.x` after 1.0) and each one is tagged, so any version can be installed,
read and patched:

    pip install "venom-validator==0.0.2"
    git checkout v0.0.1

## [Unreleased]

## [0.0.3] - 2026-12-11

### Added

- The `doesnt_contain` rule, as in Laravel 12: an array passes when it holds none of the given values, as `'tags': 'doesnt_contain:spam,ads'`.

## [0.0.2] - 2026-12-09

### Changed

- Piravel is now Venom. This package was published as `piravel-validation` 0.0.1 and is now `venom-validator` (`pip install venom-validator`). Nothing else changed.

## [0.0.1] - 2026-12-09

The first release. Validation.

[Unreleased]: https://github.com/Laozofficial/venom-validator/compare/v0.0.3...0.x
[0.0.3]: https://github.com/Laozofficial/venom-validator/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/Laozofficial/venom-validator/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/Laozofficial/venom-validator/releases/tag/v0.0.1
