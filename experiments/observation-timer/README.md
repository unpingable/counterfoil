# Transient observation timer drill

On a disposable test host or under an approved test login with a running
systemd user manager, run `bash experiments/observation-timer/drill.sh` from
the staged repository. Python 3.12 and systemd must be available. The drill
creates a temporary ledger and collector directory, starts a transient user
timer, and waits for two successive projections. It always stops its timer and
removes its fixture files.

The test uses the shipped projection command and a short timer interval. It
checks scheduling and publication under systemd. It does not install the
system-level unit, test its service-account sandbox or test reboot persistence.
