const test = require('node:test');
const assert = require('node:assert');
const { layout, orderRows, path, route, SIZE } = require('../media/layout');

const box = (id, rows = []) => ({ id, rows, x: 0, y: 0, height: 0 });
const link = (from, to) => ({ from, to });
const place = (ids, links) => {
  const boxes = ids.map((id) => box(id));
  layout(boxes, links);
  return Object.fromEntries(boxes.map((b) => [b.id, b.x / (SIZE.width + SIZE.gapX)]));
};

test('what is used is on the left', () => {
  assert.deepEqual(place(['c', 'a', 'b'], [link('a', 'b'), link('b', 'c'), link('a', 'c')]), { a: 0, b: 1, c: 2 });
});
test('a circle ends', () => {
  const found = place(['a', 'b', 'c'], [link('a', 'b'), link('b', 'a'), link('b', 'c'), link('c', 'c')]);
  assert.ok(Object.values(found).every((x) => x >= 0 && x <= 2 && Number.isInteger(x)), JSON.stringify(found));
});
test('a long chain and many boxes', () => {
  const ids = Array.from({ length: 5000 }, (_, i) => `n${i}`);
  assert.equal(place(ids, ids.slice(1).map((id, i) => link(ids[i], id))).n4999, 4999);
});
test('boxes do not overlap', () => {
  const boxes = [box('a', ['1', '2']), box('b'), box('c', ['3']), box('d')];
  layout(boxes, [link('a', 'd'), link('b', 'd')]);
  for (const a of boxes) for (const b of boxes) {
    if (a !== b && a.x === b.x) assert.ok(a.y + a.height <= b.y || b.y + b.height <= a.y);
  }
});
test('no boxes', () => layout([], []));
test('a row is below the rows it uses', () => {
  assert.deepEqual(orderRows(['a', 'b', 'c'], [link('c', 'b'), link('b', 'a'), link('x', 'a')], () => false), ['c', 'b', 'a']);
});
test('a primary key is on top, also when it uses other rows', () => {
  assert.deepEqual(orderRows(['a', 'b', 'k'], [link('b', 'a'), link('a', 'k')], (id) => id === 'k'), ['k', 'b', 'a']);
});

const arrow = (source, target, only_displays = false) => ({ source, target, only_displays });
const lit = (starts, arrows, last = () => false) => {
  const found = path(starts, arrows, last);
  return [[...found.ids].sort().join(''), [...found.arrows].map((a) => a.source + a.target).sort().join(' ')];
};
test('a path goes all the way in both directions, but does not turn', () => {
  // d uses c uses b uses a; x also uses b, y is used by d
  const arrows = [arrow('d', 'c'), arrow('c', 'b'), arrow('b', 'a'), arrow('x', 'b'), arrow('d', 'y')];
  assert.deepEqual(lit(['c'], arrows), ['abcd', 'ba cb dc']);
});
test('a path shows, but does not follow, what only displays or is last', () => {
  assert.deepEqual(lit(['c'], [arrow('c', 'b', true), arrow('b', 'a')]), ['bc', 'cb']);
  assert.deepEqual(lit(['c'], [arrow('c', 'b'), arrow('b', 'a')], (id) => id === 'b'), ['bc', 'cb']);
  assert.deepEqual(lit(['b'], [arrow('c', 'b'), arrow('b', 'a')], (id) => id === 'b'), ['abc', 'ba cb']);
});
test('a path in a circle ends', () => {
  assert.deepEqual(lit(['a'], [arrow('a', 'b'), arrow('b', 'a'), arrow('a', 'a')]), ['ab', 'aa ab ba']);
});
test('a last row makes a box higher', () => {
  const boxes = [box('a'), { ...box('b'), more: '3 fields' }];
  layout(boxes, []);
  assert.equal(boxes[1].height - boxes[0].height, SIZE.row + SIZE.foot);
});

test('an arrow passes the boxes in between', () => {
  const at = (x, y, height = 100) => ({ x, y, height });
  const go = (boxes, y = 50, y2 = 50) => route({ x: 0, y }, { x: 1000, y: y2 }, boxes);
  assert.equal(go([]).length, 2);
  assert.equal(go([at(100, 200)])[1].y, 50); // nothing in the way
  assert.ok(go([at(100, 20)])[1].y < 20 && go([at(100, -20)])[1].y > 80); // the shorter way
  const wall = go([at(100, 0), at(100, 105), at(100, -105)])[1].y; // no room between them
  assert.ok(wall < -105 || wall > 205, String(wall));
  assert.ok(go([at(100, 0, 40), at(100, 60, 400)])[1].y > 40 && go([at(100, 0, 40), at(100, 60, 400)])[1].y < 60);
  assert.equal(go([at(-300, 0), at(900, 0)]).length, 2); // not between
});
test('no arrow crosses a box, whatever the layout', () => {
  let seed = 7;
  const random = (n) => (seed = (seed * 48271) % 2147483647) % n;
  for (let round = 0; round < 60; round++) {
    const boxes = Array.from({ length: 30 }, (_, i) => box(`b${i}`, Array.from({ length: random(12) }, (_, j) => `${i}.${j}`)));
    const links = Array.from({ length: 45 }, () => [random(30), random(30)]).filter(([a, b]) => a < b).map(([a, b]) => link(`b${a}`, `b${b}`));
    layout(boxes, links);
    const by = new Map(boxes.map((b) => [b.id, b]));
    for (const { from, to } of links) {
      const [a, b] = [by.get(from), by.get(to)];
      const points = route({ x: a.x + SIZE.width, y: a.y + 19 }, { x: b.x, y: b.y + 19 }, boxes.filter((o) => o !== a && o !== b));
      for (let i = 1; i < points.length; i++) for (const o of boxes) {
        const [p, q] = [points[i - 1], points[i]];
        const inX = o.x < q.x && o.x + SIZE.width > p.x;
        const inY = o.y < Math.max(p.y, q.y) && o.y + o.height > Math.min(p.y, q.y);
        assert.ok(!(inX && inY), `${from} to ${to} crosses ${o.id}`);
      }
    }
  }
});
