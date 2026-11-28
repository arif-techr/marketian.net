// Runs inside the page the person is looking at, once, when they press "Send the table on this
// page". Reads the largest table or grid on the page into rows of cell texts. Ad platforms draw
// only the rows in view, so the table is scrolled to its end and the rows are gathered on the way.
// It reads what is on the screen and nothing else: no clicks, no other pages.
async function readTableOnPage() {
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const text = (node) => (node.innerText || node.textContent || '').replace(/\s+/g, ' ').trim();

  function candidates() {
    return [...document.querySelectorAll('table, [role="grid"], [role="table"], [role="treegrid"]')]
      .filter((node) => node.offsetParent !== null);
  }
  function rowsOf(grid) {
    const rows = [];
    for (const row of grid.querySelectorAll('tr, [role="row"]')) {
      const cells = [...row.querySelectorAll('th, td, [role="columnheader"], [role="gridcell"], [role="cell"], [role="rowheader"]')]
        .filter((cell) => cell.closest('tr, [role="row"]') === row);
      if (cells.length) rows.push(cells.map(text));
    }
    return rows;
  }
  function scroller(node) {
    for (let at = node; at && at !== document.body; at = at.parentElement) {
      if (at.scrollHeight > at.clientHeight + 40 && /(auto|scroll)/.test(getComputedStyle(at).overflowY)) return at;
    }
    return document.scrollingElement;
  }

  const grids = candidates();
  if (!grids.length) return { rows: [], note: 'No table was found on this page.' };
  const grid = grids.sort((a, b) => rowsOf(b).length - rowsOf(a).length)[0];

  const gathered = new Map();
  const gather = () => { for (const cells of rowsOf(grid)) gathered.set(cells.join('\u0001'), cells); };
  const box = scroller(grid);
  const start = box.scrollTop;
  gather();
  let quiet = 0;
  for (let step = 0; step < 400 && quiet < 3 && gathered.size < 20000; step++) {
    const before = gathered.size;
    box.scrollTop += Math.max(200, box.clientHeight * 0.8);
    box.dispatchEvent(new Event('scroll'));  // some pages only redraw when told
    await wait(250);
    gather();
    quiet = gathered.size === before ? quiet + 1 : 0;
  }
  box.scrollTop = start;
  return { rows: [...gathered.values()], note: '' };
}
