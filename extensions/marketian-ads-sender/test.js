// node test.js: checks the parts that need no browser.
const assert = require('assert');
const { toCsv, tidyTable, whatIsMissing, sendCsv } = require('./lib.js');

// CSV text: commas, quotes and line breaks inside a cell survive.
assert.strictEqual(
  toCsv([['Day', 'Campaign', 'Impr.'], ['2026-11-19', 'SSG|Lighting|nov\'25|4200007460|2,00,000|72,80,000', '1,234'], ['2026-11-20', 'He said "hi"\nthere', 5]]),
  'Day,Campaign,Impr.\n2026-11-19,"SSG|Lighting|nov\'25|4200007460|2,00,000|72,80,000","1,234"\n2026-11-20,"He said ""hi"" there",5\n');
assert.strictEqual(toCsv([[null, undefined, '']]), ',,\n');

// A table off a page: toolbar rows above the headings, blanks and repeats go.
const page = [
  ['', ''], ['Filters', 'Columns'], ['Day', 'Campaign', 'Impr.', 'Clicks'],
  ['19 Nov 2026', ' SSG  Fan Sale ', '1,000', '40'], ['19 Nov 2026', 'SSG Fan Sale', '1,000', '40'], ['', '', '', ''],
  ['20 Nov 2026', 'SSG Fan Sale', '500', '10'],
];
const tidy = tidyTable(page);
assert.deepStrictEqual(tidy[0], ['Day', 'Campaign', 'Impr.', 'Clicks']);
assert.strictEqual(tidy.length, 3);
assert.strictEqual(whatIsMissing(tidy), '');

assert.match(whatIsMissing([]), /No table/);
assert.match(whatIsMissing([['Campaign', 'Clicks'], ['A', '1']]), /Day column/);
assert.match(whatIsMissing([['Day', 'Clicks'], ['2026-11-19', '1']]), /Campaign column/);
assert.match(whatIsMissing([['Day', 'Campaign'], ['2026-11-19', 'A']]), /none of/);
assert.strictEqual(whatIsMissing([['Reporting starts', 'Campaign name', 'Amount spent (BDT)'], ['2026-11-19', 'A', '5']]), '');

// Posting: what the person is told for each kind of answer.
(async () => {
  const account = { address: 'https://admin.marketian.net/ingest/csv/', key: 'gads_x' };
  const answers = {
    200: { ok: true, rows: 2, left_out: 1, errors: ['Row 4: we couldn\'t read the date'], day_from: '2026-11-19', day_to: '2026-11-20' },
    401: { ok: false },
    400: { ok: false, error: 'This file has no day column.' },
  };
  for (const status of [200, 401, 400]) {
    global.fetch = async (address, options) => {
      assert.strictEqual(address, account.address);
      assert.strictEqual(options.headers.Authorization, 'Bearer gads_x');
      return { status, ok: status === 200, json: async () => answers[status] };
    };
    const result = await sendCsv(account, 'x');
    if (status === 200) assert.match(result.message, /2 rows stored for 2026-11-19 to 2026-11-20\. 1 rows were left out: Row 4/);
    if (status === 401) assert.match(result.message, /key was not accepted/);
    if (status === 400) assert.strictEqual(result.message, 'This file has no day column.');
  }
  global.fetch = async () => { throw new Error('offline'); };
  assert.match((await sendCsv(account, 'x')).message, /could not be reached: offline/);
  console.log('extension tests passed');
})();
