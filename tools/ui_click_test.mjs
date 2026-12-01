// 界面交互测试：点格子 → 采用另一本年鉴的值 → 校验表格变了。
// 用法：node tools/ui_click_test.mjs [url]
const url = process.argv[2] || "http://127.0.0.1:8777/";
const port = 9333;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function pageTarget() {
  for (let i = 0; i < 40; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      const p = list.find((t) => t.type === "page");
      if (p) return p;
    } catch {}
    await sleep(250);
  }
  throw new Error("CDP 没起来（先带 --remote-debugging-port=9333 启动 Edge）");
}

const page = await pageTarget();
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });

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
const evaluate = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
  return r.result?.result?.value;
};

await send("Page.enable");
await send("Page.navigate", { url });
await sleep(3500);

const CELL = "td[data-id='地区生产总值（亿元）|2019']";
const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok, detail });
  console.log(`${ok ? "[PASS]" : "[FAIL]"} ${name}${detail ? "  " + detail : ""}`);
};

const before = await evaluate(`document.querySelector(${JSON.stringify(CELL)}).textContent.trim()`);
check("初始单元格是 2024 版的值", before.includes("54,259.2"), before);

await evaluate(`document.querySelector(${JSON.stringify(CELL)}).dispatchEvent(new MouseEvent("click",{bubbles:true}))`);
await sleep(500);
const popOpen = await evaluate(`!document.getElementById("pop").hidden`);
check("点格子弹出检查器", popOpen === true, String(popOpen));

const cands = await evaluate(`[...document.querySelectorAll("#popCands .cand")].map(e=>e.textContent.trim())`);
check("检查器列出两个来源", Array.isArray(cands) && cands.length === 2, JSON.stringify(cands));

const clicked = await evaluate(`(() => {
  const btn = [...document.querySelectorAll("#popCands button")].find(b => b.parentElement.textContent.includes("53,717.75"));
  if (!btn) return false;
  btn.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  return true;
})()`);
check("点到了“采用”旧版那个按钮", clicked === true);

await sleep(1200);
const after = await evaluate(`document.querySelector(${JSON.stringify(CELL)}).textContent.trim()`);
check("单元格改成了 2021 版的值", after.includes("53,717.75"), after);
const stats = await evaluate(`document.getElementById("tableStats").textContent.replace(/\\s+/g," ")`);
check("统计里出现“手工 1”", stats.includes("手工 1"), stats);

// 恢复自动
await evaluate(`document.getElementById("popReset").click()`);
await sleep(1200);
const restored = await evaluate(`document.querySelector(${JSON.stringify(CELL)}).textContent.trim()`);
check("恢复自动后回到 54,259.2", restored.includes("54,259.2"), restored);

const bad = results.filter((r) => !r.ok);
console.log(bad.length ? `\n✗ ${bad.length} 项未通过` : "\n✓ 界面交互全部通过");
ws.close();
process.exit(bad.length ? 1 : 0);
