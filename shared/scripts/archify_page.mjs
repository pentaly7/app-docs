// node archify_page.mjs <archify folder> <draft> <page> <options>
//
// The options are a JSON object: askButtons (boolean), note and warning (plain text below the title, "" for none), and
// groupNames ({box type: name}, for an architecture without @groups).
//
// Writes one guide page from a draft, and prints the problems to correct as a JSON list ([] when the page was written).
// archify.py runs this program: only archify's own functions can turn off the "Ask" buttons and fill the popups.
//
// A click on a box in the interactive view shows the text of the step that points at the box. A box without a step
// needs a row in a list that the page doesn't show:
//
//     @details diagram=inquiry-full
//     | e401 | The caller gets `401`. No row is written. |
//
// An architecture shows where each box is, a server or a database for example, as a frame around the boxes:
//
//     @groups diagram=app-architecture
//     | Application server | gateway, store |
//     | Database server | db |
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const HOUSE_STYLE = { locale: 'en', style: 'clean', feedback_links: false, allow_relative_links: true };
const LISTS = /^@(details|groups) diagram=(\S+)[ \t]*\n((?:\|.*(?:\n|$))+)/gm;
const LIST_ROWS = { details: [/^\|\s*([\w-]+)\s*\|\s*(.+?)\s*\|\s*$/, '| box | text |'], groups: [/^\|\s*([^|]+?)\s*\|\s*([\w-]+(?:\s*,\s*[\w-]+)*)\s*\|\s*$/, '| name | box, box |'] };

const [archify, draftArgument, page, options] = process.argv.slice(2);
const { askButtons, note, warning, groupNames } = JSON.parse(options);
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

// { details, groups }: each { diagram id: Map(first cell of a row, second cell) }
function takeLists(draft) {
  const lists = { details: new Map(), groups: new Map() }, problems = [];
  const lineOf = offset => draft.slice(0, offset).split('\n').length;
  const text = draft.replace(LISTS, (block, list, diagram, rows, offset) => {
    const found = lists[list].get(diagram) ?? lists[list].set(diagram, new Map()).get(diagram);
    const [form, example] = LIST_ROWS[list];
    rows.trimEnd().split('\n').forEach((row, index) => {
      const [, first, second] = row.match(form) ?? [];
      if (first) found.set(first, second);
      else problems.push(`line ${lineOf(offset) + 1 + index}: write a ${list} row as ${example}`);
    });
    return block.replace(/[^\n]/g, ''); // the empty lines keep archify's line numbers right
  });
  for (const { 1: list, index } of text.matchAll(/^@(details|groups)/gm)) problems.push(`line ${lineOf(index)}: write @${list} diagram=<id>, with its rows on the next lines`);
  return { text, ...lists, problems };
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

// archify's rows for a draft put every box of a loop, such as a callback, in one column. Its automatic layout doesn't, and it
// keeps the boxes of a frame together.
function frameArchitectures(document, groups) {
  const problems = [];
  for (const { id, spec } of document.panels.flatMap(panel => panel.blocks)) {
    if (spec?.diagram_type !== 'architecture') continue;
    const frames = groups.get(id) ? [...groups.get(id)].map(([label, boxes]) => ({ label, wraps: boxes.split(/\s*,\s*/) })) : framesByType(spec.components);
    groups.delete(id);
    for (const { label, wraps } of frames) {
      for (const box of wraps) if (!spec.components.some(component => component.id === box)) problems.push(`diagram ${id}: group ${label} has no box ${box}`);
    }
    for (const box of spec.components) {
      const inside = frames.filter(frame => frame.wraps.includes(box.id)).length;
      if (inside !== 1) problems.push(`diagram ${id}: box ${box.id} is in ${inside} groups. Put it in one row of @groups diagram=${id}`);
      delete box.row;
      delete box.col;
    }
    spec.layout = { mode: 'auto' };
    spec.boundaries = frames.map(frame => ({ kind: 'region', ...frame }));
  }
  for (const id of groups.keys()) problems.push(`@groups: there is no @architecture ${id}`);
  return problems;
}

function framesByType(boxes) {
  const frames = new Map();
  for (const { id, type } of boxes) {
    const label = groupNames[type] ?? groupNames.backend;
    frames.set(label, [...frames.get(label) ?? [], id]);
  }
  return [...frames].map(([label, wraps]) => ({ label, wraps }));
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

// The browser draws a blur or a shadow again in each frame while the mouse moves over the interactive view. Without the blur
// behind the view and the shadow of every box, only the glow of the box under the mouse is left, and the hover is smooth.
const FLAT_BOXES = '<style>html[data-preset="classic"] .diagram-container>svg [data-node-id]>rect{filter:none!important}'
  + 'html[data-preset="classic"] .diagram-container>svg [data-node-id]{transition-property:opacity,fill-opacity,stroke-opacity,transform!important}</style>';
const SMOOTH_HOVER = [
  ['background:rgb(8 10 15/.72);backdrop-filter:blur(8px) saturate(.85)', 'background:rgb(8 10 15/.72);backdrop-filter:none'],
  ['html = html.slice(0, headMatch.index) + `<script>', `html = html.slice(0, headMatch.index) + \`${FLAT_BOXES}<script>`],
];

function withPatches(html) {
  const hasDiagram = html.includes('data-explainer-chunk="viewer"');
  return [...GROWING_ROWS, ...hasDiagram ? SMOOTH_HOVER : []].reduce((result, [from, to]) => {
    if (result.split(from).length !== 2) throw new Error(`archify's page code changed: check GROWING_ROWS and SMOOTH_HOVER (${from})`);
    return result.replace(from, () => to);
  }, html);
}

// The names of the frames and the key marks of an ERD are almost white in archify's page style.
const PAGE_STYLE = '<style>[data-graph-role="structural-frame-label"] text{fill:currentColor!important;font-weight:600}'
  + '.c-region{stroke:color-mix(in srgb,currentColor 45%,transparent)!important}'
  + '.er-key-badge{fill:color-mix(in srgb,currentColor 12%,transparent)!important}.er-key-badge+text{fill:currentColor!important}</style>';
const BELOW_TITLE = '</header><main id="board">';

function withLines(html) {
  if (html.split(BELOW_TITLE).length !== 2) throw new Error(`archify's page code changed: check BELOW_TITLE (${BELOW_TITLE})`);
  const plainText = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const lines = [
    warning && `<p role="alert" style="margin:0 0 16px;padding:12px 16px;border-radius:8px;background:#fde68a;color:#451a03;font-weight:600">${plainText(warning)}</p>`,
    note && `<p style="margin:0 0 16px;font-size:13px;opacity:.75">${plainText(note)}</p>`,
  ].filter(Boolean).join('');
  return html.replace(BELOW_TITLE, () => `</header>${PAGE_STYLE}${lines}<main id="board">`);
}

// The automatic layout can fail for one order of the boxes and work for another. Better without frames than no page, and better
// without lines: the page of an ERD lists its relations below the drawing too.
const ARRANGEMENTS = {
  architecture: [
    spec => spec,
    spec => ({ ...spec, components: [...spec.components].reverse() }),
    ({ boundaries, ...spec }) => spec,
  ],
  erd: [
    spec => spec,
    spec => ({ ...spec, entities: [...spec.entities].reverse() }),
    ({ relationships, ...spec }) => spec,
  ],
};
const LAYOUT_FAILED = /^explainer\/diagram-(render|check)$/;

async function prepare(document) {
  const diagrams = document.panels.flatMap(panel => panel.blocks).filter(block => block.spec?.diagram_type in ARRANGEMENTS);
  const specs = diagrams.map(diagram => diagram.spec);
  let first;
  for (let attempt = 0; attempt < (diagrams.length ? 3 : 1); attempt++) {
    diagrams.forEach((diagram, index) => { diagram.spec = ARRANGEMENTS[specs[index].diagram_type][attempt](specs[index]); });
    try {
      return await prepareExplainer(JSON.stringify(document), { inputPath: draftPath, quality: 'showcase' });
    } catch (error) {
      first ??= error;
      const errors = (error.archifyDiagnostics ?? error.diagnostics ?? []).filter(entry => entry.severity === 'error');
      if (!errors.length || !errors.every(entry => LAYOUT_FAILED.test(entry.code))) break;
    }
  }
  throw first;
}

const { text, details, groups, problems } = takeLists(fs.readFileSync(draftPath, 'utf8').replaceAll('\r\n', '\n'));
if (problems.length) finish(problems);
const { document, diagnostics, sourceMap } = parseExplainer(text, { inputPath: draftPath });
if (!document || diagnostics.some(entry => entry.severity === 'error')) finish(readable(diagnostics, {}));
const wrong = [...explainBoxes(document, details), ...checkRows(document), ...frameArchitectures(document, groups)];
if (wrong.length) finish(wrong);
document.meta = { ...document.meta, ...HOUSE_STYLE };
try {
  const bundle = await prepare(document);
  const features = { followUps: askButtons };
  const html = renderExplainer(bundle.document, { ...bundle, preparedBundle: bundle, pageDirectory: path.dirname(path.resolve(page)), features });
  fs.writeFileSync(page, withLines(withPatches(html)));
  finish([]);
} catch (error) {
  const found = error.archifyDiagnostics ?? error.diagnostics;
  if (!found?.length) throw error;
  finish(readable(found, sourceMap));
}
