"""Report commands: the offline HTML dashboards."""

import json


def dashboard(arguments):
    """run.py dashboard (same as --dashboard)"""
    from sampaguita.reports.builders.dashboardBuilder import build_all

    print(json.dumps(build_all(), indent=2))
