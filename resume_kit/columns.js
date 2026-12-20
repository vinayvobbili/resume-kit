// Two-column rows made with a tab stop, so a PDF reader extracts each row left to right and every entry whole.
// An entry too long for half the width takes a row of its own: nothing is wrapped, cut or shortened.
const { Paragraph, TextRun, TabStopType } = require('docx');

const TEXT_WIDTH = 10800;  // twips between the 0.5 in margins
const PT = 20;             // twips per point
const SAFETY = 1.06;       // the estimate below errs long, so a pair that "fits" really does

// Width in points of `text` in Calibri at `size` pt: a coarse per-letter table, enough to tell a short entry from a long one.
const NARROW = new Set("iljtfIr.,;:'’‘“” ()|!/-".split(''));
const WIDE = new Set('mwMW@%'.split(''));
function width(text, size = 10, safety = SAFETY) {
  let em = 0;
  for (const ch of text) {
    em += NARROW.has(ch) ? 0.27 : WIDE.has(ch) ? 0.8 : ch >= 'A' && ch <= 'Z' ? 0.58 : 0.46;
  }
  return em * size * safety;
}

// Rows of one or two entries, in order. Two entries share a row only when both fit in half of `room` twips.
function packRows(entries, room = TEXT_WIDTH, size = 10) {
  const half = (room / 2) / PT - 6;  // points, less a gap between the columns
  const fits = (e) => width(e, size) <= half;
  const rows = [];
  for (let i = 0; i < entries.length; i++) {
    if (i + 1 < entries.length && fits(entries[i]) && fits(entries[i + 1])) rows.push([entries[i], entries[++i]]);
    else rows.push([entries[i]]);
  }
  return rows;
}

// One paragraph per row; `cells(entry)` gives the runs of an entry. The second column starts at the middle.
function columnRows(entries, cells, { indent = 0, spacing = { after: 20 } } = {}) {
  const room = TEXT_WIDTH - indent;
  return packRows(entries, room).map((row) => new Paragraph({
    spacing,
    indent: { left: indent },
    tabStops: [{ type: TabStopType.LEFT, position: indent + Math.floor(room / 2) }],
    children: row.length === 2 ? [...cells(row[0]), new TextRun('\t'), ...cells(row[1])] : cells(row[0]),
  }));
}

// "Lead: “one”; “two”; “three”" -> {lead, items}, or null when the text is not such a list.
function splitList(text) {
  const m = text.match(/^([^:“]{2,80}):\s(“.*”)$/s);
  if (!m) return null;
  const items = m[2].split(/(?<=”);\s+(?=“)/);
  return items.length >= 2 ? { lead: m[1], items } : null;
}

// Lines the entries would take run on as one paragraph in `room` twips (an estimate, rounded up).
function runOnLines(entries, room = TEXT_WIDTH, size = 10) {
  return Math.ceil(width(entries.join('; '), size, 1) / (room / PT));  // no safety margin: it errs toward fewer lines
}

module.exports = { packRows, columnRows, splitList, runOnLines, width, TEXT_WIDTH };
