// Tables read from the filing's own text, verbatim: at most three tables of
// fourteen rows, cells as the filer printed them, a dash where a cell is empty.
import type { ExtractedTable } from "../../api/answers";
import { MAX_TABLES, MAX_TABLE_ROWS, MISSING_VALUE, TABLE_ROW_COLUMN, tableKeys, tableTitle } from "../../lib/report";

export function ExtractedTables({ tables, titles }: { tables: ExtractedTable[]; titles: string[] }) {
  const shown = tables.slice(0, MAX_TABLES);
  const keys = tableKeys(shown);
  return (
    <>
      {shown.map((table, index) => (
        <div key={keys[index]} className="extracted">
          <div className="rt">{titles[index] ?? tableTitle(table)}</div>
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>{TABLE_ROW_COLUMN}</th>
                  {table.columns.map((column, columnIndex) => <th key={columnIndex} className="num">{column}</th>)}
                </tr>
              </thead>
              <tbody>
                {table.rows.slice(0, MAX_TABLE_ROWS).map((row, rowIndex) => (
                  <tr key={rowIndex}>
                    <td className="line">{row.label}</td>
                    {row.cells.map((cell, cellIndex) => <td key={cellIndex} className="num">{cell ?? MISSING_VALUE}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </>
  );
}
