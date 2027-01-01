import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const source = name => readFileSync(new URL('../Frontend/js/' + name, import.meta.url), 'utf8');
const between = (text, from, to) => { const a = text.indexOf(from), b = text.indexOf(to, a); assert.ok(a >= 0 && b > a, from); return text.slice(a, b); };

const N = { esc: v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])), icon: () => '', fileIcon: () => '' };
new Function('N', 'document', source('markdown.js'))(N, { addEventListener() {} });

/* Direction follows the words, not the first Latin name or a piece of code. */
{
  assert.equal(N.dirOf('عايز ريل ٢٠ ثانية'), 'rtl');
  assert.equal(N.dirOf('Orion هو مساعد ذكي يعمل على جهازك'), 'rtl');
  assert.equal(N.dirOf('`npm install` ثم شغل البرنامج'), 'rtl');
  assert.equal(N.dirOf('The word سلام means peace'), 'ltr');
  assert.equal(N.dirOf('123 …'), 'ltr');
  assert.match(N.md('مرحبا بك'), /^<p dir="rtl">/);
  assert.match(N.md('Hello'), /^<p>/);
  assert.match(N.md('1. طبق رئيسي\n2. لوجو'), /^<ol dir="rtl">/);
}

/* However a reply is cut up, feeding it piece by piece gives the same blocks as reading it whole. */
{
  const doc = ['# Title', '', 'para one', 'still one', '---', 'a | b', '--- | ---', '1 | 2', '', '- x', '  - y', '- z', 'tail', '```js', 'const a = 1;', '', '# not a title', '```',
    '> quote', '> more', '1. one', '2) two', '', 'مرحبا', '', '```', 'never closed', ''].join('\n');
  let seed = 7;
  const rnd = n => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) % n;
  for (let run = 0; run < 300; run++) {
    const s = {}, shown = [];
    const text = run % 2 ? doc : doc.repeat(3);
    for (let at = 0; at < text.length;) {
      at = Math.min(text.length, at + 1 + rnd(run % 3 ? 9 : 60));
      const { from, list } = N.mdFeed(s, text.slice(0, at));
      shown.splice(from, shown.length, ...list);
      assert.equal(shown.join(''), N.md(text.slice(0, at)));
    }
  }
  /* finished blocks are not read again, and a replaced reply starts over */
  const s = {};
  N.mdFeed(s, 'word\n\n'.repeat(500));
  assert.ok(N.mdFeed(s, 'word\n\n'.repeat(500) + 'x').list.length < 5);
  assert.deepEqual(N.mdFeed(s, 'other').from, 0);
}

/* Each chat keeps its own draft. */
{
  const disk = {};
  const store = { json: (k, d) => k in disk ? JSON.parse(disk[k]) : d, setJson: (k, v) => { disk[k] = JSON.stringify(v); } };
  const draftBook = new Function(between(source('composer.js'), '  function draftBook(', '  /* end of draftBook */') + 'return draftBook;')();
  const d = (text, attachments = [], calls = []) => ({ text, attachments, calls });
  let book = draftBook(store);
  book.save('a', d('for a', ['f.png']));
  book.save('new', d('fresh'));
  assert.deepEqual(book.read('a'), d('for a', ['f.png']));
  assert.deepEqual(book.read('b'), d(''));
  book.move('new', 'c');
  assert.deepEqual([book.has('new'), book.read('c').text], [false, 'fresh']);
  book.add('a', d('queued', ['g.png']));
  assert.deepEqual(book.read('a'), d('for a\nqueued', ['f.png', 'g.png']));
  assert.equal(draftBook(store).read('a').text, 'for a\nqueued', 'the text survives a reload');
  const other = draftBook(store);
  other.save('elsewhere', d('second window'));
  book.save('b', d('first window'));
  assert.ok(draftBook(store).has('elsewhere') && draftBook(store).has('b'), 'two windows keep each other\'s drafts');
  book.save('a', d('  '));
  assert.equal(book.has('a'), false);
  for (let i = 0; i < 70; i++) book.save('chat-' + i, d('x'));
  assert.ok(Object.keys(JSON.parse(disk['orion.drafts'])).length <= 50);
  assert.ok(book.has('chat-69'));
}

/* Text colours reach 4.5:1 on every surface they sit on. */
{
  const css = readFileSync(new URL('../Frontend/css/theme.css', import.meta.url), 'utf8');
  const lum = c => c.map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((a, v, i) => a + v * [.2126, .7152, .0722][i], 0);
  for (const theme of ['dark', 'light']) {
    const block = between(css, `html[data-theme="${theme}"]{`, '}');
    const raw = name => new RegExp(`--${name}:([^;]+);`).exec(block)[1].trim();
    const color = v => v[0] === '#' ? [...(v.length === 4 ? [...v.slice(1)].map(x => x + x) : v.slice(1).match(/../g))].map(x => parseInt(x, 16)).concat(1) : (([r, g, b, a]) => [+r, +g, +b, +a])(v.match(/[\d.]+/g));
    const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3]));
    const shell = color(raw('shell')), card = color(raw('card')), page = color(raw('background'));
    const surfaces = [shell, card, page, over(color(raw('selected')), shell), over(color(raw('secondary')), card), over(color(raw('side-hover')), shell)];
    for (const name of ['muted-fg', 'placeholder', 'fg2']) for (const s of surfaces) {
      const [a, b] = [lum(color(raw(name)).slice(0, 3)), lum(s.slice(0, 3))], ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      assert.ok(ratio >= 4.5, `${theme} --${name} is ${ratio.toFixed(2)}:1`);
    }
  }
}
console.log('ui core: OK');
