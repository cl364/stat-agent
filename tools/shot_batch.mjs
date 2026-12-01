// 打开批量写入 → 勾掉未匹配的行 → 预演 → 截图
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
const ev = (expression) => send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true })
  .then((r) => r.result?.result?.value);

await send("Page.enable");
await send("Page.navigate", { url });
await sleep(4000);
await ev(`document.querySelector('#btnBatch').click()`);
await sleep(3000);

console.log("补选:", await ev(`(() => {
  let n = 0;
  [...document.querySelectorAll('.batch-row')].forEach(r => {
    const sel = r.querySelector('.b-sheet');
    const name = r.querySelector('.bt b').textContent;
    const want = name.includes('财政') ? '预算支出' : (name.includes('费价格') || name.includes('消费')) ? 'CPI' : '';
    if (!want) return;
    const i = [...sel.options].findIndex(o => o.value.includes(want));
    if (i < 0) return;
    sel.selectedIndex = i;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    n++;
  });
  return n;
})()`));
await sleep(1000);
console.log("现状:", await ev(`JSON.stringify([...document.querySelectorAll('.batch-row')].map(r => [r.querySelector('.bt b').textContent.slice(0,10), r.querySelector('.b-sheet').value]))`));
console.log("预演:", await ev(`(() => { document.querySelector('#batchDry').click(); return 'ok'; })()`));
await sleep(4000);
const shot = await send("Page.captureScreenshot", { format: "png" });
const fs = await import("node:fs");
fs.writeFileSync(out, Buffer.from(shot.result.data, "base64"));
console.log("saved", out);
process.exit(0);
