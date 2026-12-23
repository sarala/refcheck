"""Render a Report as a standalone HTML page (autoescaped Jinja2 template)."""

from functools import lru_cache
from pathlib import Path

from jinja2 import Environment

from refcheck.report.build import Report
from refcheck.web import make_environment


@lru_cache
def _env() -> Environment:
    return make_environment(Path(__file__).parent / "templates")


def render_html(report: Report, home_url: str | None = None) -> str:
    """`home_url` adds the demo site's navigation."""
    return _env().get_template("report.html.j2").render(report=report, home_url=home_url)
