"""Render the published changes and financial position checks."""

from collections import Counter
from decimal import Decimal
from html import escape

from sampaguita.reports.builders.branding import report_page


def render(output, ledger, positions, leads):
    def table(headers, body):
        return (
            "<div><table><thead><tr>"
            + "".join(f"<th>{header}</th>" for header in headers)
            + "</tr></thead><tbody>"
            + "".join(
                "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>" for row in body
            )
            + "</tbody></table></div>"
        )

    def format_amount(value):
        return f"{Decimal(value):,.2f}" if value != "" else "N/A"

    def source(entry):
        return f"{entry['town']} {entry['year']} p. {entry['page']}"

    parts = [
        """<p>Amounts come from the Executive Summaries and are shown in pesos. Years follow the printed headings even when the data appear reversed. An unavailable reading is marked N/A. Check the original layout, units and rounding before attributing an error. A discrepancy alone cannot establish a loss.</p>"""
    ]

    def status_counts(rows):
        counts = Counter(row["status"] for row in rows)
        return [(label.title(), f"{count:,}") for label, count in counts.items()]

    parts.append(table(["Printed Change Check", "Lines"], status_counts(ledger)))
    parts.append(
        "<h2>Repeated Changes</h2><p>The printed change differs from the calculated amount. It matches the previous report’s verified nonzero change. The pattern alone cannot identify the author or the cause.</p>"
    )
    for entry in ledger:
        if str(entry["repeat"]) == "True":
            parts.append(
                f"<h3>{escape(source(entry))} / {escape(entry['line']).title()}</h3><p>{format_amount(entry['current'])} − {format_amount(entry['prior'])} = <b>{format_amount(entry['computed'])}</b>. Both reports printed a change of {format_amount(entry['change'])}. The calculated amount differs by {format_amount(entry['residual'])}.</p><small>{escape(entry['previous_file'])} p. {entry['previous_page']}<br>{escape(entry['file'])} p. {entry['page']}</small>"
            )
    parts.append(
        "<h2>Printed Changes to Check</h2><p>Both readers means PDF text and page coordinates give the same figures. A reverse sign can reflect column order or the definition of change. The <a href='summary_lines.csv'>source ledger</a> preserves the original readings.</p>"
    )
    parts.append(
        table(
            [
                "Source",
                "Line",
                "Status",
                "Current",
                "Prior",
                "Printed",
                "Computed",
                "Difference",
                "Both Readers",
            ],
            (
                [
                    source(entry),
                    entry["line"].title(),
                    entry["status"].title(),
                    *[format_amount(entry[field]) for field in ("current", "prior", "change", "computed", "residual")],
                    entry["dual_reader"],
                ]
                for entry in ledger
                if entry["residual"]
            ),
        )
    )
    parts.append(
        "<h2>Revisions to the Same Fiscal Year</h2><p>These are differences under the printed year headings. Disputed columns are included here. Revised Figures excludes comparisons that depend on those columns. A difference alone cannot establish a restatement.</p>"
    )
    parts.append(
        table(
            ["Later Source", "Original Page", "Line", "Original", "Reprinted", "Difference"],
            (
                [
                    source(entry),
                    entry["previous_page"],
                    entry["line"].title(),
                    format_amount(entry["previous_current"]),
                    format_amount(entry["prior"]),
                    format_amount(entry["revision"]),
                ]
                for entry in ledger
                if entry["revision"]
            ),
        )
    )
    parts.append(
        "<h2>Assets Less Liabilities and Equity</h2><p>Each report supplies two columns. The page references follow the order of the three accounts.</p>"
    )
    parts.append(table(["Position Test", "Columns"], status_counts(positions)))
    parts.append(
        table(
            ["Report", "Pages", "Column", "Assets", "Liabilities", "Equity", "Difference"],
            (
                [
                    position["town"] + " " + str(position["year"]),
                    position["pages"],
                    position["side"].title(),
                    *[format_amount(position[field]) for field in ("assets", "liabilities", "equity", "residual")],
                ]
                for position in positions
                if position["residual"]
            ),
        )
    )
    parts.append(
        "<h2>References to Separate Funds</h2><p>Separate text search for an explicit contrast between funds. Repeated passages may describe the same event. These leads are outside the scored page test.</p>"
    )
    for entry in leads:
        parts.append(
            f"<p><b>{escape(source(entry))}</b> {escape(entry['excerpt'])}</p><small>{escape(entry['file'])}</small>"
        )
    (output / "Summary.html").write_text(
        report_page("Financial Statements", "D", "".join(parts)), encoding="utf8"
    )
    print((output / "Summary.html").resolve())
