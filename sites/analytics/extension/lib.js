// What the popup and the tests share: turning a table into CSV text and posting it.
// No Chrome API in this file, so it also runs under Node (test.js).

// Rows of cells → CSV text. A cell with a comma, a quote or a line break is quoted.
function toCsv(rows) {
  return rows
    .map((cells) => cells.map((cell) => {
      const text = String(cell === null || cell === undefined ? '' : cell).replace(/\r?\n/g, ' ').trim();
      return /[",\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    }).join(','))
    .join('\n') + '\n';
}

// A table read from a page, tidied for the site's reader: empty and repeated rows go, and the
// heading row is the first one that names a campaign.
function tidyTable(rows) {
  const seen = new Set();
  const kept = [];
  for (const cells of rows) {
    const clean = cells.map((cell) => String(cell || '').replace(/\s+/g, ' ').trim());
    if (!clean.some(Boolean)) continue;
    const key = clean.join('\u0001');
    if (seen.has(key)) continue;
    seen.add(key);
    kept.push(clean);
  }
  const head = kept.findIndex((cells) => cells.some((cell) => /^campaign( name)?$/i.test(cell)));
  return head > 0 ? kept.slice(head) : kept;
}

// What is missing before this table can be sent, as a sentence for the person, or ''.
function whatIsMissing(rows) {
  if (rows.length < 2) return 'No table with rows was found on this page.';
  const head = rows[0].map((cell) => cell.toLowerCase());
  const has = (...names) => names.some((name) => head.includes(name));
  if (!has('campaign', 'campaign name')) return 'The table has no Campaign column.';
  if (!has('day', 'reporting starts')) {
    return 'The table has no Day column. In Google Ads: Segment → Time → Day. In Meta Ads Manager: Breakdown → Time → Day.';
  }
  if (!has('impr.', 'impressions', 'clicks', 'link clicks', 'cost') && !head.some((cell) => cell.startsWith('amount spent'))) {
    return 'The table has none of: impressions, clicks, cost.';
  }
  return '';
}

// Posts CSV text to the site. Answers {ok, status, message, data}.
async function sendCsv(account, text) {
  let response;
  try {
    response = await fetch(account.address, {
      method: 'POST',
      headers: { 'Content-Type': 'text/csv', Authorization: 'Bearer ' + account.key },
      body: text,
    });
  } catch (problem) {
    return { ok: false, status: 0, message: 'The site could not be reached: ' + problem.message };
  }
  let data = {};
  try { data = await response.json(); } catch (notJson) { /* an answer without JSON */ }
  if (response.status === 401) return { ok: false, status: 401, message: 'The key was not accepted. Check the key of this account in Settings.' };
  if (!response.ok) return { ok: false, status: response.status, message: data.error || 'The site answered ' + response.status + '.', data };
  let message = data.rows + ' rows stored for ' + data.day_from + ' to ' + data.day_to + '.';
  if (data.left_out) message += ' ' + data.left_out + ' rows were left out: ' + (data.errors || [])[0];
  return { ok: true, status: 200, message, data };
}

if (typeof module !== 'undefined') module.exports = { toCsv, tidyTable, whatIsMissing, sendCsv };
