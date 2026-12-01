// 抓页面加载时的 JS 报错，并检查关键元素是否渲染出来
const [, , url] = process.argv;
const port = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const page = list.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => { ws.onopen = r; });

let id = 0;
const pending = new Map();
const errors = [];
const failedReq = [];
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.method === "Runtime.exceptionThrown") {
    const d = m.params.exceptionDetails;
    errors.push((d.exception && d.exception.description) || d.text);
  }
  if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") {
    errors.push("console.error: " + JSON.stringify(m.params.args.map((a) => a.value || a.description)));
  }
  if (m.method === "Network.loadingFailed") {
    failedReq.push(m.params.errorText);
  }
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
};
const send = (method, params = {}) => new Promise((res) => {
  const mid = ++id;
  pending.set(mid, res);
  ws.send(JSON.stringify({ id: mid, method, params }));
});
const ev = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) return "EVAL-ERR: " + r.result.exceptionDetails.text;
  return r.result?.result?.value;
};

await send("Runtime.enable");
await send("Network.enable");
await send("Page.enable");
await send("Page.navigate", { url });
await sleep(4500);

console.log("报错      :", errors.length ? errors.slice(0, 6) : "无");
console.log("请求失败  :", failedReq.length ? failedReq.slice(0, 6) : "无");
console.log("关键元素  :", await ev(`JSON.stringify({
  body: document.body.innerText.slice(0, 60),
  drop: !!document.getElementById('drop'),
  indList: !!document.getElementById('indList'),
  tableWrap: !!document.getElementById('tableWrap'),
  viewerHidden: document.getElementById('viewer').hidden,
  writePopHidden: document.getElementById('writePop').hidden,
  modalDisplay: getComputedStyle(document.getElementById('viewer')).display
})`));
process.exit(0);
