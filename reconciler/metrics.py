"""Read-only Prometheus projection for textfile collectors."""

from .core import KEY_FIELDS


def escape(value):
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def render(assessments, generated_at):
    lines = [
        "# HELP authority_reconciler_assessment_generated_timestamp_seconds Time of assessment projection.",
        "# TYPE authority_reconciler_assessment_generated_timestamp_seconds gauge",
        f"authority_reconciler_assessment_generated_timestamp_seconds {generated_at}",
        "# HELP authority_reconciler_effective_state One for the operation's assessed effective state.",
        "# TYPE authority_reconciler_effective_state gauge",
    ]
    for assessment in assessments:
        labels = ",".join(f'{field}="{escape(assessment[field])}"' for field in KEY_FIELDS)
        for state in ("closed", "exercisable", "unresolved"):
            lines.append(f'authority_reconciler_effective_state{{{labels},state="{state}"}} '
                         f'{int(assessment["effective"] == state)}')
    lines.extend([
        "# HELP authority_reconciler_legitimacy_state One for the scoped current authority assessment.",
        "# TYPE authority_reconciler_legitimacy_state gauge",
    ])
    for assessment in assessments:
        labels = ",".join(f'{field}="{escape(assessment[field])}"' for field in KEY_FIELDS)
        for state in ("current", "invalid", "unresolved"):
            lines.append(f'authority_reconciler_legitimacy_state{{{labels},state="{state}"}} '
                         f'{int(assessment["legitimacy"] == state)}')
    return "\n".join(lines) + "\n"
