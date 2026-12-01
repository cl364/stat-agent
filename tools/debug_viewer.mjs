// 调试：点“看原图”，检查弹窗与 /api/source-image 的真实返回
const port = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const page = list.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => { ws.onopen = r; });

let id = 0;
const pending = new Map();
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
};
const send = (method, params = {}) => new Promise((res) => {
  const mid = ++id;
  pending.set(mid, res);
  ws.send(JSON.stringify({ id: mid, method, params }));
});
const ev = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) return { error: r.result.exceptionDetails.text };
  return r.result?.result?.value;
};

await send("Page.enable");
await send("Page.navigate", { url: "http://127.0.0.1:8777/" });
await sleep(3500);

console.log("文件列表:", await ev(`JSON.stringify([...document.querySelectorAll('.file .nm')].map(e=>e.textContent))`));
console.log("有“看”按钮:", await ev(`document.querySelectorAll('.file .v').length`));

// 直接请求接口，看后端到底返回什么
console.log("接口返回:", await ev(`(async () => {
  const nm = [...document.querySelectorAll('.file .nm')].map(e=>e.textContent).find(n=>n.endsWith('.pdf'));
  if (!nm) return 'no pdf';
  const r = await fetch('/api/source-image?name=' + encodeURIComponent(nm) + '&page=1');
  const ct = r.headers.get('Content-Type');
  const buf = await r.arrayBuffer();
  return JSON.stringify({status: r.status, ct, bytes: buf.byteLength});
})()`));

// 点按钮
console.log("点击结果:", await ev(`(() => {
  const b = document.querySelector('.file .v');
  if (!b) return 'no button';
  b.click();
  return 'clicked';
})()`));
await sleep(1200);
console.log("弹窗状态:", await ev(`JSON.stringify({
  hidden: document.getElementById('viewer').hidden,
  title: document.getElementById('viewerTitle').textContent,
  img: (document.querySelector('#viewerBody img')||{}).src || null,
  w: (document.querySelector('#viewerBody img')||{}).naturalWidth || 0,
})`));
process.exit(0);
