import sys
from datetime import date, time, timedelta
from pathlib import Path
from zipfile import ZipFile, is_zipfile

from sampaguita.core.shared import number

XLRD = Path("artifacts/regionOnePanel/xlrd-2.0.2.zip")


def binary(path):
    sys.path.insert(0, str(XLRD))
    import xlrd

    sys.path.pop(0)
    assert xlrd.__version__ == "2.0.2"
    return xlrd.open_workbook(str(path), formatting_info=True)


def tabs(path):
    from openpyxl.utils import get_column_letter as letter

    from sampaguita.readers.worksheetDecoder import sheets

    if is_zipfile(path):
        with ZipFile(path) as zipArchive:
            yield from sheets(zipArchive)
        return
    for sheet in binary(path).sheets():
        rows = []
        for rowPosition in range(sheet.nrows):
            cells = []
            for columnPosition, cell in enumerate(sheet.row(rowPosition)):
                if cell.ctype not in (1, 2):
                    continue
                cells.append(
                    dict(
                        address=letter(columnPosition + 1) + str(rowPosition + 1),
                        type="s" if cell.ctype == 1 else "n",
                        value=cell.value
                        if cell.ctype == 1
                        else str(cell.value)
                        if not float(cell.value).is_integer()
                        else str(int(cell.value)),
                    )
                )
            if cells:
                rows.append(
                    dict(
                        row=str(rowPosition + 1),
                        cells=cells,
                        hidden=str(int(getattr(sheet.rowinfo_map.get(rowPosition), "hidden", 0))),
                    )
                )
        yield dict(
            sheet=sheet.name,
            state="hidden" if sheet.visibility else "visible",
            rows=rows,
            merges=[f"{letter(firstColumn + 1)}{firstRow + 1}:{letter(lastColumn)}{lastRow}" for firstRow, lastRow, firstColumn, lastColumn in sheet.merged_cells],
        )


def rawbook(path):
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    if is_zipfile(path):
        book = load_workbook(path, data_only=True, read_only=True, keep_links=False)
        try:
            for worksheet in book.worksheets:
                yield worksheet.title, {cell.coordinate: cell.value for row in worksheet for cell in row if cell.value is not None}
        finally:
            book.close()
    else:
        for worksheet in binary(path).sheets():
            yield (
                worksheet.name,
                {
                    get_column_letter(columnPosition + 1) + str(rowPosition + 1): worksheet.cell_value(rowPosition, columnPosition)
                    for rowPosition in range(worksheet.nrows)
                    for columnPosition in range(worksheet.ncols)
                    if worksheet.cell_type(rowPosition, columnPosition) in (1, 2)
                },
            )


def reread(cell):
    if cell is not None and not isinstance(cell, (date, time, timedelta)):
        return number(dict(type="s" if isinstance(cell, str) else "n", value=str(cell)))


def read_book(path):
    return list(tabs(path)), dict(rawbook(path))
