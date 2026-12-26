// @ts-check
'use strict';

/* global acquireVsCodeApi, layout, orderRows, SIZE */

// Draws the lineage that extension.js sends

// @ts-ignore
const vscode = acquireVsCodeApi();
const NAMES = 'http://www.w3.org/2000/svg';
const DEPTHS = [0, 1, 2, 3, null];
const GUIDES = { install: 'How to install it', update: 'How to update it' };
const KIND_NAMES = { pdt: 'persistent derived table', unresolved: 'not found' };

const [toolbar, svg, legend, message, notes] = ['toolbar', 'graph', 'legend', 'message', 'notes'].map(
  (id) => /** @type {any} */ (document.getElementById(id))
);
/** @type {any} */
let shown = null;
/** @type {any[]} */
let boxes = [];
const view = { x: 0, y: 0, zoom: 1 };

window.addEventListener('message', ({ data }) => {
  if (data.type === 'lineage') {
    const isSame = shown?.lineage.focus === data.lineage.focus;
    shown = data;
    message.replaceChildren();
    drawToolbar();
    drawGraph();
    drawLegend();
    if (!isSame || !boxes.length) fit(0.7);
    move();
    drawNotes('');
  }
  if (data.type === 'message') {
    shown = null;
    toolbar.hidden = true;
    legend.hidden = true;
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

function drawToolbar() {
  const focus = shown.lineage.nodes.find((n) => n.id === shown.lineage.focus);
  toolbar.hidden = false;
  toolbar.replaceChildren(element('strong', `${kindName(focus)} ${fullName(focus)}`));
  if (shown.models.length > 1) {
    const select = document.createElement('select');
    for (const { id, name } of shown.models) select.add(new Option(name, id, false, id === focus.id));
    select.onchange = () => vscode.postMessage({ type: 'model', id: select.value });
    toolbar.append(group('Model', '', select));
  }
  toolbar.append(
    group('Uses', 'uses', ...steps('up')),
    group('Used by', 'used-by', ...steps('down')),
    follow(),
    button('Fit', () => (fit(0.1), move()))
  );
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
  if (explores.length) {
    const line = element('p', 'Its view is in explores: ');
    explores.forEach((explore, i) => {
      if (i) line.append(', ');
      const link = button(explore.name, () => vscode.postMessage({ type: 'focus', id: explore.id }));
      link.className = 'link';
      line.append(link);
    });
    notes.append(line);
  }
  const drawn = nodes.filter((n) => n.uses || n.used_by).length;
  if (drawn < total) notes.append(element('p', `Showing the nearest ${drawn} of ${total} objects.`));
  if (shown.unreadable.length) {
    const text = `Cannot be read, so changes in it are missing here: ${shown.unreadable.join(', ')}`;
    notes.append(warning(text));
  }
  if (extra) notes.append(warning(extra));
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

  const mark = (side) => {
    const sample = shape('g', { class: side });
    sample.append(shape('rect', { x: 11, y: 1, width: 4, height: 12, rx: 1, class: 'mark' }));
    return sample;
  };
  const line = (style) =>
    shape('path', { d: 'M1,7 L25,7', class: `arrow ${style}`, 'marker-end': 'url(#tip)' });
  const sign = (content, style) => {
    const sample = shape('g', { class: style });
    sample.append(text(content, 7, 11));
    return sample;
  };
  const has = (style) => arrows.some((a) => arrowStyle(a) === style);
  const rows = [
    [mark('focus'), 'Selected object', true],
    [mark('uses'), 'The selected object uses it', nodes.some((n) => n.uses)],
    [mark('used-by'), 'It uses the selected object', nodes.some((n) => n.used_by && !n.uses)],
    [line(''), 'Left is used by right', has('')],
    [line('conditional'), 'Used by, through Liquid', has('conditional')],
    [line('only-displays'), 'Used by, but cannot change a value (like drill_fields)', has('only-displays')],
    [line('missing'), 'Broken link: not found', has('missing')],
    [sign('↳', ''), 'Inherited with extends', nodes.some((n) => n.origin === 'inherited')],
  ];
  for (const [sample, meaning, isPresent] of rows) {
    if (!isPresent) continue;
    const picture = shape('svg', { width: 28, height: 14, 'aria-hidden': 'true' });
    picture.append(sample);
    const row = element('div', '');
    row.append(picture, meaning);
    legend.append(row);
  }
  legend.append(element('p', 'Click: open the code. Double-click: show its lineage.'));
}

/** @returns {'' | 'missing' | 'only-displays' | 'conditional'} */
function arrowStyle(arrow) {
  if (!arrow.resolved) return 'missing';
  if (arrow.only_displays) return 'only-displays';
  return arrow.conditional ? 'conditional' : '';
}

function drawGraph() {
  const { nodes, arrows, focus } = shown.lineage;
  const byId = new Map(nodes.map((n) => [n.id, n]));
  // A field is a row in the box of its view
  const boxOf = (id) => (shown.lineage.level === 'fields' && byId.has(byId.get(id).parent) ? byId.get(id).parent : id);
  const found = new Map();
  for (const node of nodes) {
    const id = boxOf(node.id);
    if (!found.has(id)) found.set(id, { id, node: byId.get(id), rows: [], x: 0, y: 0, height: 0 });
    if (id !== node.id) found.get(id).rows.push(node.id);
  }
  boxes = [...found.values()];
  const links = arrows.map((a) => ({ from: a.target, to: a.source }));
  // @ts-ignore
  for (const box of boxes) box.rows = orderRows(box.rows, links);
  // @ts-ignore
  layout(boxes, links.map(({ from, to }) => ({ from: boxOf(from), to: boxOf(to) })));

  const world = shape('g', { id: 'world' });
  const lines = shape('g');
  const heads = shape('defs');
  const tip = shape('marker', {
    id: 'tip', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 9, markerHeight: 9, orient: 'auto',
    markerUnits: 'userSpaceOnUse',
  });
  tip.append(shape('path', { d: 'M0,1 L9,5 L0,9 z', class: 'tip' }));
  heads.append(tip);
  world.append(lines);

  for (const arrow of arrows) {
    const from = end(found.get(boxOf(arrow.target)), arrow.target);
    const to = end(found.get(boxOf(arrow.source)), arrow.source);
    const d = curve(from, to);
    const line = shape('path', { d, class: `arrow ${arrowStyle(arrow)}`, 'marker-end': 'url(#tip)' });
    line.dataset.ends = JSON.stringify([arrow.source, arrow.target]);
    const hit = shape('path', { d, class: 'arrow-hit' });
    const [user, used] = [byId.get(arrow.source), byId.get(arrow.target)].map(fullName);
    const extra = arrow.only_displays ? ' (no effect on values)' : arrow.conditional ? ' (conditional)' : '';
    hit.append(title(`${user} → ${used}: ${arrow.kinds.join(', ')}${extra}`));
    lines.append(line, hit);
  }
  for (const box of boxes) {
    const card = shape('g', { transform: `translate(${box.x},${box.y})` });
    card.append(shape('rect', { width: SIZE.width, height: box.height, rx: 5, class: 'frame' }));
    const head = part(box.node, 0, SIZE.head, focus);
    head.append(
      text(kindName(box.node).toUpperCase(), 14, 15, 'kind'),
      text(short(box.node.name, 29), 14, 30, 'name')
    );
    card.append(head);
    box.rows.forEach((id, i) => {
      const node = byId.get(id);
      const y = SIZE.head + i * SIZE.row;
      const row = part(node, y, SIZE.row, focus);
      const kind = node.type && node.kind !== 'set' ? `${node.kind === 'measure' ? 'measure · ' : ''}${node.type}` : node.kind.replace('_', ' ');
      const name = (node.origin === 'inherited' ? '↳ ' : '') + node.name;
      row.append(
        text(short(name, Math.max(12, 31 - kind.length)), 14, y + 15),
        text(kind, SIZE.width - 8, y + 15, 'type')
      );
      card.append(row);
    });
    world.append(card);
  }
  svg.replaceChildren(heads, world);
}

/** One place to click: the head of a box, or a row. */
function part(node, y, height, focus) {
  const names = ['part'];
  if (node.id === focus) names.push('focus');
  else if (node.uses) names.push('uses');
  else if (node.used_by) names.push('used-by');
  if (node.kind === 'unresolved') names.push('missing');
  if (node.place) names.push('can-open');
  const group = shape('g', { class: names.join(' ') });
  group.dataset.id = node.id;
  group.append(
    shape('rect', { x: 1, y: y + 1, width: SIZE.width - 2, height: height - 2, rx: 4, class: 'hit' }),
    shape('rect', { x: 1, y: y + 3, width: 4, height: height - 6, rx: 1, class: 'mark' }),
    title(`${kindName(node)} ${fullName(node)}${node.origin === 'inherited' ? ' (inherited)' : ''}`)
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
  const right = Math.max(...boxes.map((b) => b.x + SIZE.width));
  const bottom = Math.max(...boxes.map((b) => b.y + b.height));
  const whole = Math.min(1, (width - 40) / right, (height - 24) / bottom);
  view.zoom = Math.max(least, whole);
  let [x, y] = [right / 2, bottom / 2];
  const { focus } = shown.lineage;
  const box = boxes.find((b) => b.id === focus || b.rows.includes(focus));
  if (whole < view.zoom && box) [x, y] = [box.x + SIZE.width / 2, end(box, focus).y];
  view.x = width / 2 - x * view.zoom;
  view.y = height / 2 - y * view.zoom;
}

function move() {
  document.getElementById('world')?.setAttribute(
    'transform', `translate(${view.x},${view.y}) scale(${view.zoom})`
  );
}

/** @type {{x: number, y: number, moved: boolean} | null} */
let drag = null;
svg.addEventListener('mousedown', (event) => {
  if (event.button === 0) drag = { x: event.clientX - view.x, y: event.clientY - view.y, moved: false };
});
window.addEventListener('mousemove', (event) => {
  if (!drag) return;
  if (!event.buttons) return void (drag = null); // released outside the panel
  const [x, y] = [event.clientX - drag.x, event.clientY - drag.y];
  if (!drag.moved && Math.hypot(x - view.x, y - view.y) < 4) return;
  drag.moved = true;
  [view.x, view.y] = [x, y];
  move();
});
svg.addEventListener('click', (event) => {
  const moved = drag?.moved;
  drag = null;
  const id = event.target.closest('.part')?.dataset.id;
  if (moved) return;
  for (const old of svg.querySelectorAll('.picked')) old.classList.remove('picked');
  if (!id) return;
  event.target.closest('.part').classList.add('picked');
  for (const line of svg.querySelectorAll('.arrow')) {
    if (JSON.parse(line.dataset.ends).includes(id)) line.classList.add('picked');
  }
  vscode.postMessage({ type: 'open', id });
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
  return KIND_NAMES[node.kind] ?? node.kind.replace('_', ' ');
}

/** `orders.amount` for a field, else the name. */
function fullName(node) {
  const parent = shown.lineage.nodes.find((n) => n.id === node.parent);
  const isRow = !['view', 'pdt', 'explore', 'model', 'table', 'datagroup', 'unresolved'].includes(node.kind);
  return parent && isRow ? `${parent.name}.${node.name}` : node.name;
}

function short(name, length) {
  return name.length > length ? `${name.slice(0, length - 1)}…` : name;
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

function group(label, side, ...content) {
  const made = element('span', label);
  made.className = `group ${side}`;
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
