const { pathToFileURL } = require('url');

// Only the bundled error page in our window's main frame may request recovery.
// This exception is for startup retry, never for desktop capability handlers.
function isTrustedStartupError(event, window, errorPath) {
  if (!window || window.isDestroyed() || event.sender !== window.webContents) return false;
  const frame = event.senderFrame;
  if (!frame || frame !== window.webContents.mainFrame) return false;
  try {
    const url = new URL(frame.url);
    url.search = '';
    url.hash = '';
    return url.href === pathToFileURL(errorPath).href;
  } catch {
    return false;
  }
}

module.exports = { isTrustedStartupError };
