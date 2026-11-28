// The popup: pick an ad account, then send the table on the page or a report file.
// Accounts (name, platform, address, ad account id, key) are kept in this browser only.
const $ = (id) => document.getElementById(id);
let accounts = [];

function say(message, kind) {
  const box = $('status');
  box.textContent = message;
  box.className = kind || '';
  box.style.display = 'block';
}

function busy(on) {
  $('send-page').disabled = $('send-file').disabled = on;
}

function draw() {
  $('account').innerHTML = '';
  $('accounts').innerHTML = '';
  accounts.forEach((account, index) => {
    const option = document.createElement('option');
    option.value = index;
    option.textContent = account.label + ' (' + account.accountId + ')';
    $('account').appendChild(option);

    const line = document.createElement('li');
    line.textContent = account.label + ' · ' + account.accountId + ' ';
    const remove = document.createElement('a');
    remove.textContent = 'remove';
    remove.onclick = async () => { accounts.splice(index, 1); await chrome.storage.local.set({ accounts }); draw(); };
    line.appendChild(remove);
    $('accounts').appendChild(line);
  });
  const none = accounts.length === 0;
  busy(none);
  if (none) say('Add an ad account under Settings first.');
}

function chosen() {
  return accounts[Number($('account').value)];
}

async function send(text) {
  const result = await sendCsv(chosen(), text);
  say(result.message, result.ok ? 'ok' : 'bad');
}

$('toggle').onclick = () => {
  const settings = $('settings').hidden;
  $('settings').hidden = !settings;
  $('send').hidden = settings;
  $('toggle').textContent = settings ? 'Back' : 'Settings';
};

$('add').onclick = async () => {
  const account = {
    label: $('label').value.trim(), platform: $('platform').value, address: $('address').value.trim(),
    accountId: $('account-id').value.trim(), key: $('key').value.trim(),
  };
  if (!account.label || !account.accountId || !account.key || !/^https?:\/\//.test(account.address)) {
    alert('Fill in the name, the address, the ad account ID and the key.');
    return;
  }
  accounts.push(account);
  await chrome.storage.local.set({ accounts });
  $('label').value = $('account-id').value = $('key').value = '';
  draw();
  $('toggle').click();
  say('Saved. Open the report in the ad platform and press “Send the table on this page”.', 'ok');
};

$('send-file').onclick = () => $('file').click();
$('file').onchange = async () => {
  const file = $('file').files[0];
  if (!file) return;
  busy(true);
  say('Sending ' + file.name + '…');
  // The bytes as they are: the site reads Google's UTF-16 "Excel CSV" too.
  const result = await sendCsv(chosen(), await file.arrayBuffer());
  say(result.message, result.ok ? 'ok' : 'bad');
  $('file').value = '';
  busy(false);
};

$('send-page').onclick = async () => {
  busy(true);
  say('Reading the table on this page… keep the tab open.');
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const [answer] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: readTableOnPage });
    const rows = tidyTable((answer.result && answer.result.rows) || []);
    const missing = (answer.result && answer.result.note) || whatIsMissing(rows);
    if (missing) {
      say(missing, 'bad');
    } else {
      say('Sending ' + (rows.length - 1) + ' rows…');
      await send(toCsv(rows));
    }
  } catch (problem) {
    say('This page could not be read: ' + problem.message, 'bad');
  }
  busy(false);
};

chrome.storage.local.get({ accounts: [] }).then((stored) => { accounts = stored.accounts; draw(); });
