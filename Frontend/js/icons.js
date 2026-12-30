/* 24×24 thin outline icons, drawn as strokes, and the coloured marks for file types. */
window.N = window.N || {};
(() => {
  const P = {
    plus: 'M12 5v14M5 12h14',
    chevDown: 'M8 10l4 4 4-4',
    chevRight: 'M10 8l4 4-4 4',
    sidebar: 'M6 4h12a3 3 0 013 3v10a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3zM9 4v16',
    panel: 'M6 4h12a3 3 0 013 3v10a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3zM15 4v16',
    back: 'M20 12H4M10 6l-6 6 6 6',
    forward: 'M4 12h16M14 6l6 6-6 6',
    down: 'M12 4v16M6 14l6 6 6-6',
    search: 'M10.5 4a6.5 6.5 0 110 13 6.5 6.5 0 010-13zM15.3 15.300L20.5 20.5',
    clock: 'M12 3a9 9 0 110 18 9 9 0 010-18zM12 7.500V12l3.2 2',
    plugins: 'M5 7h4V5.800a2 2 0 014 0V7h4a1.5 1.5 0 011.5 1.500V12h.8a2 2 0 010 4h-.8v3.500A1.5 1.5 0 0117 21h-3.600v-.8a2 2 0 00-4 0v.8H5a1.5 1.5 0 01-1.5-1.500V16h.8a2 2 0 000-4h-.8V8.500A1.5 1.5 0 015 7z',
    gear: 'M12 9a3 3 0 110 6 3 3 0 010-6zM10.2 3.500h3.600l.6 2.5 1.9 1.1 2.5-.7 1.8 3.100L18.8 11.300v1.400l1.8 1.8-1.8 3.1-2.5-.7-1.9 1.1-.6 2.500h-3.600l-.6-2.5-1.9-1.1-2.5.7-1.8-3.1 1.8-1.800v-1.400L3.4 9.500l1.8-3.1 2.5.7L9.6 6z',
    folder: 'M3.5 7.500a2 2 0 012-2h3.900l2.1 2.300h7a2 2 0 012 2v7.700a2 2 0 01-2 2h-13a2 2 0 01-2-2z',
    monitor: 'M5 5h14a1.5 1.5 0 011.5 1.500v8.500a1.5 1.5 0 01-1.500 1.500H5a1.5 1.5 0 01-1.500-1.500V6.500A1.5 1.5 0 015 5zM8 19.500h8',
    cloud: 'M7.500 18.500a4 4 0 01-.500-7.970 5.200 5.200 0 0110-1.030 4.500 4.500 0 01.500 9z',
    folderPlus: 'M12 19.500H5.500a2 2 0 01-2-2v-10a2 2 0 012-2h3.900l2.1 2.300h7a2 2 0 012 2V12M18 15v6M15 18h6',
    folderOpen: 'M3.5 17.500v-10a2 2 0 012-2h3.900l2.1 2.300h6a2 2 0 012 2v1.200M3.5 17.500l2.3-5.300a2 2 0 011.8-1.200h12.100a1.2 1.2 0 011.1 1.700l-2.3 5.600a2 2 0 01-1.9 1.200H5.500a2 2 0 01-2-2z',
    doc: 'M6.5 3h8L19.5 8v11.500a1.5 1.5 0 01-1.5 1.500H6.500A1.5 1.5 0 015 19.500v-15A1.5 1.5 0 016.5 3zM8.5 9.500h5M8.5 13h7M8.5 16.500h7',
    file: 'M6.5 3h7.500l5 5v11.500a1.5 1.5 0 01-1.5 1.500h-11A1.5 1.5 0 015 19.500v-15A1.5 1.5 0 016.5 3zM14 3v5h5',
    mic: 'M12 3a3 3 0 013 3v5a3 3 0 01-6 0V6a3 3 0 013-3zM5.5 11a6.5 6.5 0 0013 0M12 17.500V21',
    send: 'M4.5 12h15M13 5.500l6.5 6.5-6.5 6.5',
    shield: 'M12 3l7 2.700V11c0 4.6-2.9 8.3-7 10-4.1-1.7-7-5.4-7-10V5.700zM12 8.500V12M12 15.300v.2',
    spark: 'M12 3.500c.7 5 3.5 7.8 8.5 8.5-5 .7-7.8 3.5-8.5 8.5-.7-5-3.5-7.8-8.5-8.5 5-.7 7.8-3.5 8.5-8.500z',
    copy: 'M9.5 3.500H18A1.5 1.5 0 0119.5 5v11a1.5 1.5 0 01-1.5 1.500H9.500A1.5 1.5 0 018 16V5a1.5 1.5 0 011.5-1.500zM16 17.500V19a1.5 1.5 0 01-1.5 1.500H6A1.5 1.5 0 014.5 19V8A1.5 1.5 0 016 6.500h2',
    fork: 'M13 20.500V4M9.5 7.500L13 4l3.5 3.500M13 15H9a3 3 0 01-3-3v-1M3.5 13L6 10.5 8.5 13',
    up: 'M3.5 10.500H7V20H3.500zM7 11l4.6-7.500a1.8 1.8 0 011.9 2.100L12.7 9.500h5.600a2 2 0 012 2.400l-1.3 6.500a2 2 0 01-2 1.600H7',
    thumbDown: 'M20.5 13.500H17V4h3.500zM17 13l-4.6 7.500a1.8 1.8 0 01-1.9-2.100l.8-3.900H5.700a2 2 0 01-2-2.400L5 5.600A2 2 0 017 4h10',
    close: 'M6 6l12 12M18 6L6 18',
    trash: 'M4 6.500h16M9 6.500V4h6v2.500M6 6.500l.9 13a1.5 1.5 0 001.5 1.400h7.200a1.5 1.5 0 001.5-1.400l.9-13M10 10.500v6M14 10.500v6',
    terminal: 'M4.5 7l5 5-5 5M12.5 17.500h7',
    globe: 'M12 3a9 9 0 110 18 9 9 0 010-18zM3 12h18M12 3c2.7 2.5 4 5.5 4 9s-1.3 6.5-4 9c-2.7-2.5-4-5.5-4-9s1.3-6.5 4-9z',
    review: 'M6.5 3h8L19.5 8v11.500a1.5 1.5 0 01-1.5 1.500H6.500A1.5 1.5 0 015 19.500v-15A1.5 1.5 0 016.5 3zM12.2 8.500v5M9.7 11h5M9.7 16.800h5',
    refresh: 'M19.5 12a7.5 7.5 0 11-2.2-5.300L19.5 9M19.5 4.500V9H15',
    clip: 'M19 11.500l-7.3 7.300a4.6 4.6 0 01-6.5-6.500l7.9-7.900a3 3 0 014.3 4.300l-7.9 7.900a1.5 1.5 0 01-2.1-2.100l7.3-7.3',
    at: 'M12 8.300a3.7 3.7 0 110 7.4 3.7 3.7 0 010-7.400zM15.7 8.300v5a2.3 2.3 0 004.8.200V12a8.5 8.5 0 10-3.5 6.9',
    check: 'M5 12.500l4.5 4.500L19 7.5',
    gauge: 'M5.3 18a8.7 8.7 0 1113.4 0M12 14l3.8-4.800M12 13a1 1 0 110 2 1 1 0 010-2z',
    expand: 'M13.5 4.500h6v6M19.5 4.500l-6.5 6.500M10.5 19.500h-6v-6M4.5 19.500l6.5-6.5',
    edit: 'M4.5 19.500l.9-4L16 4.900a1.7 1.7 0 012.4 0l.7.7a1.7 1.7 0 010 2.400L8.5 18.600zM14 7l3 3',
    chat: 'M6 4.500h12a2.5 2.5 0 012.5 2.500v7.500A2.5 2.5 0 0118 17h-6l-4.5 3.500V17H6a2.5 2.5 0 01-2.5-2.500V7A2.5 2.5 0 016 4.500z',
    tasks: 'M3.5 6.500L5 8l3-3.200M11.5 6.500h9M3.5 16.500L5 18l3-3.200M11.5 16.500h9',
    bell: 'M12 3.500a5.5 5.5 0 015.5 5.500v4.500l1.8 3H4.700l1.8-3V9A5.5 5.5 0 0112 3.500zM10 19.500a2 2 0 004 0',
    user: 'M12 4a4 4 0 110 8 4 4 0 010-8zM4.5 20c.6-3.6 3.6-5.5 7.5-5.500s6.9 1.9 7.5 5.5',
    palette: 'M12 3.500a8.5 8.5 0 100 17c1.5 0 2-1 1.6-2-.6-1.4.3-2.7 1.8-2.700h2a3.1 3.1 0 003.1-3.100c0-5-3.8-9.2-8.5-9.200zM7.7 12.500v.1M9.5 8v.1M14.5 8v.1',
    keyboard: 'M5 6h14a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2zM7 10v.1M10.3 10v.1M13.7 10v.1M17 10v.1M8 14h8',
    chart: 'M4 4v16h16M8.5 16v-4M12.5 16V7.500M16.5 16v-6',
    memory: 'M8 6.500h8A1.5 1.5 0 0117.5 8v8a1.5 1.5 0 01-1.5 1.500H8A1.5 1.5 0 016.5 16V8A1.5 1.5 0 018 6.500zM10 3.500v3M14 3.500v3M10 17.500v3M14 17.500v3M3.5 10h3M3.5 14h3M17.5 10h3M17.5 14h3',
    laptop: 'M6 5h12a1.5 1.5 0 011.5 1.500V15h-15V6.500A1.5 1.5 0 016 5zM2.5 18.500h19',
    external: 'M8 16.500l8.5-8.500M9.5 7.500h7.500V15'
  };
  const DOTS = '<path d="M12 5.500v.1M12 12v.1M12 18.500v.1" stroke-width="2.6"/>';
  N.icon = name => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${name === 'more' ? DOTS : `<path d="${P[name] || P.file}"/>`}</svg>`;
  N.paintIcons = root => (root || document).querySelectorAll('i[data-icon]').forEach(el => {
    if (!el.firstChild) el.innerHTML = N.icon(el.dataset.icon);
  });

  /* ---------- file types: one small coloured mark each ---------- */
  const text = (t, size, extra = '') => `<text x="12" y="${12 + size * .36}" font-size="${size}" text-anchor="middle" ${extra}>${t}</text>`;
  const stroke = d => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>`;
  const SNAKE = 'M12 2.500c-3.6 0-4.5 1.4-4.5 3v2.300h5v1H5.300C3.5 8.8 2.5 10.3 2.5 12.300s1 3.7 2.8 3.700H7v-2.300c0-1.7 1.3-2.9 3-2.900h4.500c1.3 0 2.2-1 2.2-2.200V5.500c0-1.8-1.7-3-4.7-3z';
  const MARKS = {
    py: ['#14b8a6', `<g transform="translate(0 -.3)"><path d="${SNAKE}"/><path d="${SNAKE}" transform="rotate(180 12 12.3)" opacity=".72"/></g>`],
    md: ['#5a9cf0', text('M↓', 12.5, 'font-weight="800"')],
    ps: ['#14b8a6', stroke('M3.5 6.500l6.5 5.5-6.5 5.500M12.5 18.500h8')],
    go: ['#4b9bf5', text('GO', 13, 'font-weight="900" font-style="italic"')],
    rs: ['#e8590c', '<circle cx="12" cy="12" r="8.6" fill="none" stroke="currentColor" stroke-width="2.6" stroke-dasharray="2.2 .8"/>' + text('R', 11, 'font-weight="900"')],
    js: ['#e0b83c', text('JS', 13.5, 'font-weight="800"')],
    ts: ['#4b9bf5', text('TS', 13.5, 'font-weight="800"')],
    jsx: ['#4cc3e8', '<g fill="none" stroke="currentColor" stroke-width="1.5"><ellipse cx="12" cy="12" rx="9.5" ry="3.7"/><ellipse cx="12" cy="12" rx="9.5" ry="3.7" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="9.5" ry="3.7" transform="rotate(120 12 12)"/></g><circle cx="12" cy="12" r="1.7"/>'],
    html: ['#e8703a', stroke('M8.5 6.500L3 12l5.5 5.500M15.5 6.500L21 12l-5.5 5.5')],
    css: ['#5a9cf0', stroke('M9.5 4L7.5 20M16.5 4l-2 16M4 9.200h16.500M3.5 14.800H20')],
    json: ['#e0b83c', stroke('M9 4.500c-2.5 0-3 1-3 3v1.700C6 11 5.2 12 3.7 12c1.5 0 2.3 1 2.3 2.800v1.700c0 2 .5 3 3 3M15 4.500c2.5 0 3 1 3 3v1.700c0 1.8.8 2.8 2.3 2.8-1.5 0-2.3 1-2.3 2.800v1.700c0 2-.5 3-3 3')],
    yml: ['#c06be0', text('Y', 17, 'font-weight="800"')],
    sql: ['#5a9cf0', stroke('M12 3.500c4 0 7 1.2 7 2.800S16 9 12 9 5 7.9 5 6.300s3-2.8 7-2.800zM5 6.300v11.400c0 1.6 3 2.8 7 2.800s7-1.2 7-2.800V6.300M5 12c0 1.6 3 2.8 7 2.800s7-1.2 7-2.8')],
    img: ['#b07be8', stroke('M4 5h16v14H4zM4 16l5-5 4 4 2.5-2.500L20 17')],
    conf: ['#9a9ba4', stroke('M4 7h9M17 7h3M4 17h3M11 17h9M15 4.700v4.600M9 14.700v4.6')],
    doc: ['#6a9fcb', stroke('M6 3h8.500L19 7.500V21H6zM9 10h4M9 13.500h7M9 17h7')]
  };
  const SAME = { pyw: 'py', ipynb: 'py', markdown: 'md', mdx: 'md', ps1: 'ps', psm1: 'ps', sh: 'ps', bash: 'ps', bat: 'ps', cmd: 'ps', mjs: 'js', cjs: 'js', tsx: 'jsx', htm: 'html', xml: 'html', scss: 'css', less: 'css', jsonl: 'json', yaml: 'yml', db: 'sql', png: 'img', jpg: 'img', jpeg: 'img', webp: 'img', gif: 'img', svg: 'img', ico: 'img', toml: 'conf', ini: 'conf', cfg: 'conf', env: 'conf' };
  /* the caller escapes nothing here: only the extension is looked at */
  N.fileIcon = path => {
    const ext = String(path || '').split(/[\\/]/).pop().split('.').pop().toLowerCase().replace(/[#:?].*$/, '');
    const own = (k => (Object.hasOwn(MARKS, k) ? k : ''))(Object.hasOwn(SAME, ext) ? SAME[ext] : ext) || 'doc';
    return `<svg class="fi" viewBox="0 0 24 24" aria-hidden="true" style="color:${MARKS[own][0]}">${MARKS[own][1]}</svg>`;
  };
})();
