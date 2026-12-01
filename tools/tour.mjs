// 通用截图：按顺序点一串选择器，然后截图
// 用法：node tools/tour.mjs <url> <out.png> "<sel1,sel2,...>"
const [, , url, out, sels] = process.argv;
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
const click = (sel) => send("Runtime.evaluate", {
  expression: `(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return 'no:${sel}'; e.click(); return 'ok'; })()`,
  returnByValue: true,
}).then((r) => r.result?.result?.value);

await send("Page.enable");
await send("Page.navigate", { url });
await sleep(4000);
for (const sel of (sels || "").split(",").filter(Boolean)) {
  console.log("click", sel, "→", await click(sel));
  await sleep(2800);
}
const shot = await send("Page.captureScreenshot", { format: "png" });
const fs = await import("node:fs");
fs.writeFileSync(out, Buffer.from(shot.result.data, "base64"));
console.log("saved", out);
process.exit(0);
