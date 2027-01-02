import abulug2022 from "../data/cases/abulug2022.json";
import ballesteros2019 from "../data/cases/ballesteros2019.json";
import santaTeresita2014 from "../data/cases/santaTeresita2014.json";
import santoNino2018 from "../data/cases/santoNino2018.json";
import tuao2022 from "../data/cases/tuao2022.json";
import { type Case, readCase } from "./statementCase";
import { OTHER_LINES } from "./steps";

export const cases = Object.entries({ tuao2022, santaTeresita2014, santoNino2018, ballesteros2019, abulug2022 }).map(([name, record]) =>
  readCase(name, record),
);

function provenLine({ name, record: { rows, equations } }: Case) {
  const lineAt = (cell: string) => rows.find((line) => line.cell === cell)!;
  const proofOf = (cell: string | null) => equations.findLast(({ holds, parts }) => holds && parts.length > 1 && parts.includes(cell ?? ""));
  const line = rows.findLast(
    ({ caption, cell, model }) => model && model.account !== caption && model.account !== OTHER_LINES && proofOf(cell),
  );
  if (!line) throw new Error(`${name}: no line shows the model and the arithmetic together`);
  const proof = proofOf(line.cell)!;
  return { line, parts: proof.parts.map(lineAt), total: lineAt(proof.total) };
}

export const proven = provenLine(cases[0]);
