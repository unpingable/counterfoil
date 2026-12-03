# Release preparation

The [published 0.1.0a1 prerelease](https://github.com/unpingable/counterfoil/releases/tag/v0.1.0a1)
remains the installation target for that version. The current development
tree declares 0.1.0a2 and is the candidate for the next alpha. See the
[changelog](../CHANGELOG.md) for the difference in supported behavior.

Build the distribution from a clean checkout of the intended revision:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install 'build==1.2.2.post1' 'setuptools==77.0.3' 'wheel==0.45.1'
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
.venv/bin/python -m build --no-isolation
(cd dist && sha256sum *.whl *.tar.gz > SHA256SUMS)
```

Use the same Python minor version and build tool pins for a repeat build.
The build produces the wheel from the source distribution. Inspect both
archives. The wheel contains the Counterfoil runtime and license metadata.
The source distribution includes documentation, deployment examples,
first-run input, tests, and reproducibility fixtures. Check archive members
for unintended generated or private material before publishing.

Install the wheel in a fresh environment, run the documented first command
outside the checkout, and repeat using a wheel built from the source
distribution. Review the release notes against the actual executed evidence.
Record the revision and checksums alongside the proposed prerelease.

Publication is a separate decision. Use a new prerelease tag for the approved
revision and preserve existing tags and assets.
