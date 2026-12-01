// 点一个元素，等一会儿，再截图（等异步渲染完成）
const [, , url, out, selector, waitMs] = process.argv;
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

await send("Page.enable");
await send("Page.navigate", { url });
await sleep(3500);

if (selector) {
  const r = await send("Runtime.evaluate", {
    expression: `(() => { const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return "no-el"; el.click(); return "clicked"; })()`,
    returnByValue: true,
  });
  console.log("click:", r.result?.result?.value);
  await sleep(Number(waitMs || 2500));
}

const shot = await send("Page.captureScreenshot", { format: "png" });
const fs = await import("node:fs");
fs.writeFileSync(out, Buffer.from(shot.result.data, "base64"));
console.log("saved", out);
process.exit(0);
