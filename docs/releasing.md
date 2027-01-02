# Releasing filter2c

A release puts one version on PyPI (`pip install filter2c`), on GitHub (a release with the changelog text) and on the Arduino Library Manager. This page is the checklist. Do the one-time setup first, then follow the steps for every release.

## One-time setup (the repository owner)

1. **PyPI and TestPyPI accounts** with two-factor authentication.
2. **Trusted publishing**, so that no password or token is stored anywhere. On each site, add a *pending publisher* for the project name `filter2c`:

   | Field | PyPI | TestPyPI |
   |---|---|---|
   | Owner | `Madmaxcoder2612` | `Madmaxcoder2612` |
   | Repository | `filter2c` | `filter2c` |
   | Workflow file | `release.yml` | `release.yml` |
   | Environment | `pypi` | `testpypi` |

3. **GitHub environments** (repository Settings > Environments): create `pypi` and `testpypi`. On `pypi`, add the owner as a *required reviewer*. Then every real release waits for one explicit approval, even after the tag is pushed.

## Version numbers

The project uses [semantic versioning](https://semver.org/): `0.x.y` while the API may still change, `MAJOR.MINOR.PATCH` after that. The number lives in four places, and a test (`test_release.py`) fails if they disagree. It also appears in every generated example. Do not edit them by hand:

```bash
python tools/bump_version.py X.Y.Z
```

This changes the four files, copies the runtime header to the Python package and regenerates the examples. Afterwards add a `## X.Y.Z (YYYY-MM-DD)` section to `CHANGELOG.md`, with the release date.

## Steps for every release

1. **Main is green.** The latest CI run on `main` passed.
2. **Bump and write the changelog** as above, update the version line in `FUNCTIONALITY.md` by hand (the bump script does not, and its test fails until you do), and run `python -m pytest`.
3. **Check both READMEs before anything is tagged**, then commit "Release X.Y.Z". Read `README.md` and `python/README.md` and look for: notes that still call something unreleased, the version a feature needs, counts (examples, portable examples, tests), and links to headings that were renamed. `python/README.md` is the PyPI page, and the page of a published version cannot be changed.

   Then review `FUNCTIONALITY.md` statement by statement against the code and the logs in `results/`, not from memory or from the README. Check that its version line, updated by hand, names this release, and that its test (`python/tests/test_functionality_doc.py`) passes. The test covers only part of the document, so it does not replace the review. The release does not go ahead while anything in the document is wrong or out of date.
4. **Dry run on TestPyPI.** In GitHub: Actions > Release > Run workflow > target `testpypi`. Then, in a clean environment:

   ```bash
   pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple filter2c==X.Y.Z
   filter2c --version
   filter2c butter-lowpass --order 4 --cutoff 40 --fs 1000 --name lp40 -o lp40.h --write-runtime --verify
   ```

5. **Tag.** The workflow refuses a tag that does not match the version in `pyproject.toml` or has no changelog section:

   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

   The workflow builds the package, installs the built wheel in a clean environment and runs it, then waits for approval of the `pypi` environment. After approval it publishes to PyPI and creates the GitHub release with the changelog text.
6. **Check the result:** the project page on pypi.org, and `pip install filter2c` in a clean environment.
7. **Arduino Library Manager.** The first time, the library is added by a pull request to Arduino's `library-registry` repository (add the repository URL to its list; follow the instructions in that repository, which may change). Its checks run `arduino-lint` and verify that the name is free. After that, new versions are picked up from the git tags of the repository, with the version taken from `library.properties`. The CI already runs the same `arduino-lint` check on every push.
8. **After the release:** if the installation was tried with the new version, say so in the install section of `README.md`, and update badges if needed.

## Rules

- **Never reuse a version number.** PyPI refuses a second upload of the same version, even after a delete. If something is wrong, release the next patch version. A bad release can be *yanked* on PyPI, which hides it from new installs.
- **A release contains only checked work.** Every claim in the README is backed by a test or a saved log in `results/`. Anything that has not been run on hardware is listed under Limitations.
- **Everything is original work.** See [CONTRIBUTING.md](../CONTRIBUTING.md) and [NOTICE.md](../NOTICE.md).
