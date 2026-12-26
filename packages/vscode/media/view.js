// @ts-check
'use strict';

/* global acquireVsCodeApi, layout, orderRows, path, SIZE */

// Draws the lineage that extension.js sends

// @ts-ignore
const vscode = acquireVsCodeApi();
const NAMES = 'http://www.w3.org/2000/svg';
const DEPTHS = [0, 1, 2, 3, null];
const GUIDES = { install: 'How to install it', update: 'How to update it' };
const KIND_NAMES = {
  pdt: 'persistent derived table', unresolved: 'not found', conditional_ref: 'conditional reference',
};
// Each color has a name in view.css, and stands for these kinds
/** @type {Record<string, string[]>} */
const OBJECT_COLORS = {
  view: ['view'],
  pdt: ['pdt'],
  explore: ['explore', 'join'],
  dimension: ['dimension', 'dimension_group'],
  measure: ['measure'],
  input: ['filter', 'parameter'],
  other: ['model', 'table', 'datagroup', 'set'],
  missing: ['unresolved'],
};
const LINK_COLORS = ['extends', 'derives_from', 'joins', 'references', 'contains'];

const [toolbar, svg, legend, message, notes] = ['toolbar', 'graph', 'legend', 'message', 'notes'].map(
  (id) => /** @type {any} */ (document.getElementById(id))
);
/** @type {any} */
let shown = null;
/** @type {any[]} */
let boxes = [];
/** @type {Map<string, any>} the shown objects */
let byId = new Map();
/** @type {any[]} each arrow with its lines and boxes */
let drawn = [];
/** @type {any} what the user clicked: `{id}` or `{arrow}` */
let picked = null;
/** @type {Map<string, {x: number, y: number}>} the boxes that the user moved */
const placed = new Map();
/** The box that stays where it is when the graph is drawn again */
let anchor = '';
const view = { x: 0, y: 0, zoom: 1 };

window.addEventListener('message', ({ data }) => {
  if (data.type === 'lineage') {
    const isSame = shown?.lineage.focus === data.lineage.focus;
    if (!isSame) {
      picked = null;
      placed.clear();
    }
    const kept = () => boxes.find((b) => b.id === anchor) ?? boxes.find((b) => holds(b, data.lineage.focus));
    const { x, y } = kept() ?? {};
    shown = data;
    message.replaceChildren();
    drawToolbar();
    drawGraph();
    drawLegend();
    const now = kept();
    if (isSame && x !== undefined && now) {
      view.x += (x - now.x) * view.zoom;
      view.y += (y - now.y) * view.zoom;
    } else fit(0.7);
    anchor = '';
    move();
    drawNotes('');
  }
  if (data.type === 'message') {
    shown = null;
    toolbar.hidden = true;
    legend.hidden = true;
    boxes = [];
    svg.replaceChildren();
    notes.replaceChildren();
    message.replaceChildren(data.text);
    if (data.action) {
      if (data.action in GUIDES) {
        message.append(button(GUIDES[data.action], () => vscode.postMessage({ type: 'guide' })));
      }
      message.append(button('Restart', () => vscode.postMessage({ type: 'restart' })));
    }
  }
  if (data.type === 'note') {
    if (shown) drawNotes(data.text);
    else message.replaceChildren(data.text);
  }
});

const reset = button('Reset layout', () => {
  placed.clear();
  reset.hidden = true;
  drawGraph();
  fit(0.7);
  move();
});

function drawToolbar() {
  const focus = shown.lineage.nodes.find((n) => n.id === shown.lineage.focus);
  toolbar.hidden = false;
  toolbar.replaceChildren(element('strong', `${kindName(focus)} ${fullName(focus)}`));
  if (shown.models.length > 1) {
    const select = document.createElement('select');
    for (const { id, name } of shown.models) select.add(new Option(name, id, false, id === focus.id));
    select.onchange = () => vscode.postMessage({ type: 'model', id: select.value });
    toolbar.append(group('Model', select));
  }
  toolbar.append(
    group('Uses', ...steps('up')),
    group('Used by', ...steps('down')),
    follow(),
    button('Fit', () => (fit(0.1), move())),
    reset
  );
  reset.hidden = !placed.size;
}

/** @param {'up' | 'down'} side */
function steps(side) {
  return DEPTHS.map((depth) => {
    const step = button(depth === null ? 'All' : String(depth), () => {
      shown[side] = depth;
      vscode.postMessage({ type: 'depth', up: shown.up, down: shown.down });
    });
    step.setAttribute('aria-pressed', String(shown[side] === depth));
    step.title = depth === null ? 'Follow every link' : `Follow ${depth} ${depth === 1 ? 'link' : 'links'}`;
    return step;
  });
}

function follow() {
  const box = document.createElement('input');
  box.type = 'checkbox';
  box.checked = shown.follow;
  box.onchange = () => vscode.postMessage({ type: 'follow', on: box.checked });
  const label = element('label', '');
  label.className = 'group';
  label.append(box, 'Follow cursor');
  return label;
}

/** @param {string} extra */
function drawNotes(extra) {
  const { explores, total, nodes } = shown.lineage;
  notes.replaceChildren();
  if (picked?.arrow) {
    const { source, target } = picked.arrow;
    notes.append(line(objectLink(source), ' uses ', objectLink(target), `: ${linkNames(picked.arrow)}`));
  }
  if (explores.length) {
    const names = explores.map((explore) =>
      linkButton(explore.name, () => vscode.postMessage({ type: 'focus', id: explore.id }))
    );
    notes.append(line('Its view is in explores: ', ...names.flatMap((name, i) => (i ? [', ', name] : [name]))));
  }
  const drawn = nodes.filter((n) => n.uses || n.used_by).length;
  if (drawn < total) notes.append(line(`Showing the nearest ${drawn} of ${total} objects.`));
  if (shown.unreadable.length) {
    const text = `Cannot be read, so changes in it are missing here: ${shown.unreadable.join(', ')}`;
    notes.append(warning(text));
  }
  if (extra) notes.append(warning(extra));
}

/** The name of an object at the end of an arrow. A click moves the graph to it. */
function objectLink(id) {
  return linkButton(fullName(shown.lineage.nodes.find((n) => n.id === id)), () => {
    center(id, view.zoom);
    move();
  });
}

/** Explains what is in this graph, with the same styles as the graph. */
function drawLegend() {
  const { nodes, arrows } = shown.lineage;
  const isOpen = vscode.getState()?.legend ?? true;
  const toggle = button('Legend', () => {
    vscode.setState({ legend: !isOpen });
    drawLegend();
  });
  toggle.setAttribute('aria-expanded', String(isOpen));
  legend.hidden = false;
  legend.replaceChildren(toggle);
  if (!isOpen) return;

  const mark = (style) => {
    const sample = shape('g', { class: style });
    sample.append(shape('rect', { x: 8, y: 1, width: 12, height: 12, rx: 2, class: 'mark' }));
    return sample;
  };
  const stroke = (style) =>
    shape('path', { d: 'M1,7 L25,7', class: `arrow ${style}`, 'marker-end': `url(#tip-${style.split(' ')[0]})` });
  const kinds = new Set(nodes.map((n) => n.kind));
  const objects = Object.keys(OBJECT_COLORS).map((style) => {
    const names = OBJECT_COLORS[style].filter((kind) => kinds.has(kind));
    return [mark(style), names.map((kind) => kindName({ kind })).join(', '), names.length];
  });
  const has = (test) => arrows.some(test);
  const lines = [
    ...LINK_COLORS.map((kind) => [stroke(kind), kindName({ kind }), has((a) => linkColor(a) === kind)]),
    [stroke('missing'), 'not found', has((a) => !a.resolved)],
    [stroke('references conditional'), 'dashed: conditional, through Liquid', has((a) => lineStyle(a) === 'conditional')],
    [stroke('references only-displays'), 'dotted: cannot change a value (like drill_fields)', has((a) => lineStyle(a) === 'only-displays')],
  ];
  const focus = shape('g', { class: 'focus' });
  focus.append(shape('rect', { x: 3, y: 2, width: 22, height: 10, rx: 2, class: 'hit' }));
  const inherited = shape('g');
  inherited.append(text('↳', 8, 11));
  objects.push(
    [focus, 'the lineage is of this one', true],
    [inherited, 'inherited with extends', nodes.some((n) => n.origin === 'inherited')]
  );
  const table = element('div', '');
  table.className = 'columns';
  table.append(legendColumn('Objects', objects), legendColumn('Used → used by', lines));
  legend.append(
    table,
    element('p', 'Click: open the code and show its path. Double-click: show its lineage.')
  );
}

/** @param {string} heading @param {any[][]} rows picture, meaning, and whether it is in this graph */
function legendColumn(heading, rows) {
  const column = element('div', '');
  const present = rows.filter((row) => row[2]);
  if (present.length) column.append(element('strong', heading));
  for (const [sample, meaning] of present) {
    const picture = shape('svg', { width: 28, height: 14, 'aria-hidden': 'true' });
    picture.append(sample);
    const row = element('div', '');
    row.className = 'row';
    row.append(picture, meaning);
    column.append(row);
  }
  return column;
}

/** Several links can be joined into one arrow: its color is that of the first in the legend. */
function linkColor(arrow) {
  if (!arrow.resolved) return 'missing';
  return LINK_COLORS.find((kind) => arrow.kinds.includes(kind)) ?? 'references';
}

/** @returns {'' | 'only-displays' | 'conditional'} */
function lineStyle(arrow) {
  if (arrow.only_displays) return 'only-displays';
  return arrow.conditional ? 'conditional' : '';
}

function linkNames(arrow) {
  const names = arrow.kinds.map((kind) => kindName({ kind })).join(', ');
  const facts = [
    arrow.conditional && !arrow.kinds.includes('conditional_ref') && 'conditional',
    arrow.only_displays && 'cannot change a value',
    !arrow.resolved && 'not found',
  ].filter(Boolean);
  return facts.length ? `${names} (${facts.join(', ')})` : names;
}

function drawGraph() {
  const { nodes, arrows, focus, level } = shown.lineage;
  byId = new Map(nodes.map((n) => [n.id, n]));
  const found = new Map();
  for (const node of nodes) {
    const id = boxOf(node.id);
    if (!found.has(id)) {
      found.set(id, { id, node: byId.get(id), rows: [], more: '', x: 0, y: 0, height: 0 });
    }
    if (id !== node.id) found.get(id).rows.push(node.id);
  }
  boxes = [...found.values()];
  const links = arrows.map((a) => ({ from: a.target, to: a.source }));
  for (const box of boxes) {
    // @ts-ignore
    box.rows = orderRows(box.rows, links);
    const { hidden } = box.node;
    if (shown.opened.includes(box.id)) box.more = 'show less ▾';
    else if (hidden) box.more = box.rows.length ? `+${hidden} more ▸` : `${hidden} ${hidden === 1 ? 'field' : 'fields'} ▸`;
  }
  // @ts-ignore
  layout(boxes, links.map(({ from, to }) => ({ from: boxOf(from), to: boxOf(to) })));
  for (const box of boxes) Object.assign(box, placed.get(box.id));

  const world = shape('g', { id: 'world' });
  const lines = shape('g');
  const heads = shape('defs');
  for (const kind of [...LINK_COLORS, 'missing']) {
    const tip = shape('marker', {
      id: `tip-${kind}`, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 9, markerHeight: 9,
      orient: 'auto', markerUnits: 'userSpaceOnUse',
    });
    tip.append(shape('path', { d: 'M0,1 L9,5 L0,9 z', class: `tip ${kind}` }));
    heads.append(tip);
  }
  world.append(lines);

  drawn = arrows.map((arrow, i) => {
    const color = linkColor(arrow);
    const line = shape('path', { class: `arrow ${color} ${lineStyle(arrow)}`, 'marker-end': `url(#tip-${color})` });
    const hit = shape('path', { class: 'arrow-hit' });
    hit.dataset.arrow = i;
    const [user, used] = [arrow.source, arrow.target].map((id) => fullName(byId.get(id)));
    hit.append(title(`${user} uses ${used}: ${linkNames(arrow)}`));
    lines.append(line, hit);
    return { arrow, line, hit, from: found.get(boxOf(arrow.target)), to: found.get(boxOf(arrow.source)) };
  });
  for (const box of boxes) {
    const card = shape('g', { class: 'card' });
    card.dataset.box = box.id;
    card.append(shape('rect', { width: SIZE.width, height: box.height, rx: 5, class: 'frame' }));
    const head = part(box.node, 0, SIZE.head, focus);
    head.append(
      text(kindName(box.node).toUpperCase(), 14, 15, 'kind'),
      text(cut(box.node.name, SIZE.width - 22, HEAD_FONT), 14, 30, 'name')
    );
    card.append(head);
    box.rows.forEach((id, i) => {
      const node = byId.get(id);
      const y = SIZE.head + i * SIZE.row;
      const row = part(node, y, SIZE.row, focus);
      if (level === 'fields' && id !== focus && !node.uses && !node.used_by) row.classList.add('unrelated');
      const name = cut((node.origin === 'inherited' ? '↳ ' : '') + node.name, SIZE.width - 22, ROW_FONT);
      row.append(text(name, 14, y + 15));
      // The name comes first: the type is only cut or left out here, and is always in the tooltip
      const space = SIZE.width - 22 - 10 - widthOf(name, ROW_FONT);
      const type = cut(typeName(node), space, TYPE_FONT);
      if (type.length > 5 || !type.endsWith('…')) row.append(text(type, SIZE.width - 8, y + 15, 'type'));
      card.append(row);
    });
    if (box.more) {
      const y = SIZE.head + box.rows.length * SIZE.row;
      const more = shape('g', { class: 'more' });
      more.append(
        shape('rect', { x: 1, y: y + 1, width: SIZE.width - 2, height: SIZE.row - 2, rx: 4, class: 'hit' }),
        text(box.more, 14, y + 15)
      );
      card.append(more);
    }
    box.card = card;
    world.append(card);
  }
  svg.replaceChildren(heads, world);
  place();
  if (picked?.arrow) {
    const { source, target } = picked.arrow;
    const same = arrows.find((a) => a.source === source && a.target === target);
    picked = same ? { arrow: same } : null;
  } else if (picked && !byId.has(picked.id)) picked = null;
  highlight();
}

/** Puts the boxes and the arrows between them where the layout or the user wants them. */
function place() {
  for (const box of boxes) box.card.setAttribute('transform', `translate(${box.x},${box.y})`);
  for (const { arrow, line, hit, from, to } of drawn) {
    const d = curve(end(from, arrow.target), end(to, arrow.source));
    line.setAttribute('d', d);
    hit.setAttribute('d', d);
  }
}

/** Shows the path of the picked object, or both ends of the picked arrow, and dims the rest. */
function highlight() {
  let lit = { ids: new Set(), arrows: new Set() };
  if (picked?.arrow) {
    lit = { ids: new Set([picked.arrow.source, picked.arrow.target]), arrows: new Set([picked.arrow]) };
  } else if (picked) {
    const rows = boxes.find((box) => box.id === picked.id)?.rows ?? [];
    const last = (id) => shown.lineage.level === 'fields' && (!isRow(byId.get(id)) || byId.get(id).kind === 'join');
    // @ts-ignore
    lit = path([picked.id, ...rows], shown.lineage.arrows, last);
  }
  svg.classList.toggle('has-pick', Boolean(picked));
  for (const { arrow, line } of drawn) line.classList.toggle('lit', lit.arrows.has(arrow));
  for (const box of boxes) {
    const isLit = lit.ids.has(box.id) || box.rows.some((id) => lit.ids.has(id));
    box.card.classList.toggle('lit', isLit);
    for (const group of box.card.querySelectorAll('.part')) {
      const { id } = group.dataset;
      group.classList.toggle('lit', id === box.id ? isLit : lit.ids.has(id));
      group.classList.toggle('picked', picked?.arrow ? lit.ids.has(id) : id === picked?.id);
    }
  }
}

/** One place to click: the head of a box, or a row. */
function part(node, y, height, focus) {
  const names = ['part', objectColor(node)];
  if (node.id === focus) names.push('focus');
  if (node.place) names.push('can-open');
  const group = shape('g', { class: names.join(' ') });
  group.dataset.id = node.id;
  const facts = [`${kindName(node)}${node.type ? ` (${node.type})` : ''}: ${fullName(node)}`];
  if (node.origin === 'inherited') facts.push('Inherited with extends');
  const chosen = fullName(byId.get(focus));
  if (node.id !== focus && node.uses) facts.push(`${chosen} uses it`);
  if (node.id !== focus && node.used_by) facts.push(`It uses ${chosen}`);
  group.append(
    shape('rect', { x: 1, y: y + 1, width: SIZE.width - 2, height: height - 2, rx: 4, class: 'hit' }),
    shape('rect', { x: 1, y: y + 3, width: 4, height: height - 6, rx: 1, class: 'mark' }),
    title(facts.join('\n'))
  );
  return group;
}

/** Where an arrow starts or ends: at a row, or at the head of a box. */
function end(box, id) {
  const row = box.rows.indexOf(id);
  return { box, y: box.y + (row < 0 ? SIZE.head / 2 : SIZE.head + (row + 0.5) * SIZE.row) };
}

function curve(from, to) {
  if (from.box === to.box) {
    const x = from.box.x + SIZE.width;
    const bend = x + 14 + Math.min(50, Math.abs(to.y - from.y) / 2); // a longer way goes further out
    return `M${x},${from.y} C${bend},${from.y} ${bend},${to.y} ${x},${to.y}`;
  }
  const [x1, x2] = [from.box.x + SIZE.width, to.box.x];
  if (x2 < x1) {
    // Only in a circle: go back below the boxes
    const low = Math.max(...boxes.map((b) => b.y + b.height)) + 60;
    return `M${x1},${from.y} C${x1 + 60},${low} ${x2 - 60},${low} ${x2},${to.y}`;
  }
  const bend = Math.max(40, (x2 - x1) / 2);
  return `M${x1},${from.y} C${x1 + bend},${from.y} ${x2 - bend},${to.y} ${x2},${to.y}`;
}

// --- Moving around ---

/** Show everything, but not smaller than `least`: then the chosen object is in the middle. */
function fit(least) {
  if (!boxes.length) return;
  const { width, height } = svg.getBoundingClientRect();
  // A box can be moved to the left of or above the others
  const [left, top] = [Math.min(...boxes.map((b) => b.x)), Math.min(...boxes.map((b) => b.y))];
  const right = Math.max(...boxes.map((b) => b.x + SIZE.width));
  const bottom = Math.max(...boxes.map((b) => b.y + b.height));
  const whole = Math.min(1, (width - 40) / (right - left), (height - 24) / (bottom - top));
  if (whole < least) return center(shown.lineage.focus, least);
  view.zoom = whole;
  view.x = (width - (left + right) * whole) / 2;
  view.y = (height - (top + bottom) * whole) / 2;
}

/** @param {string} id @param {number} zoom */
function center(id, zoom) {
  const { width, height } = svg.getBoundingClientRect();
  const box = boxes.find((b) => holds(b, id));
  view.zoom = zoom;
  view.x = width / 2 - (box.x + SIZE.width / 2) * zoom;
  view.y = height / 2 - end(box, id).y * zoom;
}

function move() {
  document.getElementById('world')?.setAttribute(
    'transform', `translate(${view.x},${view.y}) scale(${view.zoom})`
  );
}

/** @type {{x: number, y: number, moved: boolean, box: any} | null} what is dragged: a box, or everything */
let drag = null;
svg.addEventListener('mousedown', (event) => {
  if (event.button !== 0) return;
  const id = event.target.closest('.card')?.dataset.box;
  const box = boxes.find((b) => b.id === id);
  drag = { x: event.clientX, y: event.clientY, moved: false, box };
});
window.addEventListener('mousemove', (event) => {
  if (!drag) return;
  if (!event.buttons) return void (drag = null); // released outside the panel
  const [x, y] = [event.clientX - drag.x, event.clientY - drag.y];
  if (!drag.moved && Math.hypot(x, y) < 4) return;
  Object.assign(drag, { x: event.clientX, y: event.clientY, moved: true });
  const { box } = drag;
  if (box && boxes.includes(box)) {
    box.x += x / view.zoom;
    box.y += y / view.zoom;
    placed.set(box.id, { x: box.x, y: box.y });
    reset.hidden = false;
    place();
  } else {
    view.x += x;
    view.y += y;
    move();
  }
});
svg.addEventListener('click', (event) => {
  const moved = drag?.moved;
  drag = null;
  if (moved || !shown) return;
  const card = event.target.closest('.card');
  if (event.target.closest('.more')) {
    anchor = card.dataset.box;
    vscode.postMessage({ type: 'fields', id: anchor, all: !shown.opened.includes(anchor) });
    return;
  }
  const id = event.target.closest('.part')?.dataset.id;
  const arrow = event.target.dataset.arrow;
  picked = id ? { id } : arrow ? { arrow: drawn[Number(arrow)].arrow } : null;
  highlight();
  drawNotes('');
  if (id) vscode.postMessage({ type: 'open', id });
});
svg.addEventListener('dblclick', (event) => {
  const id = event.target.closest('.part')?.dataset.id;
  if (id && id !== shown.lineage.focus) vscode.postMessage({ type: 'focus', id });
});
svg.addEventListener('wheel', (event) => {
  event.preventDefault();
  const { left, top } = svg.getBoundingClientRect();
  const [x, y] = [event.clientX - left, event.clientY - top];
  const zoom = Math.min(2, Math.max(0.1, view.zoom * Math.exp(-event.deltaY * 0.002)));
  view.x = x - ((x - view.x) * zoom) / view.zoom;
  view.y = y - ((y - view.y) * zoom) / view.zoom;
  view.zoom = zoom;
  move();
}, { passive: false });

// --- Small helpers. Names from the project are only ever added as text, never as HTML ---

function kindName(node) {
  return KIND_NAMES[node.kind] ?? node.kind.replaceAll('_', ' ');
}

/** `Σ sum` for a measure, else its type or what kind it is, when that is not clear without it. */
function typeName(node) {
  if (node.kind === 'measure') return `Σ ${node.type ?? ''}`.trim();
  if (node.kind === 'dimension') return node.type ?? '';
  return isRow(node) ? kindName(node) : '';
}

function objectColor(node) {
  return Object.keys(OBJECT_COLORS).find((color) => OBJECT_COLORS[color].includes(node.kind)) ?? 'other';
}

/** Everything else is a box. */
function isRow(node) {
  return !['view', 'pdt', 'explore', 'model', 'table', 'datagroup', 'unresolved'].includes(node.kind);
}

/** The box that a shown object is in. A box is in itself. */
function boxOf(id) {
  const node = byId.get(id);
  return isRow(node) && byId.has(node.parent) ? node.parent : id;
}

function holds(box, id) {
  return box.id === id || box.rows.includes(id);
}

/** `orders.amount` for a field, else the name. */
function fullName(node) {
  const parent = shown.lineage.nodes.find((n) => n.id === node.parent);
  return parent && isRow(node) ? `${parent.name}.${node.name}` : node.name;
}

// The sizes are those of view.css
const [HEAD_FONT, ROW_FONT, TYPE_FONT] = ['600 12px', '12px', '10px'];
const ruler = /** @type {CanvasRenderingContext2D} */ (document.createElement('canvas').getContext('2d'));

function widthOf(name, font) {
  ruler.font = `${font} ${getComputedStyle(document.body).fontFamily}`;
  return ruler.measureText(name).width;
}

function cut(name, space, font) {
  if (widthOf(name, font) <= space) return name;
  let length = name.length;
  while (length > 0 && widthOf(`${name.slice(0, length)}…`, font) > space) length--;
  return `${name.slice(0, length)}…`;
}

/** A line of the notes. */
function line(...content) {
  const made = element('p', '');
  made.append(...content);
  return made;
}

function linkButton(label, action) {
  const made = button(label, action);
  made.className = 'link';
  return made;
}

function element(name, content) {
  const made = document.createElement(name);
  made.textContent = content;
  return made;
}

function warning(content) {
  const line = element('p', content);
  line.className = 'warning';
  return line;
}

function group(label, ...content) {
  const made = element('span', label);
  made.className = 'group';
  made.append(...content);
  return made;
}

function button(label, action) {
  const made = element('button', label);
  made.onclick = action;
  return made;
}

function shape(name, attributes = {}) {
  const made = /** @type {any} */ (document.createElementNS(NAMES, name));
  for (const [key, value] of Object.entries(attributes)) made.setAttribute(key, value);
  return made;
}

function title(content) {
  const made = shape('title');
  made.textContent = content;
  return made;
}

function text(content, x, y, name = '') {
  const made = shape('text', { x, y, class: name });
  made.textContent = content;
  return made;
}

vscode.postMessage({ type: 'ready' });
