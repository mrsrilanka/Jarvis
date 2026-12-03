# Changelog

All notable changes to Jarvis are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

While the version is 0.x, Jarvis is still being tested at home:

- **Minor** (0.2 → 0.3): new features, or a `config.yaml` change that existing setups must act on.
- **Patch** (0.2.0 → 0.2.1): bug fixes and documentation only.
- **1.0.0**: after a couple of weeks on the wall with every [success criterion](README.md#success-criteria) passing.

Each pull request adds a line under **Unreleased**. A release renames that section to the
new version and date, updates `VERSION`, and tags the merge commit (see
[Versioning](README.md#versioning)).

## [Unreleased]

### Added

- `deploy/setup-mint.sh`: prepares a Linux Mint 22.x laptop (README Step 1.2 to 1.8) in one
  command, with `--battery-limit` to stop charging at 80% and `--undo` to remove its changes.

## [0.2.0] - Not yet released

### Added

- Household recognition by voice: enrol each person, then Jarvis greets them by name,
  answers "my commute" for that person, and keeps separate follow-up memory per person.
- Optional face recognition (`face` Compose profile, off by default) that greets people on
  sight with a cooldown and stays quiet at night.
- `people` section in `config.yaml`, and enrolment commands for voices and faces.
- Version number in the dashboard footer, the `/healthz` response and container image labels.
- `scripts/build.sh` to build, tag images with the version, and start Jarvis.
- This changelog and the `VERSION` file.

### Changed

- The voice container image is larger, because it now includes CPU-only PyTorch.
- README: cameras are out of scope except the optional face recognition add-on.

### Action needed when upgrading from 0.1.0

- Copy the new `people` section from `config.example.yaml` into your `config.yaml` and
  replace the example members with your household.
- Create the data folder: `mkdir -p household && chmod 700 household`.

## [0.1.0] - 2026-11-23

### Added

- Wall dashboard: clock, weather, live commute and news cards, animated Jarvis orb, night mode.
- FastAPI server with Gemini or Claude as the brain, and weather, commute and news tools.
- Voice loop: "Hey Jarvis" wake word, Whisper speech-to-text, spoken replies.
- Podman Compose packaging, mini PC kiosk setup script and README.

[Unreleased]: https://github.com/mrsrilanka/Jarvis/compare/v0.1.0...HEAD
[0.2.0]: https://github.com/mrsrilanka/Jarvis/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mrsrilanka/Jarvis/releases/tag/v0.1.0
