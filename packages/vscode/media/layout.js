// @ts-check
'use strict';

// Where each box goes: what is used is on the left of what uses it

const SIZE = { width: 280, head: 38, row: 22, foot: 6, gapX: 80, gapY: 20 };

/**
 * @typedef {{id: string, rows: string[], more: string, x: number, y: number, height: number}} Box
 * `more` is the text of a last row, or empty
 * @typedef {{from: string, to: string}} Link from the box that is used to the box that uses it
 */

/**
 * Sets x, y and height of every box. The same input always gives the same picture.
 * @param {Box[]} boxes @param {Link[]} links
 */
function layout(boxes, links) {
  const between = links.filter((link) => link.from !== link.to);
  const column = columns(boxes, between);
  /** @type {Box[][]} */
  const groups = [];
  for (const box of boxes) {
    const rows = box.rows.length + (box.more ? 1 : 0);
    box.height = SIZE.head + (rows ? rows * SIZE.row + SIZE.foot : 0);
    (groups[column.get(box.id) ?? 0] ??= []).push(box);
  }
  sortRows(groups, between);
  const heights = groups.map((g) => g.reduce((sum, box) => sum + box.height + SIZE.gapY, -SIZE.gapY));
  const tallest = Math.max(0, ...heights);
  groups.forEach((group, i) => {
    let y = (tallest - heights[i]) / 2;
    for (const box of group) {
      box.x = i * (SIZE.width + SIZE.gapX);
      box.y = y;
      y += box.height + SIZE.gapY;
    }
  });
}

/** Every box is right of all boxes it uses, except where links form a circle.
 * @param {{id: string}[]} boxes @param {Link[]} links */
function columns(boxes, links) {
  /** @type {Map<string, string[]>} */
  const uses = new Map(boxes.map((box) => [box.id, []]));
  for (const link of links) uses.get(link.to)?.push(link.from);
  /** @type {Map<string, number>} */
  const column = new Map();
  const open = new Set();
  for (const first of uses.keys()) {
    const stack = [first];
    while (stack.length) {
      const id = stack[stack.length - 1];
      if (column.has(id)) {
        stack.pop();
        continue;
      }
      open.add(id);
      const next = (uses.get(id) ?? []).filter((other) => !column.has(other) && !open.has(other));
      if (next.length) {
        stack.push(next[0]);
        continue;
      }
      // What is still open is part of a circle, and has no column yet
      const known = (uses.get(id) ?? []).map((other) => column.get(other) ?? -1);
      column.set(id, Math.max(-1, ...known) + 1);
      open.delete(id);
      stack.pop();
    }
  }
  return column;
}

/** The rows of one box: primary keys on top, then each row below the rows it uses.
 * @param {string[]} rows @param {Link[]} links between rows @param {(id: string) => boolean} isKey */
function orderRows(rows, links, isKey) {
  const inside = new Set(rows);
  const own = links.filter((l) => inside.has(l.from) && inside.has(l.to) && l.from !== l.to);
  const level = columns(rows.map((id) => ({ id })), own);
  const place = (/** @type {string} */ id) => (isKey(id) ? -1 : level.get(id) ?? 0);
  return [...rows].sort((a, b) => place(a) - place(b));
}

/** Moves boxes next to the ones they are linked to, so that fewer lines cross.
 * @param {Box[][]} groups @param {Link[]} links */
function sortRows(groups, links) {
  /** @type {Map<string, string[]>} */
  const near = new Map(groups.flat().map((box) => [box.id, []]));
  for (const { from, to } of links) {
    near.get(from)?.push(to);
    near.get(to)?.push(from);
  }
  const position = new Map();
  const number = (/** @type {Box[]} */ group) =>
    group.forEach((box, i) => position.set(box.id, (i + 0.5) / group.length));
  groups.forEach(number);
  for (let pass = 0; pass < 6; pass++) {
    for (const group of pass % 2 ? [...groups].reverse() : groups) {
      const wanted = new Map(
        group.map((box) => {
          const others = (near.get(box.id) ?? []).map((id) => position.get(id));
          const sum = others.reduce((a, b) => a + b, 0);
          return [box.id, others.length ? sum / others.length : position.get(box.id)];
        })
      );
      group.sort((a, b) => wanted.get(a.id) - wanted.get(b.id));
      number(group);
    }
  }
}

/**
 * Everything that the starts use and that uses them, and the arrows in between. As in the
 * lineage itself, nothing is followed through an arrow that only displays or an object in `last`.
 * @param {string[]} starts
 * @param {{source: string, target: string, only_displays: boolean}[]} arrows
 * @param {(id: string) => boolean} last
 */
function path(starts, arrows, last) {
  const ids = new Set(starts);
  /** @type {Set<object>} */
  const between = new Set();
  for (const [here, there] of /** @type {const} */ ([['source', 'target'], ['target', 'source']])) {
    /** @type {Map<string, typeof arrows>} */
    const next = new Map();
    for (const arrow of arrows) {
      const known = next.get(arrow[here]);
      if (known) known.push(arrow);
      else next.set(arrow[here], [arrow]);
    }
    const seen = new Set(starts);
    const waiting = [...starts];
    while (waiting.length) {
      for (const arrow of next.get(/** @type {string} */ (waiting.pop())) ?? []) {
        const id = arrow[there];
        between.add(arrow);
        ids.add(id);
        if (seen.has(id) || arrow.only_displays || last(id)) continue;
        seen.add(id);
        waiting.push(id);
      }
    }
  }
  return { ids, arrows: between };
}

/**
 * The points between which an arrow is drawn, so that it passes above or below the boxes on its
 * way and not behind them. From point to point it bends; across boxes it is a straight line.
 * @param {{x: number, y: number}} start @param {{x: number, y: number}} end right of the start
 * @param {{x: number, y: number, height: number}[]} boxes the ones it must not cross
 */
function route(start, end, boxes) {
  const space = SIZE.gapY / 3;
  const between = boxes
    .filter((box) => box.x >= start.x && box.x + SIZE.width <= end.x)
    .sort((a, b) => a.x - b.x);
  /** @type {{left: number, right: number, taken: number[][]}[]} boxes above each other */
  const stacks = [];
  for (const { x, y, height } of between) {
    const last = stacks[stacks.length - 1];
    const taken = [y - space, y + height + space];
    if (last && x < last.right) {
      last.taken.push(taken);
      last.right = Math.max(last.right, x + SIZE.width);
    } else stacks.push({ left: x, right: x + SIZE.width, taken: [taken] });
  }
  const points = [start];
  for (const { left, right, taken } of stacks) {
    const from = points[points.length - 1];
    let y = from.y + ((end.y - from.y) * (left - from.x)) / Math.max(1, end.x - from.x);
    let [top, bottom] = [y, y];
    // Boxes without room between them are passed as one
    for (const [low, high] of taken.sort((a, b) => a[0] - b[0])) {
      if (low < bottom && high > top) [top, bottom] = [Math.min(top, low), Math.max(bottom, high)];
    }
    for (const [low, high] of taken.sort((a, b) => b[1] - a[1])) {
      if (low < bottom && high > top) [top, bottom] = [Math.min(top, low), Math.max(bottom, high)];
    }
    y = y - top <= bottom - y ? top : bottom;
    points.push({ x: left, y }, { x: right, y });
  }
  return [...points, end];
}

if (typeof module !== 'undefined') module.exports = { layout, orderRows, path, route, SIZE };
