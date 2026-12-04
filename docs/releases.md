# Release preparation

The [release history](https://github.com/unpingable/counterfoil/releases)
contains the published prereleases. See the [changelog](../CHANGELOG.md)
for the differences between versions. Routine reviewed alpha increments can
be published using this procedure. Live deployment has its own approval and
verification.

Build the distribution from a clean checkout of the intended revision:

```sh
umask 022
python3 -m venv .venv
.venv/bin/python -m pip install 'build==1.2.2.post1' 'setuptools==77.0.3' 'wheel==0.45.1'
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
.venv/bin/python -m build --no-isolation
```

The wheel uses the source commit time. Setuptools can put build timestamps
and local ownership into the sdist tar headers. For byte comparison or
publication, normalize that metadata with GNU tar and gzip from the repository
root, after the build above:

```bash
(
    set -euo pipefail
    export LC_ALL=C
    archive=$(printf '%s\n' dist/counterfoil-*.tar.gz)
    staging=$(mktemp -d)
    trap 'find "$staging" -depth -delete' EXIT
    tar -xzf "$archive" -C "$staging"
    tar --sort=name --format=ustar --mtime="@$SOURCE_DATE_EPOCH" \
        --owner=0 --group=0 --numeric-owner -C "$staging" -cf - "$(basename "$archive" .tar.gz)" | gzip -n > "$archive.tmp"
    mv "$archive.tmp" "$archive"
)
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

Publish the reviewed revision under a new prerelease tag. Preserve the
existing tags and assets. A release does not upgrade a live installation.
