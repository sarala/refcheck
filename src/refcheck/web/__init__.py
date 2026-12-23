"""Look shared by the demo pages and the HTML report: theme, page header and fonts."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

STATIC_DIR = Path(__file__).parent / "static"


def make_environment(templates: Path) -> Environment:
    """Autoescaped Jinja2 environment for `templates` plus the shared theme."""
    return Environment(
        loader=FileSystemLoader([templates, Path(__file__).parent / "templates"]),
        autoescape=select_autoescape(default=True, default_for_string=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )
