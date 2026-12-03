# Source and dependency provenance

Counterfoil's Python code, SQL, shell scripts, declarations, documentation,
and recorded experiment fixtures are first-party project material. This
distribution contains the Counterfoil implementation and no dependency binaries.
The historic experimental data describes synthetic workloads. Original
Counterfoil material is available under [Apache License 2.0](../LICENSE).

Optional worker dependencies are separately obtained from their upstream
distributions. [Psycopg 3.2.13](https://pypi.org/project/psycopg/3.2.13/) is
LGPL-3.0-only and its binary extra installs a separately distributed wheel with
its own notices. [redis-py 5.2.1](https://pypi.org/project/redis/5.2.1/) uses the
MIT license. Both remain under their own terms. The core package
has no third-party runtime requirements.

Lab recipes obtain distro packages and require a separately acquired Vault
executable. Counterfoil's source archives and wheels do not redistribute those
artifacts. Use each project's own license and distribution terms when creating
a combined lab image or redistributing dependencies.
