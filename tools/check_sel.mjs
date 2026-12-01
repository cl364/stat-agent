// 验证：切换表格后，每张表各自的勾选不会丢
const [, , url] = process.argv;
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

const state = `JSON.stringify({
  tableIdx: S.tableIdx,
  rows: S.rowSel ? [...S.rowSel] : null,
  n: (S.snap.tables||[]).map(t => t.rows.length)
})`;
console.log("初始:", await ev(state));

// 表0：取消勾选第 2 行
console.log("表0取消第2行:", await ev(`(() => {
  const cb = document.querySelector('input[data-row="2"]');
  if (!cb) return 'no-cb';
  cb.click(); return 'ok';
})()`));
await sleep(400);

// 切到表1
console.log("切到表1:", await ev(`(() => {
  const cards = document.querySelectorAll('.ind.tb');
  if (cards.length < 2) return 'only ' + cards.length;
  cards[1].click(); return 'ok';
})()`));
await sleep(500);
console.log("表1状态:", await ev(state));

// 表1：取消勾选第 1、2 行
await ev(`(() => { ['1','2'].forEach(i => { const cb=document.querySelector('input[data-row="'+i+'"]'); if(cb) cb.click(); }); return 'ok'; })()`);
await sleep(400);
console.log("表1改后:", await ev(state));

// 切回表0
console.log("切回表0:", await ev(`(() => { document.querySelectorAll('.ind.tb')[0].click(); return 'ok'; })()`));
await sleep(500);
console.log("表0回到:", await ev(state), " ← 应该保持 18 行里少了第 2 行");
process.exit(0);
