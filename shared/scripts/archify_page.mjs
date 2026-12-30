// node archify_page.mjs <archify folder> <draft> <page> <options>
//
// The options are a JSON object: askButtons (boolean), note and warning (plain text below the title, "" for none).
//
// Writes one guide page from a draft, and prints the problems to correct as a JSON list ([] when the page was written).
// archify.py runs this program: only archify's own functions can turn off the "Ask" buttons and fill the popups.
//
// A click on a box in the interactive view shows the text of the step that points at the box. A box without a step
// needs a row in a list that the page doesn't show:
//
//     @details diagram=inquiry-full
//     | e401 | The caller gets `401`. No row is written. |
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const HOUSE_STYLE = { locale: 'en', style: 'clean', feedback_links: false, allow_relative_links: true };
const DETAILS = /^@details diagram=(\S+)[ \t]*\n((?:\|.*(?:\n|$))+)/gm;

const [archify, draftArgument, page, options] = process.argv.slice(2);
const { askButtons, note, warning } = JSON.parse(options);
const draftPath = path.resolve(draftArgument);
const load = file => import(pathToFileURL(path.join(archify, file)));
const { parseExplainer } = await load('explainer/parse.mjs');
const { prepareExplainer } = await load('explainer/prepare.mjs');
const { renderExplainer } = await load('explainer/render.mjs');
const { NODE_COLLECTIONS } = await load('renderers/shared/node-collections.mjs');

const plain = text => text.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/`|\*\*/g, '').replaceAll('\\|', '|');

function finish(problems) {
  fs.writeSync(1, JSON.stringify(problems)); // process.exit can cut off process.stdout
  process.exit();
}

function takeDetails(draft) {
  const details = new Map(), problems = [];
  const lineOf = offset => draft.slice(0, offset).split('\n').length;
  const text = draft.replace(DETAILS, (block, diagram, rows, offset) => {
    const texts = details.get(diagram) ?? details.set(diagram, new Map()).get(diagram);
    rows.trimEnd().split('\n').forEach((row, index) => {
      const [, box, detail] = row.match(/^\|\s*([\w-]+)\s*\|\s*(.+?)\s*\|\s*$/) ?? [];
      if (box) texts.set(box, detail);
      else problems.push(`line ${lineOf(offset) + 1 + index}: write a details row as | box | text |`);
    });
    return block.replace(/[^\n]/g, ''); // the empty lines keep archify's line numbers right
  });
  for (const { index } of text.matchAll(/^@details/gm)) problems.push(`line ${lineOf(index)}: write @details diagram=<id>, with its rows on the next lines`);
  return { text, details, problems };
}

function explainBoxes(document, details) {
  const blocks = document.panels.flatMap(panel => panel.blocks), problems = [];
  const steps = blocks.filter(block => block.type === 'steps').flatMap(block => block.items);
  for (const { id, diagramType, spec } of blocks.filter(block => block.type === 'diagram')) {
    const texts = details.get(id) ?? new Map();
    details.delete(id);
    if (diagramType === 'erd') continue; // archify has no popup text for tables
    if (!spec) { problems.push(`diagram ${id}: write it as rows in the draft, not in a file of its own`); continue; }
    for (const { target, detail } of steps) {
      if (target?.diagram === id && target.node && detail && !texts.has(target.node)) texts.set(target.node, detail);
    }
    const boxes = spec[NODE_COLLECTIONS[diagramType]];
    for (const box of boxes) {
      if (texts.has(box.id)) box.detail = plain(texts.get(box.id));
      else problems.push(`diagram ${id}: box ${box.id} has no text. Point a step at it, or add it to @details diagram=${id}`);
      texts.delete(box.id);
    }
    for (const box of texts.keys()) problems.push(`diagram ${id}: there is no box ${box}`);
  }
  for (const id of details.keys()) problems.push(`@details: there is no diagram ${id}`);
  return problems;
}

// archify accepts these diagrams, but puts the steps below a wide one, and draws the arrow from above through a long row name.
function checkRows(document) {
  const problems = [];
  for (const { id, spec } of document.panels.flatMap(panel => panel.blocks)) {
    // archify draws a small flow as one row, and makes rows itself (lane-0, ...) for a draft that names none
    if (!(spec?.lanes?.length > 1) || spec.lanes[0].id === 'lane-0') continue;
    spec.lanes.forEach((row, index) => {
      const boxes = spec.nodes.filter(node => node.lane === row.id);
      if (boxes.length > 3) problems.push(`diagram ${id}: row ${row.id} has ${boxes.length} boxes. Use at most 3, and move the rest to a row of its own`);
      const longest = Math.floor((boxes[0]?.label.length ?? 0) / 2) + 1;
      if (index && row.label.length > longest) problems.push(`diagram ${id}: the name of row ${row.id}, "${row.label}", is crossed by an arrow. Use at most ${longest} characters`);
    });
  }
  return problems;
}

function readable(diagnostics, sourceMap) {
  return diagnostics.filter(entry => entry.severity === 'error').map(({ message, subject, supportedFixes }) => {
    let pointer = subject?.path ?? '';
    while (pointer && !sourceMap[pointer]) pointer = pointer.slice(0, pointer.lastIndexOf('/'));
    const line = sourceMap[pointer]?.line ?? subject?.line;
    return [line && `line ${line}: `, message, supportedFixes?.[0] && ` (${supportedFixes[0]})`].filter(Boolean).join('');
  });
}

// archify gives each panel a fixed number of 1px grid rows. Firefox ends a grid after 10,000 rows, so it cuts a long page there,
// and text that grows after the measurement (a larger font) is cut in every browser. Taller rows that may grow cut nothing.
const ROW_PX = 8;
const GROWING_ROWS = [
  ['.board.measured{grid-auto-rows:1px;row-gap:0}', `.board.measured{grid-auto-rows:minmax(${ROW_PX}px,auto);row-gap:0}.board.measured>.panel{margin-bottom:16px}`],
  ['`${Math.round(offset + top) + 1} / span ${Math.max(1,Math.round(height))}`',
    `\`\${Math.round((offset + top) / ${ROW_PX}) + 1} / \${Math.round((offset + top + height + gap) / ${ROW_PX}) + 1}\``],
];

function withGrowingRows(html) {
  return GROWING_ROWS.reduce((result, [from, to]) => {
    if (result.split(from).length !== 2) throw new Error(`archify's layout code changed: check GROWING_ROWS (${from})`);
    return result.replace(from, () => to);
  }, html);
}

const BELOW_TITLE = '</header><main id="board">';

function withLines(html) {
  if (html.split(BELOW_TITLE).length !== 2) throw new Error(`archify's page code changed: check BELOW_TITLE (${BELOW_TITLE})`);
  const plainText = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const lines = [
    warning && `<p role="alert" style="margin:0 0 16px;padding:12px 16px;border-radius:8px;background:#fde68a;color:#451a03;font-weight:600">${plainText(warning)}</p>`,
    note && `<p style="margin:0 0 16px;font-size:13px;opacity:.75">${plainText(note)}</p>`,
  ].filter(Boolean).join('');
  return html.replace(BELOW_TITLE, () => `</header>${lines}<main id="board">`);
}

const { text, details, problems } = takeDetails(fs.readFileSync(draftPath, 'utf8').replaceAll('\r\n', '\n'));
if (problems.length) finish(problems);
const { document, diagnostics, sourceMap } = parseExplainer(text, { inputPath: draftPath });
if (!document || diagnostics.some(entry => entry.severity === 'error')) finish(readable(diagnostics, {}));
const wrong = [...explainBoxes(document, details), ...checkRows(document)];
if (wrong.length) finish(wrong);
document.meta = { ...document.meta, ...HOUSE_STYLE };
try {
  const bundle = await prepareExplainer(JSON.stringify(document), { inputPath: draftPath, quality: 'showcase' });
  const features = { followUps: askButtons };
  const html = renderExplainer(bundle.document, { ...bundle, preparedBundle: bundle, pageDirectory: path.dirname(path.resolve(page)), features });
  fs.writeFileSync(page, withLines(withGrowingRows(html)));
  finish([]);
} catch (error) {
  const found = error.archifyDiagnostics ?? error.diagnostics;
  if (!found?.length) throw error;
  finish(readable(found, sourceMap));
}
