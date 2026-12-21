// Render a resolved resume spec (JSON from resume_kit.content.Spec) to .docx.
// Usage: node render.js spec.json out.docx
const fs = require('fs');
const { linkRuns } = require('./links.js');
const { packRows, columnRows, splitList, runOnLines, TEXT_WIDTH } = require('./columns.js');
const { Document, Packer, Paragraph, TextRun, AlignmentType, LevelFormat, BorderStyle, TabStopType } = require('docx');

const FONT = 'Calibri';
const ACCENT = '1F3A5F';
const spec = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
// Spacing stretch from fillpage.py: section/role gaps, paragraph/bullet gaps and line height, each a factor (1 = normal).
const SP = { gap: 1, para: 1, line: 1, ...(spec.spacing || {}) };
const gap = (n) => Math.round(n * SP.gap);
const pgap = (n) => Math.round(n * SP.para);

const heading = (t, links) => new Paragraph({
  spacing: { before: gap(160), after: gap(60) },
  border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: ACCENT, space: 1 } },
  children: linkRuns(t, links, { bold: true, size: 21, color: ACCENT }, (s) => s.toUpperCase()),
});

// "Label: rest" with bold label. A longer lead-in is a sentence with a late colon, not a label.
const MAX_LABEL = 80;
const bullet = (text, links) => {
  const m = text.match(new RegExp(`^([^:]{2,${MAX_LABEL}}):\\s(.*)$`));
  const runs = m
    ? [...linkRuns(m[1] + ': ', links, { bold: true }), ...linkRuns(m[2], links)]
    : linkRuns(text, links);
  return new Paragraph({ numbering: { reference: 'b', level: 0 }, spacing: { after: pgap(30) }, children: runs });
};
// A "Lead: “one”; “two”" bullet: the lead as the bullet, then the items under it in two columns when that takes
// no more lines than running them on (items too long to pair would add rows, so they stay run on, under the lead).
const LIST_INDENT = 300;
const listBullet = (text, links) => {
  const list = splitList(text);
  if (!list) return [bullet(text, links)];
  const lead = new Paragraph({ numbering: { reference: 'b', level: 0 }, spacing: { after: 10 },
    children: linkRuns(list.lead + ':', links, { bold: true }) });
  const room = TEXT_WIDTH - LIST_INDENT;
  const columns = packRows(list.items, room).length + 1 <= runOnLines([text], TEXT_WIDTH);
  const rows = columns
    ? columnRows(list.items, (s) => linkRuns(s, links), { indent: LIST_INDENT, spacing: { after: 10 } })
    : [new Paragraph({ indent: { left: LIST_INDENT }, spacing: { after: 10 }, children: linkRuns(list.items.join('; '), links) })];
  return [lead, ...rows];
};
const plainBullet = (text) => new Paragraph({ numbering: { reference: 'b', level: 0 }, spacing: { after: pgap(30) }, children: [new TextRun(text)] });

const role = (title, org, dates) => new Paragraph({
  spacing: { before: gap(100), after: pgap(40) },
  keepNext: true,
  tabStops: [{ type: TabStopType.RIGHT, position: 10800 }],
  children: [
    new TextRun({ text: title, bold: true }),
    ...(org ? [new TextRun({ text: '  |  ' + org })] : []),  // a career break with no reason given has none
    ...(dates ? [new TextRun({ text: '\t' + dates, italics: true })] : []),
  ],
});

const para = (runs, opts = {}) => new Paragraph({ spacing: { after: pgap(40) }, ...opts, children: runs });
const centered = (after, run) => new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after }, children: [new TextRun(run)] });

// A cover letter: the resume's name and contact line, then plain paragraphs (spec.letter, from resume_kit.cover).
const letterBody = (letter) => {
  const body = { size: 22 }; // 11 pt: a letter reads at a larger size than the resume's 10 pt
  const p = (text, after, opts = {}) => new Paragraph({ spacing: { after, line: 264 }, ...opts, children: [new TextRun({ ...body, text })] });
  return [
    new Paragraph({ spacing: { after: 200 }, border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: ACCENT, space: 4 } }, children: [] }),
    ...(letter.subject ? [new Paragraph({ spacing: { after: 160 }, children: [new TextRun({ ...body, text: letter.subject, bold: true })] })] : []),
    p(letter.greeting, 160),
    ...letter.paragraphs.map((t) => p(t, 160)),
    p(letter.closing, 60, { keepNext: true }),
    new Paragraph({ spacing: { before: 120 }, children: [new TextRun({ ...body, text: spec.name, bold: true, color: ACCENT })] }),
  ];
};

const header = [
  centered(20, { text: spec.name, bold: true, size: 34, color: ACCENT }),
  ...(spec.headline ? [centered(20, { text: spec.headline, size: 20, color: '444444' })] : []),
  // one paragraph per line of spec.contact (plain items, then links)
  ...spec.contact.split('\n').map((line, i, lines) => centered(i === lines.length - 1 ? 60 : 0, { text: line, size: 18 })),
];

const children = spec.letter ? [...header, ...letterBody(spec.letter)] : [
  ...header,

  heading('Summary'),
  para([new TextRun(spec.summary)]),

  heading('Core Skills'),
  ...spec.skills.map((s) => bullet(s)),

  heading('Professional Experience'),
  ...spec.roles.flatMap((r) => [role(r.title, r.org, r.dates), ...r.bullets.map(plainBullet)]),

  ...(spec.open_source.length ? [heading(spec.open_source_heading, spec.open_source_links),
    ...spec.open_source.flatMap((s) => listBullet(s, spec.open_source_links))] : []),

  heading('Education'),
  ...spec.education.flatMap((e) => [
    para([new TextRun({ text: e.school, bold: true }), new TextRun(' — ' + e.degree)]),
    ...(e.coursework ? [para([new TextRun({ text: 'Relevant coursework: ', italics: true }), new TextRun({ text: e.coursework, italics: true })], { indent: { left: 200 } })] : []),
    ...(e.lines || []).map((line) => para([new TextRun({ text: line, italics: true })], { indent: { left: 200 } })),
  ]),

  ...(spec.certs.length ? [heading('Certifications')] : []),
  ...(spec.certs_inline
    ? [spec.certs.join('  •  ')].filter(Boolean).map((c) => para([new TextRun(c)], { spacing: { after: 20 } }))
    : columnRows(spec.certs.filter(Boolean), (c) => [new TextRun(c)])),
];

const doc = new Document({
  styles: { default: { document: { run: { font: FONT, size: 20 },
    ...(SP.line !== 1 ? { paragraph: { spacing: { line: Math.round(240 * SP.line) } } } : {}) } } },
  numbering: { config: [{ reference: 'b', levels: [{ level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 300, hanging: 200 } } } }] }] },
  sections: [{
    properties: { page: { size: { width: 12240, height: 15840 }, margin: { top: 720, bottom: 720, left: 720, right: 720 } } },
    children,
  }],
});

Packer.toBuffer(doc).then((b) => fs.writeFileSync(process.argv[3], b));
