// Text runs with some of their words made clickable. The words are printed unchanged: a link only adds an underline.
const { TextRun, ExternalHyperlink } = require('docx');

const literal = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// Where each phrase of `links` ({words: url}) first stands as whole words in `text`; longer phrases claim first.
function spans(text, links) {
  const found = [];
  for (const words of Object.keys(links).sort((a, b) => b.length - a.length)) {
    const re = new RegExp(`(?<![\\p{L}\\p{N}])${literal(words)}(?![\\p{L}\\p{N}])`, 'gu');
    for (const m of text.matchAll(re)) {
      const [start, end] = [m.index, m.index + words.length];
      if (found.some((f) => start < f.end && end > f.start)) continue;
      found.push({ start, end, url: links[words] });
      break;
    }
  }
  return found.sort((a, b) => a.start - b.start);
}

// The runs for `text` in one style; `show` changes how each piece is printed (a heading's capitals).
function linkRuns(text, links = {}, style = {}, show = (s) => s) {
  const run = (piece, extra = {}) => new TextRun({ ...style, ...extra, text: show(piece) });
  const out = [];
  let at = 0;
  for (const { start, end, url } of spans(text, links)) {
    if (start > at) out.push(run(text.slice(at, start)));
    out.push(new ExternalHyperlink({ link: url, children: [run(text.slice(start, end), { underline: {} })] }));
    at = end;
  }
  if (at < text.length || !out.length) out.push(run(text.slice(at)));
  return out;
}

module.exports = { linkRuns };
