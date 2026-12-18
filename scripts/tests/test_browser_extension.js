"use strict";

const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const source = fs.readFileSync(
  path.join(__dirname, "../../integrations/browser-extension/background.js"),
  "utf8"
);

let messageListener;
let nativeCallback;
let tabCallback;
let nativeCalls = 0;
let notifications = [];
let lastError = null;
let activeTab = { url: "https://example.test/page", title: "Example" };

const chrome = {
  runtime: {
    lastError: null,
    onInstalled: { addListener() {} },
    onMessage: { addListener(fn) { messageListener = fn; } },
    sendNativeMessage(_host, _payload, callback) {
      nativeCalls += 1;
      nativeCallback = callback;
    }
  },
  notifications: {
    create(_id, options) { notifications.push(options); }
  },
  contextMenus: {
    create() {},
    onClicked: { addListener() {} }
  },
  action: { onClicked: { addListener() {} } },
  tabs: {
    query(_query, callback) {
      tabCallback = callback;
      callback(activeTab ? [activeTab] : []);
    }
  }
};
const context = { chrome, console };
vm.runInNewContext(source, context, { filename: "background.js" });

function requestTab(expectPending = true) {
  const replies = [];
  const keepOpen = messageListener({ type: "sendTab" }, {}, value => replies.push(value));
  assert.strictEqual(keepOpen, true);
  if (expectPending) {
    assert.strictEqual(replies.length, 0, "message must stay pending until native host responds");
  }
  return replies;
}

let replies = requestTab();
assert.strictEqual(nativeCalls, 1);
nativeCallback({ ok: true, accepted: true });
assert.strictEqual(replies[0].ok, true);
assert.strictEqual(Object.keys(replies[0]).length, 1);

replies = requestTab();
nativeCallback({ ok: false, accepted: false, error: "phone declined" });
assert.strictEqual(replies[0].ok, false);
assert.strictEqual(replies[0].error, "phone declined");
assert.match(notifications[notifications.length - 1].message, /Not sent/);

replies = requestTab();
chrome.runtime.lastError = { message: "native host disconnected" };
nativeCallback(undefined);
chrome.runtime.lastError = null;
assert.strictEqual(replies[0].ok, false);
assert.match(replies[0].error, /native host disconnected/);

const previousCalls = nativeCalls;
activeTab = { url: "file:///etc/passwd", title: "Local file" };
replies = requestTab(false);
assert.strictEqual(nativeCalls, previousCalls, "non-http URL must not reach native host");
assert.strictEqual(replies[0].ok, false);

activeTab = null;
const noTabReplies = [];
messageListener({ type: "sendTab" }, {}, value => noTabReplies.push(value));
assert.strictEqual(noTabReplies[0].ok, false);

console.log("ok: popup message waits for native host; accepted, declined, disconnected and invalid-tab cases");
