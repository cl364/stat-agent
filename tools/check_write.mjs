// 检查“写入目标表”对话框：点开前后各看一次状态，并截图
const [, , url, out] = process.argv;
const port = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const page = list.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => { ws.onopen = r; });

let id = 0;
const pending = new Map();
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
};
const send = (method, params = {}) => new Promise((res) => {
  const mid = ++id;
  pending.set(mid, res);
  ws.send(JSON.stringify({ id: mid, method, params }));
});
const ev = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) return "ERR: " + r.result.exceptionDetails.text;
  return r.result?.result?.value;
};

await send("Page.enable");
await send("Page.navigate", { url });
await sleep(4000);

const probe = `JSON.stringify({
  viewer: document.getElementById('viewer').hidden,
  write: document.getElementById('writePop').hidden,
  mode: S.mode,
  rowSel: S.rowSel ? S.rowSel.size : null,
  tables: (S.snap && S.snap.tables || []).length
})`;
console.log("点前:", await ev(probe));

console.log("点击:", await ev(`(() => { const b = document.getElementById('btnWrite'); if (!b) return 'no-btn'; b.click(); return 'ok'; })()`));
await sleep(2000);
console.log("点后:", await ev(probe));
console.log("工作表下拉:", await ev(`JSON.stringify([...document.querySelectorAll('#wpSheetSel option')].map(o => o.textContent))`));

const shot = await send("Page.captureScreenshot", { format: "png" });
const fs = await import("node:fs");
fs.writeFileSync(out, Buffer.from(shot.result.data, "base64"));
console.log("saved", out);
process.exit(0);
