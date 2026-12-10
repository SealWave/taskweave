const test = require('node:test');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('url');
const { isTrustedStartupError } = require('./startup-trust');

const errorPath = require('path').resolve(__dirname, 'error.html');
function sender(url) {
  const frame = { url };
  const window = { isDestroyed: () => false, webContents: { mainFrame: frame } };
  return { window, event: { sender: window.webContents, senderFrame: frame } };
}

test('bundled main-frame error page can retry with an error-message query', () => {
  const { window, event } = sender(pathToFileURL(errorPath).href + '?msg=backend%20timeout');
  assert.equal(isTrustedStartupError(event, window, errorPath), true);
});

test('other pages, windows, child frames, missing frames and destroyed windows cannot retry', () => {
  for (const url of ['https://example.com/error.html', 'file:///tmp/error.html',
    pathToFileURL(errorPath).href + '.untrusted', 'not a URL']) {
    const { window, event } = sender(url);
    assert.equal(isTrustedStartupError(event, window, errorPath), false);
  }
  const { window, event } = sender(pathToFileURL(errorPath).href);
  assert.equal(isTrustedStartupError({ ...event, sender: {} }, window, errorPath), false);
  assert.equal(isTrustedStartupError({ ...event, senderFrame: { url: event.senderFrame.url } }, window, errorPath), false);
  assert.equal(isTrustedStartupError({ ...event, senderFrame: null }, window, errorPath), false);
  assert.equal(isTrustedStartupError(event, null, errorPath), false);
  window.isDestroyed = () => true;
  assert.equal(isTrustedStartupError(event, window, errorPath), false);
});
