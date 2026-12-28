# Dependency audit and update policy

## Automated checks

The GitHub Actions test workflow runs daily and on every push and pull request.
It runs `pip-audit` against both dependency groups:

- `requirements-dev.txt`: application and build dependencies (including the
  base `requirements.txt` file).
- `requirements-voice.txt`: the optional voice runtime libraries, bundled into the Windows EXE by the release build.

The release workflow repeats the audit before creating release artifacts. The voice runtime ZIP is an intermediate build input embedded inside the EXE, not a separate release download. A known vulnerability or a dependency-resolution failure stops the workflow.
Dependabot checks Python dependencies and GitHub Actions weekly.

## Current direct dependency floors

- `requests>=2.33.0`: includes the fix for CVE-2024-47081 (2.32.4) and for
  CVE-2026-25645 / GHSA-gc5v-m9x4-r6x2, which is fixed in 2.33.0.
- `pillow>=13.0.0`: includes the 12.3.0 fixes and the additional Pillow 13.0.0
  security fixes, including CVE-2026-96639 and related image-decoder issues.
- `comtypes>=1.4.8`: avoids the documented Python 3.13 incompatibility in
  versions through 1.4.7.

Reference advisories/release notes: [Requests 2.32.4](https://github.com/psf/requests/releases/tag/v2.32.4), [GHSA-gc5v-m9x4-r6x2](https://github.com/advisories/GHSA-gc5v-m9x4-r6x2),
[Pillow 13.0.0](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html),
and [comtypes on PyPI](https://pypi.org/project/comtypes/).

- `fasttext-predict>=0.9.2.4` (MIT) and `cld3-py>=3.1.0` (Apache-2.0): offline language detectors; `pystray>=0.19.5` (LGPL-3.0): tray icon. The fastText model `assets/lid.176.ftz` is CC BY-SA 3.0 and is hash-checked at load (see `THIRD_PARTY_NOTICES.md`).

- `pywebview==6.2.1` (BSD-3-Clause, Windows only): draws the app's window with the system's WebView2. Pinned exactly: the app relies on how it picks its engine and opens a local file.
- `pythonnet>=3.0.5` (MIT, Windows only): pywebview's bridge to .NET; brings `clr_loader`, `cffi`, `pycparser`.
- The **WebView2 Runtime** is not shipped: it is Microsoft's component on the user's PC, updated by Windows/Microsoft.
- `customtkinter` was removed in 2.0.0.

Other direct dependencies retain their existing compatibility constraints
until Windows application and optional voice-engine tests validate a change.

The translation scheduler reads documented request-count/reset response
headers only for the first-party Anthropic and OpenAI APIs. It does not infer
quota rules for Gemini or third-party OpenAI-compatible services. Token quota
headers are intentionally not treated as request counts.

## Limitations

The repository does not yet contain a fully pinned, hash-locked dependency
set. Ranges such as `>=` select a compatible package version at install time;
therefore the precise resolved dependency graph can change. `pip-audit` checks
the graph resolved by each CI run, but this is not a reproducible build lock
and it cannot detect malicious packages or vulnerabilities in arbitrary
native/shared libraries. Dependency updates still require source review and
Windows build/runtime testing.

A live `pip-audit` scan could not be completed in the current development
container because package-index DNS/network access was unavailable. The CI
steps are configured to run the audit in GitHub Actions, where package-index
access is available. No claim is made here that the full dependency tree has
already passed a vulnerability scan.

## Dependabot review policy

The repository configuration in `.github/dependabot.yml` groups minor and
patch updates, while leaving major upgrades in separate pull requests. Major
updates to UI frameworks, Windows integration packages, and build tooling must
be reviewed and tested on Windows before merging. The Dependabot configuration
intentionally does not assign custom PR labels; this avoids failures in a new
repository where those labels have not yet been created. GitHub's Dependabot
alerts/security updates should be enabled separately in repository settings.
