const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const Module = require("node:module");
const path = require("node:path");

const mainSource = fs.readFileSync(path.join(__dirname, "..", "src", "main.cjs"), "utf8");
const preloadPath = path.join(__dirname, "..", "src", "preload.cjs");

function loadPreloadWithMockElectron({ invokeImpl, getPathImpl }) {
  const exposed = {};
  const sentLogs = [];
  const mockElectron = {
    contextBridge: {
      exposeInMainWorld(name, api) {
        exposed[name] = api;
      },
    },
    ipcRenderer: {
      send(channel, payload) {
        sentLogs.push({ channel, payload });
      },
      invoke: invokeImpl || (async () => ({ canceled: false, filePaths: [] })),
      on() {},
      removeListener() {},
    },
    webUtils: {
      getPathForFile: getPathImpl || (() => ""),
    },
  };

  const originalLoad = Module._load;
  delete require.cache[preloadPath];
  Module._load = function patchedLoad(request, parent, isMain) {
    if (request === "electron") return mockElectron;
    return originalLoad.call(this, request, parent, isMain);
  };
  try {
    require(preloadPath);
  } finally {
    Module._load = originalLoad;
    delete require.cache[preloadPath];
  }
  return { api: exposed.wechatDesktop, sentLogs };
}

test("main.cjs registers dialog:chooseFiles with multiSelections, filter normalization, and safe fallback", () => {
  const start = mainSource.indexOf('ipcMain.handle("dialog:chooseFiles"');
  assert.notEqual(start, -1, "dialog:chooseFiles handler must be registered in main.cjs");
  const end = mainSource.indexOf("async function ensureBackendReadyWithFallback", start);
  assert.notEqual(end, -1);

  const handlerSource = mainSource.slice(start, end);
  assert.match(handlerSource, /properties:\s*\["openFile",\s*"multiSelections"\]/);
  assert.match(handlerSource, /replace\(\/\^\\\.\+\/,\s*""\)/);
  assert.match(handlerSource, /canceled:\s*!!result\?\.canceled/);
  assert.match(handlerSource, /filePaths:\s*Array\.isArray\(result\?\.filePaths\)/);
  assert.match(handlerSource, /dialog:chooseFiles failed/);
  assert.match(handlerSource, /canceled:\s*true/);
});

test("preload exposes chooseFiles invoking dialog:chooseFiles IPC", async () => {
  const calls = [];
  const { api } = loadPreloadWithMockElectron({
    invokeImpl: async (channel, payload) => {
      calls.push({ channel, payload });
      return { canceled: false, filePaths: ["C:\\tmp\\demo.png", "C:\\tmp\\spec.pdf"] };
    },
  });

  assert.equal(typeof api.chooseFiles, "function");
  const opts = { title: "选择附件", filters: [{ name: "图片", extensions: ["png"] }] };
  const res = await api.chooseFiles(opts);

  assert.deepEqual(res, {
    canceled: false,
    filePaths: ["C:\\tmp\\demo.png", "C:\\tmp\\spec.pdf"],
  });
  assert.deepEqual(calls, [{ channel: "dialog:chooseFiles", payload: opts }]);
});

test("preload exposes getPathForFile via webUtils and handles missing or throwing inputs safely", () => {
  const fakeFile = { name: "poster.jpg" };
  const { api } = loadPreloadWithMockElectron({
    getPathImpl: (f) => {
      if (f === fakeFile) return "E:\\assets\\poster.jpg";
      if (f && f.shouldThrow) throw new Error("boom");
      return "";
    },
  });

  assert.equal(typeof api.getPathForFile, "function");
  assert.equal(api.getPathForFile(fakeFile), "E:\\assets\\poster.jpg");
  assert.equal(api.getPathForFile(null), "");
  assert.equal(api.getPathForFile({ shouldThrow: true }), "");
});

test("main.cjs imports clipboard and registers clipboard:saveImageToTemp writing PNG to os.tmpdir", () => {
  const importBlock = mainSource.slice(0, mainSource.indexOf('require("electron")') + 20);
  assert.match(importBlock, /\bclipboard\b/, "main.cjs must import clipboard from electron");

  const start = mainSource.indexOf('ipcMain.handle("clipboard:saveImageToTemp"');
  assert.notEqual(start, -1, "clipboard:saveImageToTemp handler must be registered in main.cjs");
  const end = mainSource.indexOf("async function ensureBackendReadyWithFallback", start);
  assert.notEqual(end, -1);

  const handlerSource = mainSource.slice(start, end);
  assert.match(handlerSource, /clipboard\.readImage\(\)/);
  assert.match(handlerSource, /img\.isEmpty\(\)/);
  assert.match(handlerSource, /img\.toPNG\(\)/);
  assert.match(handlerSource, /os\.tmpdir\(\)/);
  assert.match(handlerSource, /wda_clip_/);
  assert.match(handlerSource, /fs\.writeFileSync\(/);
  assert.match(handlerSource, /clipboard:saveImageToTemp failed/);
});

test("preload exposes saveClipboardImageToTemp invoking clipboard:saveImageToTemp IPC", async () => {
  const calls = [];
  const { api } = loadPreloadWithMockElectron({
    invokeImpl: async (channel, payload) => {
      calls.push({ channel, payload });
      return { ok: true, path: "C:\\Temp\\wda_clip_123456_abcd1234.png" };
    },
  });

  assert.equal(typeof api.saveClipboardImageToTemp, "function");
  const res = await api.saveClipboardImageToTemp();

  assert.deepEqual(res, {
    ok: true,
    path: "C:\\Temp\\wda_clip_123456_abcd1234.png",
  });
  assert.deepEqual(calls, [{ channel: "clipboard:saveImageToTemp", payload: undefined }]);
});
