from sampaguita.reports.builders.reportPage import asset, report_page


def render():
    return report_page("Live Work", asset("live.html"), "live.css", "live.js", connect=True)
