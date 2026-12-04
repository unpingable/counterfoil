# Names and compatibility

Starting with 0.1.0a3, Counterfoil installs two commands, `counterfoil` and
`counterfoil-worker`, under the `counterfoil` Python namespace. The older
`authority` and `authority-worker` console aliases and the generic `reconciler`
module paths were available in alpha 1 and alpha 2.

When preparing a separate installation of alpha 3, replace old command
names in scripts and worker `argv` arrays. A script using
`python -m reconciler.worker` can invoke `counterfoil-worker` or
`python -m counterfoil.worker` in the new environment. The same applies
to `reconciler.cli` and `counterfoil.cli`. The CLI and versioned outputs
are the supported interfaces.

The deployed systemd unit filenames, service account, state paths, metric
names, and `authority.*` JSON schema identifiers retain their established
names. The packaged unit invokes `counterfoil`. When preparing an upgrade,
inspect any locally maintained wrapper or forced command for old module
paths, and verify it before restarting the service. The old releases
remain available for existing installations.
