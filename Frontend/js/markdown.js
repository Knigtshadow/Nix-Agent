/* Small, escape-first Markdown renderer and code highlighter. */
(() => {
  const { esc } = N;

  const TOKEN = /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|(?<![\w&])#[^\n]*)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|\b(\d+(?:\.\d+)?|true|false|null|None|True|False)\b|\b(const|let|var|function|return|if|else|for|while|class|def|import|from|export|async|await|new|try|catch|except|finally|with|as|in|of|not|and|or|elif|raise|throw|switch|case|break|continue)\b|\b([A-Za-z_]\w*)(?=\()/g;

  function highlight(code, lang) {
    if (code.length > 30000 || /^(text|txt|log|output|md|markdown)?$/i.test(lang || '')) return esc(code);
    const hashComments = /^(py|python|sh|bash|shell|ps1|powershell|yaml|yml|toml|ini)$/i.test(lang);
    let out = '', last = 0, m;
    TOKEN.lastIndex = 0;
    while ((m = TOKEN.exec(code))) {
      if (m[1] && m[1][0] === '#' && !hashComments) { TOKEN.lastIndex = m.index + 1; continue; }
      const isKey = m[2] && /^\s*:/.test(code.slice(TOKEN.lastIndex, TOKEN.lastIndex + 4));
      const cls = m[1] ? 'tk-c' : m[2] ? (isKey ? 'tk-k' : 'tk-s') : m[3] ? 'tk-n' : m[4] ? 'tk-k' : 'tk-f';
      out += esc(code.slice(last, m.index)) + `<span class="${cls}">${esc(m[0])}</span>`;
      last = TOKEN.lastIndex;
    }
    return out + esc(code.slice(last));
  }

  const codeBlock = (code, lang) =>
    `<div class="code"><div class="code-head"><span>${esc(lang || 'text')}</span><button class="ibtn" data-copy-code title="Copy" aria-label="Copy code">${N.icon('copy')}</button></div><pre><code>${highlight(code, lang)}</code></pre></div>`;

  function link(label, url) {
    if (/^https?:\/\//i.test(url)) return `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}${N.icon('external')}</a>`;
    if (/^[a-z][a-z0-9+.-]+:/i.test(url) && !/^file:/i.test(url)) return label; /* one letter is a Windows drive */
    const path = url.replace(/^file:\/+/i, '');
    return `<a class="file-link" data-open-file="${path}">${N.fileIcon(path)}${label}</a>`;
  }

  /* Input is raw; output is safe HTML. */
  function inline(text) {
    const held = [];
    const hold = html => `\u0000${held.push(html) - 1}\u0000`;
    let s = String(text).replace(/\u0000/g, '');
    s = s.replace(/`([^`\n]+)`/g, (_, c) => hold(`<code>${esc(c)}</code>`));
    s = esc(s);
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, url) =>
      hold(/^[a-z][a-z0-9+.-]*:/i.test(url) && !/^https?:/i.test(url) ? alt : `<img src="${/^https?:/i.test(url) ? url : '/api/media/file?path=' + encodeURIComponent(url)}" alt="${alt}">`));
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) => hold(link(label, url)));
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,:;])/g, (_, pre, url) => pre + hold(link(url, url)));
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, '$1<em>$2</em>').replace(/~~([^~]+)~~/g, '<del>$1</del>');
    for (let i = 0; i < 3 && s.includes('\u0000'); i++) s = s.replace(/\u0000(\d+)\u0000/g, (_, n) => held[n]);
    return s;
  }

  const cells = row => row.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));

  /* Which way a piece of text runs: by its words, so a Latin name or code at the start does not flip Arabic. */
  const RTL = /[\p{Script=Arabic}\p{Script=Hebrew}]/gu;
  function dirOf(text) {
    const words = String(text || '').replace(/`[^`]*`|https?:\/\/\S+/g, '');
    const rtl = (words.match(RTL) || []).length;
    if (!rtl) return 'ltr';
    return rtl >= (words.match(/\p{Script=Latin}/gu) || []).length || /^\P{L}*[\p{Script=Arabic}\p{Script=Hebrew}]/u.test(words) ? 'rtl' : 'ltr';
  }
  const dir = text => dirOf(text) === 'rtl' ? ' dir="rtl"' : '';

  const md = src => blocks(src).map(b => b.html).join('');

  /* One { html, end } per block; `end` is the line after it. */
  function blocks(src) {
    const lines = String(src || '').replace(/\r\n?/g, '\n').split('\n');
    const out = { list: [], push(html) { this.list.push({ html, end: i }); } };
    let i = 0, m;
    const blockStart = l => /^(\s*```|#{1,6}\s|>\s?|\s*([-*+]|\d+[.)])\s|\s*(---|\*\*\*)\s*$)/.test(l);
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if ((m = line.match(/^\s*```+\s*([\w+-]*)/))) {
        const body = [];
        i++;
        while (i < lines.length && !/^\s*```+\s*$/.test(lines[i])) body.push(lines[i++]);
        i++;
        out.push(codeBlock(body.join('\n'), m[1]));
      } else if ((m = line.match(/^(#{1,6})\s+(.*)/))) {
        const n = Math.min(m[1].length, 4);
        i++; out.push(`<h${n}${dir(m[2])}>${inline(m[2])}</h${n}>`);
      } else if (/^\s*(---|\*\*\*)\s*$/.test(line)) {
        i++; out.push('<hr>');
      } else if (line.includes('|') && /^\s*\|?\s*:?-{2,}[\s|:-]*$/.test(lines[i + 1] || '')) {
        const head = cells(line), rows = [];
        i += 2;
        while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]));
        out.push(`<div class="md-table"${dir(head.concat(...rows).join(' '))}><table><thead><tr>${head.map(c => `<th>${inline(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${head.map((_, k) => `<td>${inline(r[k] || '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
      } else if (/^>\s?/.test(line)) {
        const q = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) q.push(lines[i++].replace(/^>\s?/, ''));
        out.push(`<blockquote${dir(q.join(' '))}>${md(q.join('\n'))}</blockquote>`);
      } else if ((m = line.match(/^(\s*)([-*+]|\d+[.)])\s+/))) {
        const ordered = /\d/.test(m[2]), base = m[1].length, items = [];
        while (i < lines.length) {
          const it = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
          if (it && it[1].length <= base) {
            if (/\d/.test(it[2]) !== ordered) break;
            items.push([it[3]]); i++;
          } else if (items.length && /^\s+\S/.test(lines[i])) {
            items[items.length - 1].push(lines[i++].slice(base + 2));
          } else break;
        }
        const tag = ordered ? 'ol' : 'ul';
        const start = ordered && parseInt(m[2], 10) !== 1 ? ` start="${parseInt(m[2], 10)}"` : '';
        out.push(`<${tag}${start}${dir(items.flat().join(' '))}>${items.map(it => `<li>${inline(it[0])}${it.length > 1 ? md(it.slice(1).join('\n')) : ''}</li>`).join('')}</${tag}>`);
      } else {
        const p = [line];
        i++;
        while (i < lines.length && lines[i].trim() && !blockStart(lines[i]) && !(lines[i].includes('|') && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || ''))) p.push(lines[i++]);
        out.push(`<p${dir(p.join(' '))}>${p.map(inline).join('<br>')}</p>`);
      }
    }
    return out.list;
  }

  /* A reply that is still growing. Blocks that nothing later can change are left behind, so each call reads only the end.
     `from` is the index of the first block in `list`. */
  function mdFeed(s, raw) {
    if (s.head === undefined || !raw.startsWith(s.head)) { s.head = ''; s.kept = 0; }
    const src = raw.slice(s.head.length), list = blocks(src), from = s.kept;
    if (!src.includes('\r')) {
      const lines = src.split('\n');
      let n = 0;
      /* a block is settled once the two lines after it are complete: a table needs both to show itself */
      while (n < list.length && list[n].end <= lines.length - 3) n++;
      if (n) { s.head += lines.slice(0, list[n - 1].end).join('\n') + '\n'; s.kept += n; }
    }
    return { from, list: list.map(b => b.html) };
  }

  /* Draw a growing reply, touching only the blocks that changed. */
  function mdPaint(el, raw) {
    const s = el.feed || (el.feed = { html: [] });
    const { from, list } = mdFeed(s, raw);
    list.forEach((html, j) => {
      const k = from + j, old = el.children[k];
      if (old && s.html[k] === html) return;
      const t = document.createElement('template');
      t.innerHTML = html;
      const next = t.content.firstElementChild;
      if (!old) el.appendChild(next);
      else if (old.tagName !== next.tagName || old.className !== next.className) old.replaceWith(next);
      else {
        for (const a of ['dir', 'start']) next.hasAttribute(a) ? old.setAttribute(a, next.getAttribute(a)) : old.removeAttribute(a);
        /* a code block keeps its frame, and with it the place it is scrolled to */
        if (old.className === 'code') ['.code-head span', 'code'].forEach(q => old.querySelector(q).replaceChildren(...next.querySelector(q).childNodes));
        else old.replaceChildren(...next.childNodes);
      }
      s.html[k] = html;
    });
    s.html.length = from + list.length;
    while (el.children.length > s.html.length) el.lastElementChild.remove();
  }

  document.addEventListener('click', e => {
    const b = e.target.closest('[data-copy-code]');
    if (b) N.copy(b.closest('.code').querySelector('pre').textContent);
    const f = e.target.closest('[data-open-file]');
    if (f) { e.preventDefault(); N.emit('open-file', f.dataset.openFile); }
  });

  /* highlighted code cut into lines; a comment or string that runs over a line end keeps its colour */
  function codeLines(code, lang) {
    let open = '';
    return highlight(code, lang).split('\n').map(l => {
      const line = open + l;
      const last = line.lastIndexOf('<span class="');
      open = last > line.lastIndexOf('</span>') ? line.slice(last, line.indexOf('>', last) + 1) : '';
      return open ? line + '</span>' : line;
    });
  }

  Object.assign(N, { md, mdFeed, mdPaint, dirOf, codeBlock, codeLines });
})();
