#!/usr/bin/env node
'use strict';

// Run with: node --test scripts/test-launcher.js (Node.js 18+, no npm packages).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const launcherPath = path.resolve(__dirname, '..', 'templates', 'ui', 'launcher.js');
const launcher = new vm.Script(fs.readFileSync(launcherPath, 'utf8'), {
  filename: launcherPath,
});
const initialMessage = '正在打开控制台…';
const defaultSettings = Object.freeze({
  RUSTFS_CONSOLE_PORT: 9001,
  RUSTFS_CONSOLE_PROTOCOL: 'http',
});

// The real launcher runs unchanged. Loading its appended settings script is
// controlled explicitly so success, invalid settings, and network errors can
// be tested without a browser, a NAS, or a network request.
function openLauncher({
  hostname = 'nas.example.test',
  dsmProtocol = 'https:',
  now = 1700000000123,
} = {}) {
  const message = { textContent: initialMessage };
  const link = { href: '', hidden: true };
  const scripts = [];
  const redirects = [];
  const redirectStates = [];
  const window = {
    location: {
      hostname,
      protocol: dsmProtocol,
      replace(destination) {
        redirects.push(destination);
        // A blocked navigation must leave the manual link ready to use.
        redirectStates.push({
          href: link.href,
          hidden: link.hidden,
          message: message.textContent,
        });
      },
    },
  };
  const document = {
    getElementById(id) {
      if (id === 'message') return message;
      if (id === 'console-link') return link;
      assert.fail(`Unexpected element lookup: ${id}`);
    },
    createElement(tag) {
      assert.equal(tag, 'script');
      return { src: '', onload: null, onerror: null };
    },
    head: {
      appendChild(script) {
        scripts.push(script);
        return script;
      },
    },
  };
  class FixedDate extends Date {
    static now() {
      return now;
    }
  }
  const context = vm.createContext({ window, document, Date: FixedDate });
  launcher.runInContext(context, { timeout: 1000 });
  assert.equal(scripts.length, 1, 'append exactly one settings script');
  const settingsScript = scripts[0];
  assert.equal(typeof settingsScript.onload, 'function');
  assert.equal(typeof settingsScript.onerror, 'function');

  return {
    message,
    link,
    redirects,
    redirectStates,
    settingsScript,
    loadSettings(settings = defaultSettings) {
      Object.assign(window, settings);
      settingsScript.onload();
    },
    failSettings() {
      settingsScript.onerror(new Error('settings request failed'));
    },
  };
}

function assertDestination(app, expected) {
  assert.deepEqual(app.redirects, [expected]);
  assert.equal(app.link.href, expected);
  assert.equal(app.link.hidden, false);
  assert.notEqual(app.message.textContent, initialMessage);
}

function assertError(app) {
  assert.deepEqual(app.redirects, [], 'invalid settings must not navigate');
  assert.equal(app.link.href, '', 'do not expose an invalid destination');
  assert.equal(app.link.hidden, true);
  assert.notEqual(app.message.textContent, initialMessage);
  assert.match(app.message.textContent, /无效|错误|无法|失败/, 'show an error state');
}

for (const dsmProtocol of ['http:', 'https:']) {
  test(`${dsmProtocol} DSM page does not change the default HTTP destination`, () => {
    const app = openLauncher({ dsmProtocol });
    app.loadSettings();
    assertDestination(app, 'http://nas.example.test:9001/rustfs/console/');
  });
}

for (const [label, hostname, expectedHost] of [
  ['DNS', 'rustfs.example.test', 'rustfs.example.test'],
  ['IPv4', '192.0.2.42', '192.0.2.42'],
  ['unbracketed IPv6', '2001:db8::42', '[2001:db8::42]'],
  ['bracketed IPv6', '[2001:db8::42]', '[2001:db8::42]'],
  ['unbracketed IPv6 loopback', '::1', '[::1]'],
  ['bracketed IPv6 loopback', '[::1]', '[::1]'],
]) {
  test(`${label} hostname produces a correctly bracketed destination`, () => {
    const app = openLauncher({ hostname });
    app.loadSettings();
    assertDestination(app, `http://${expectedHost}:9001/rustfs/console/`);
  });
}

for (const port of [1, 19001, 65535]) {
  test(`numeric custom port ${port} is accepted`, () => {
    const app = openLauncher();
    app.loadSettings({ ...defaultSettings, RUSTFS_CONSOLE_PORT: port });
    assertDestination(app, `http://nas.example.test:${port}/rustfs/console/`);
  });
}

for (const dsmProtocol of ['http:', 'https:']) {
  test(`TLS settings select HTTPS independently of ${dsmProtocol} DSM`, () => {
    const app = openLauncher({ dsmProtocol, hostname: '[2001:db8::42]' });
    app.loadSettings({
      RUSTFS_CONSOLE_PORT: 19443,
      RUSTFS_CONSOLE_PROTOCOL: 'https',
    });
    assertDestination(app, 'https://[2001:db8::42]:19443/rustfs/console/');
  });
}

test('TLS hostname override takes precedence over the DSM IP address', () => {
  const app = openLauncher({ hostname: '192.0.2.42' });
  app.loadSettings({
    RUSTFS_CONSOLE_PORT: 30901,
    RUSTFS_CONSOLE_PROTOCOL: 'https',
    RUSTFS_CONSOLE_HOST: 'rustfs.example.test',
  });
  assertDestination(app, 'https://rustfs.example.test:30901/rustfs/console/');
});

for (const [label, port] of [
  ['zero', 0],
  ['out-of-range 65536', 65536],
  ['negative', -1],
  ['NaN', NaN],
  ['infinite', Infinity],
  ['fractional', 9001.5],
  ['numeric string', '9001'],
  ['malicious string', '9001/rustfs/console/?redirect=evil'],
  ['empty string', ''],
  ['undefined', undefined],
  ['null', null],
  ['boolean', true],
]) {
  test(`${label} port is rejected without navigation or a manual link`, () => {
    const app = openLauncher();
    app.loadSettings({ ...defaultSettings, RUSTFS_CONSOLE_PORT: port });
    assertError(app);
  });
}

test('missing port is rejected', () => {
  const app = openLauncher();
  app.loadSettings({ RUSTFS_CONSOLE_PROTOCOL: 'http' });
  assertError(app);
});

for (const [label, protocol] of [
  ['javascript scheme', 'javascript'],
  ['javascript payload', 'javascript:alert(1)'],
  ['data scheme', 'data:text/html,<script>alert(1)</script>'],
  ['FTP scheme', 'ftp'],
  ['injected authority', 'https://evil.example.test'],
  ['protocol-relative authority', '//evil.example.test'],
  ['colon suffix', 'https:'],
  ['uppercase', 'HTTPS'],
  ['leading whitespace', ' https'],
  ['trailing whitespace', 'https '],
  ['empty string', ''],
  ['undefined', undefined],
  ['null', null],
  ['number', 443],
]) {
  test(`${label} protocol is rejected without navigation or a manual link`, () => {
    const app = openLauncher();
    app.loadSettings({ ...defaultSettings, RUSTFS_CONSOLE_PROTOCOL: protocol });
    assertError(app);
  });
}

test('missing protocol is rejected rather than inferred from DSM', () => {
  const app = openLauncher({ dsmProtocol: 'https:' });
  app.loadSettings({ RUSTFS_CONSOLE_PORT: 9001 });
  assertError(app);
});

test('settings loading failure displays an error without redirecting', () => {
  const app = openLauncher();
  app.failSettings();
  assertError(app);
});

test('settings requests have a timestamp cache-busting query and wait for loading', () => {
  const first = openLauncher({ now: 1700000000123 });
  const second = openLauncher({ now: 1700000000124 });
  assert.equal(first.settingsScript.src, 'console-settings.js?t=1700000000123');
  assert.equal(second.settingsScript.src, 'console-settings.js?t=1700000000124');
  assert.notEqual(first.settingsScript.src, second.settingsScript.src);
  for (const app of [first, second]) {
    assert.deepEqual(app.redirects, []);
    assert.equal(app.link.hidden, true);
    assert.equal(app.message.textContent, initialMessage);
  }
});

test('manual link fallback is usable before automatic navigation is attempted', () => {
  const app = openLauncher();
  app.loadSettings();
  const destination = 'http://nas.example.test:9001/rustfs/console/';
  assertDestination(app, destination);
  assert.deepEqual(app.redirectStates, [{
    href: destination,
    hidden: false,
    message: app.message.textContent,
  }]);
  assert.match(app.message.textContent, /链接/);
});
