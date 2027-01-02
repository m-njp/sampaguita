from sampaguita.model.trainingLabels import label_book, usable


def rows_of(workbook, blocks, year):
    labels = label_book(blocks, (year, year - 1))
    out = []
    for block in usable(blocks):
        for row in block["rows"]:
            if any(amount["cells"] for amount in row["amounts"].values()):
                label = labels.get(row["id"]) or {}
                out.append(
                    dict(
                        id=row["id"],
                        book=workbook["book_sha"],
                        sheet=block["sheet"],
                        row=row["row"],
                        role=block["role"],
                        caption=row["caption"],
                        label=label.get("label"),
                        votes=label.get("votes"),
                    )
                )
    return out
