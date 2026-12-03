# Names and compatibility

Use `counterfoil` and `counterfoil-worker` in new operator instructions.
The distribution is named `counterfoil`. The published wheel and development
builds also install `authority` and `authority-worker` as compatibility aliases
for existing invocations. Install in a dedicated virtual environment to avoid
executable collisions with another tool.

The internal Python namespace remains `reconciler` in alpha 2. It is a generic
name and may collide if installed alongside an unrelated distribution that
owns the same top-level package. The supported interfaces are the CLI and
versioned outputs. An import or module-entry-point migration would also
affect existing replay scripts, so it should have an explicit migration
and compatibility test before changing the package layout.

The packaged systemd unit filenames, service account, state paths, metric
names, and `authority.*` JSON schema identifiers remain stable across this
alpha. Changing them in place can leave duplicate timers, orphaned state,
or broken scrape selectors and parsers. The [deployment guide](deployment.md)
uses the primary Counterfoil executable within those existing units.
