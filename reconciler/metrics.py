"""Read-only Prometheus projection for textfile collectors."""

from .core import KEY_FIELDS


def escape(value):
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def render(assessments, generated_at):
    lines = [
        "# HELP authority_reconciler_assessment_generated_timestamp_seconds Time of assessment projection.",
        "# TYPE authority_reconciler_assessment_generated_timestamp_seconds gauge",
        f"authority_reconciler_assessment_generated_timestamp_seconds {generated_at}",
    ]
    families = (
        ("effective", "One for the operation's assessed effective state.",
         ("closed", "exercisable", "unresolved")),
        ("legitimacy", "One for the scoped current authority assessment.",
         ("current", "invalid", "unresolved")),
        ("attention", "One for the operator attention state.",
         ("none", "review", "divergence", "unresolved")),
    )
    for field, help_text, states in families:
        name = f"authority_reconciler_{field}_state"
        lines.extend([f"# HELP {name} {help_text}", f"# TYPE {name} gauge"])
        for assessment in assessments:
            labels = ",".join(f'{key}="{escape(assessment[key])}"' for key in KEY_FIELDS)
            for state in states:
                lines.append(f'{name}{{{labels},state="{state}"}} {int(assessment[field] == state)}')
    return "\n".join(lines) + "\n"
