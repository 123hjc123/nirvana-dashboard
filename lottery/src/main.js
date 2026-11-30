const $ = (id) => document.getElementById(id);
const pad = (n) => String(n).padStart(2, "0");
let state = null;
let historyOpen = false;
let countdownTimer = null;

function ball(n, cls, title = "") {
  return `<span class="ball ${cls}" title="${title}">${pad(n)}</span>`;
}

function render(data) {
  state = data;
  const { meta, latest, bazi, hexagram, pick, stats } = data;
  $("next-label").textContent = `第 ${meta.nextIssue} 期 · ${meta.nextDate} ${meta.nextWeekday} ${meta.nextTime}`;
  $("card-issue").textContent = `NEXT DRAW / ${meta.nextIssue}`;
  $("card-window").textContent = `${meta.range} · 100期`;
  $("front-shape").textContent = `和值 ${pick.sum} · 奇偶 ${pick.oddEven}`;
  $("front-balls").innerHTML = pick.front.map((n) => ball(n, "front-ball", pick.frontReasons[n].join("；"))).join("");
  $("back-balls").innerHTML = pick.back.map((n) => ball(n, "back-ball", `后区全拖；${pick.backReasons[n].join("；")}`)).join("");
  $("bet-count").textContent = `${pick.bets} 注`;
  $("bet-cost").textContent = `${pick.cost} 元`;
  $("repeat-count").textContent = `${pick.repeatCount} 个`;
  document.title = `${meta.nextIssue}期 ${pick.front.map(pad).join(" ")} + 后区全拖${pick.back.map(pad).join(" ")}｜玄枢`;

  $("metrics").innerHTML = [
    ["100", `滚动数据窗 · ${meta.range}`],
    [`${stats.repeatRate}%`, "相邻期至少含1个前区重号"],
    ["4 码", "后区全拖 · C(4,2)=6注"],
    [`${latest.issue}`, `最新开奖 ${latest.date}`],
  ].map(([v, t]) => `<div class="metric"><b>${v}</b><span>${t}</span></div>`).join("");

  const pillarNames = ["年柱", "月柱", "日柱", "时柱"];
  $("bazi-panel").innerHTML = `<div class="kicker">四柱八字 · ${bazi.lunar}</div><div class="pillars">${bazi.pillars.map((p, i) => `<div class="pillar"><small>${pillarNames[i]}</small><b>${p}</b></div>`).join("")}</div><h3>${bazi.master}日主 · ${bazi.strength}</h3><p class="muted" style="margin-top:12px">${bazi.note}。五行计数：${Object.entries(bazi.counts).map(([k,v]) => `${k}${v}`).join("、")}；${bazi.missing.length ? `缺${bazi.missing.join("、")}` : "五行俱全"}。</p><div class="tags">${bazi.favorable.map((e) => `<span class="tag hot">喜用 · ${e}</span>`).join("")}${bazi.unfavorable.map((e) => `<span class="tag">慎用 · ${e}</span>`).join("")}</div>`;

  const yaoHtml = hexagram.lines.map((line, i) => {
    const moving = hexagram.moving.includes(i + 1) ? " moving" : "";
    return `<div class="yao ${line ? "yang" : "yin"}${moving}" title="第${i+1}爻${moving?'·动爻':''}">${line ? "<i></i>" : "<i></i><i></i>"}</div>`;
  }).reverse().join("");
  $("hex-panel").innerHTML = `<div class="kicker">六爻 · 当期定卦</div><div class="hex-caption" style="margin-top:20px"><b>上${hexagram.upper}下${hexagram.lower} · ${hexagram.name}</b><span>之 <b>${hexagram.changedName}</b></span></div><div class="hex-lines">${yaoHtml}</div><p class="muted">${hexagram.summary}。${hexagram.moving.length ? `动爻：${hexagram.moving.join("、")}。` : "六爻安静。"}</p><p class="muted" style="margin-top:8px">命理映射：${data.oracleVector && data.oracleVector.mode ? `世应关系判为「${data.oracleVector.mode}」，` : ""}全部信号对任一号码影响硬封顶 ±${Math.round((data.oracleVector ? data.oracleVector.cap : 0.05)*100)}%，只做候选间的 tie-breaker。</p><details><summary>起卦方式</summary><p>${hexagram.method}。它以固定时刻起局，避免同一期反复刷新而变号；官方数据窗变化后，卦与号码同时重算。</p></details>`;

  $("stats-note").textContent = `数据范围 ${meta.range}，来源：${meta.source}。频次柱为指数衰减值（λ=0.98），共现与带出必须过 Fisher 精确检验 + BH 校正才标"显著"。`;
  renderRepeatPriors(stats);
  renderFrequency("front-freq", stats.frontFrequency, 35, new Set(pick.front), stats.frontDecayed);
  renderFrequency("back-freq", stats.backFrequency, 12, new Set(pick.back), stats.backDecayed);
  $("pairs-list").innerHTML = stats.topPairs.map((x, i) => `<div class="data-row"><b><span class="rank">${pad(i+1)}</span>${pad(x.pair[0])} + ${pad(x.pair[1])}</b><span>同现 ${x.count} 次 · 提升 ${x.lift.toFixed(2)}× · ${x.significant ? `<b style="color:var(--cinnabar)">显著 q=${x.q}</b>` : "与随机无差异"}</span></div>`).join("");
  $("trans-list").innerHTML = stats.topTransitions.map((x, i) => `<div class="data-row"><b><span class="rank">${pad(i+1)}</span>${pad(x.from)} · 滞后${x.lag}期</b><span>重复 ${x.count} 次 · ${x.significant ? `<b style="color:var(--cinnabar)">显著 q=${x.q}</b>` : "与随机无差异"}</span></div>`).join("");
  $("pos-list").innerHTML = stats.positions.map((pos, i) => {
    const text = Object.entries(pos).map(([n,c]) => `${pad(Number(n))}(${c})`).join(" · ");
    return `<div class="data-row"><b>第 ${i+1} 位</b><span>${text}</span></div>`;
  }).join("");
  $("reason-list").innerHTML = pick.front.map((n) => `<div class="reason"><b>${pad(n)}</b><span>${pick.frontReasons[n].join("；")}</span></div>`).join("") + pick.back.map((n) => `<div class="reason"><b style="color:var(--ink)">${pad(n)}</b><span>后区全拖；${pick.backReasons[n].join("；")}</span></div>`).join("");

  renderCorrection(data.correction);
  renderAudit(data);
  $("update-copy").textContent = `2.0 引擎：开奖后由本地管道重算并发布新版本——指数衰减窗口（λ=0.98）、BH 显著性校正、杀号准入制、命理层 ±5% 封顶、预测预登记。参数在两次百期复评之间冻结，不追噪声。`;
  $("generated-at").textContent = `最近计算：${meta.generatedAt.replace("T", " ").slice(0, 19)}（北京时间）`;
  renderHistory();
  startCountdown();
  $("loading").hidden = true;
  $("fatal").hidden = true;
  $("app").hidden = false;
}

function renderCorrection(correction) {
  $("correction-status").textContent = correction.status;
  const names = {frequency:"衰减频次",position:"位次契合",transition:"期际转移",repeat:"重号倾向",sumTarget:"和值中枢",pair:"显著共现",oracleCap:"命理封顶",decayLambda:"衰减系数λ"};
  const weights = Object.entries(correction.weights).map(([key,value]) => `<div class="weight-row"><span>${names[key]||key}</span><b>${key}</b><span>${value}</span></div>`).join("");
  const b = correction.latestBacktest;
  const left = b ? `<h3>第${b.issue}期回测</h3><div class="hit-summary"><div><b>${b.frontHitCount} / 5</b><span>前区命中</span></div><div><b>${b.backHitCount} / 2</b><span>后区覆盖</span></div><div><b>${b.actualSum}</b><span>实际和值</span></div></div><div class="correction-reasons">${b.reasons.map(r=>`<p>${r}</p>`).join("")}</div>` : `<h3>基线已登记</h3><p class="muted" style="margin-top:16px">当前是首期基线，尚无可回测记录。开奖后系统会自动核对命中并生成首份偏差报告。</p>`;
  const changes = b && b.adjustments.length ? b.adjustments.map(a=>`${names[a.name]||a.name} ${a.from} → ${a.to}`).join("；") : "本期无权重调整";
  $("correction-panel").innerHTML = `<div class="correction-grid"><div>${left}</div><div><h3>下期生效权重</h3><p class="muted" style="margin-top:8px;font-size:13px">${changes}</p><div class="weight-list">${weights}</div></div></div>`;
}

function renderRepeatPriors(stats) {
  const zone = (title, rows) => `<div class="repeat-prior"><b>${title} · 近1／2／3／5期</b>${rows.map(r=>`<div class="window-row"><span>近${r.window}期</span><span>均值 ${r.mean.toFixed(3)} / 随机 ${r.randomMean.toFixed(3)}</span><span>0重号 ${r.zeroRate.toFixed(1)}%</span></div>`).join("")}</div>`;
  $("repeat-priors").innerHTML = zone("前区重号",stats.windowRepeats.front)+zone("后区重号",stats.windowRepeats.back);
}

function renderFrequency(id, frequencies, max, picked, decayed) {
  const useDecayed = decayed && Object.keys(decayed).length;
  const vals = useDecayed ? decayed : frequencies;
  const peak = Math.max(...Object.values(vals));
  $(id).innerHTML = Array.from({length:max}, (_,i) => i+1).map((n) => {
    const count = frequencies[n] || 0;
    const v = useDecayed ? (decayed[String(n)] || 0) : count;
    const height = Math.max(4, Math.round(v / peak * 110));
    return `<div class="freq-item ${picked.has(n)?'picked':''}" title="${pad(n)}：100期出现${count}次，衰减频次${useDecayed ? v.toFixed(1) : count}"><div class="bar-wrap"><span class="bar" style="height:${height}px"></span></div><label>${pad(n)}</label><small>${count}</small></div>`;
  }).join("");
}

function renderAudit(data) {
  const sig = data.significance, kill = data.killList;
  $("audit-metrics").innerHTML = [
    [sig.frontPairsTested, "前区号码对检验数"],
    [`${sig.frontPairsSignificant}`, "通过BH校正的显著共现对"],
    [sig.transitionsTested, "期际转移检验数（滞后1-5期）"],
    [`${kill.active.length}`, "通过准入审查的杀号规则"],
  ].map(([v, t]) => `<div class="metric"><b>${v}</b><span>${t}</span></div>`).join("");
  $("audit-sig-copy").textContent = sig.note;
  $("audit-pairs").innerHTML = data.stats.topPairs.slice(0, 6).map((x) => `<div class="weight-row"><span>${pad(x.pair[0])} + ${pad(x.pair[1])}</span><b>同现 ${x.count} 次 · 提升 ${x.lift.toFixed(2)}×</b><span>${x.significant ? `显著 q=${x.q}` : "与随机无差异"}</span></div>`).join("");
  $("kill-note").textContent = kill.note;
  $("kill-list").innerHTML = kill.rules.map((r) => `<div class="weight-row"><span>${r.rule}</span><b>${r.hits}/${r.triggers} 命中 ${(100*r.accuracy).toFixed(1)}%（基准 ${(100*r.baseline).toFixed(1)}%，置换z=${r.z}）</b><span>${r.admitted ? "准入" : "拒绝"}</span></div>`).join("");
}

function renderHistory() {
  const rows = historyOpen ? state.draws : state.draws.slice(0, 8);
  const retro = (state.retro && state.retro.byIssue) || {};
  const head = `<div class="draw-row head"><span>期号</span><span>开奖日期</span><span>开奖号码</span><span class="pred-col">回溯预测</span><span class="pred-col">命中</span><span class="pred-col">奖金</span></div>`;
  const body = rows.map((d, i) => {
    const actual = `<div class="mini-balls">${d.front.map(n=>`<span class="mini-ball">${pad(n)}</span>`).join("")}${d.back.map(n=>`<span class="mini-ball b">${pad(n)}</span>`).join("")}</div>`;
    const r = retro[d.issue];
    let predHtml, hitHtml, prizeHtml;
    if (r) {
      const af = new Set(d.front), ab = new Set(d.back);
      predHtml = `<div class="mini-balls pred-col">${r.front.map(n=>`<span class="mini-ball${af.has(n)?" hit":""}">${pad(n)}</span>`).join("")}${r.back.map(n=>`<span class="mini-ball b${ab.has(n)?" hit":""}">${pad(n)}</span>`).join("")}</div>`;
      hitHtml = `<span class="mono pred-col">前${r.frontHit}·后${r.backHit}</span>`;
      const pool = r.pool && r.pool.length ? `<b style="color:var(--cinnabar)">${r.pool.join("+")}</b>` : "";
      prizeHtml = `<span class="mono pred-col">${r.prize > 0 ? `<b style="color:var(--cinnabar)">¥${r.prize}</b>` : "¥0"}${pool}</span>`;
    } else {
      predHtml = `<span class="mono muted pred-col">—</span>`;
      hitHtml = `<span class="mono muted pred-col">—</span>`;
      prizeHtml = `<span class="mono muted pred-col">—</span>`;
    }
    return `<div class="draw-row ${i===0?'latest':''}"><span class="mono">${d.issue}${i===0?' · 最新':''}</span><span class="mono">${d.date}</span>${actual}${predHtml}${hitHtml}${prizeHtml}</div>`;
  }).join("");
  $("history-table").innerHTML = head + body;
  const s = state.retro && state.retro.summary;
  const sumEl = $("retro-summary");
  if (sumEl) {
    sumEl.textContent = s
      ? `近${s.count}期回溯实测：投入 ${s.spend} 元，固定奖金 ${s.prize} 元${s.poolHits ? `，浮动奖命中 ${s.poolHits} 次` : ""}，返奖率 ${s.returnRate}%（官方均值约 51%）。${s.note}`
      : "";
  }
  $("history-btn").textContent = historyOpen ? "收起开奖记录" : "展开全部100期";
  $("history-btn").setAttribute("aria-expanded", String(historyOpen));
}

function startCountdown() {
  clearInterval(countdownTimer);
  const target = new Date(`${state.meta.nextDate}T21:25:00+08:00`).getTime();
  const tick = () => {
    const diff = Math.max(0, target - Date.now());
    const days = Math.floor(diff / 86400000), hours = Math.floor(diff / 3600000) % 24, mins = Math.floor(diff / 60000) % 60, secs = Math.floor(diff / 1000) % 60;
    $("countdown").innerHTML = [[days,"天"],[hours,"时"],[mins,"分"],[secs,"秒"]].map(([v,t])=>`<div class="count-cell"><b>${pad(v)}</b><span>${t}</span></div>`).join("");
  };
  tick(); countdownTimer = setInterval(tick, 1000);
}

async function copyNumbers() {
  const p = state.pick;
  const text = `前：${p.front.map(pad).join(" ")}\n后：${p.back.map(pad).join(" ")}`;
  try {
    if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
    else {
      const area = document.createElement("textarea"); area.value = text; area.style.position = "fixed"; area.style.opacity = "0";
      document.body.appendChild(area); area.select();
      if (!document.execCommand("copy")) throw new Error("copy failed"); area.remove();
    }
    $("copy-btn").textContent = "已复制到剪贴板";
    $("action-status").textContent = "已复制。";
    setTimeout(() => { $("copy-btn").textContent = "复制这组号码"; }, 1800);
  } catch { $("action-status").textContent = "复制失败，请手动记录页面中的号码。"; }
}

async function loadData(manual = false) {
  if (manual) { $("refresh-btn").disabled = true; $("action-status").textContent = "正在读取最新计算结果……"; }
  try {
    const response = await fetch(`./data/latest.json?v=${Date.now()}`, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.draws || data.draws.length !== 100 || !data.pick) throw new Error("数据结构不完整");
    render(data);
    if (manual) $("action-status").textContent = "已刷新到当前最新计算结果。";
  } catch (error) {
    if (manual) { $("action-status").textContent = "刷新失败，请稍后重试。"; }
    else { $("loading").hidden = true; $("fatal").hidden = false; $("fatal").innerHTML = `<div class="error">暂时无法读取最新100期数据。请确认 data/latest.json 已上传，或稍后重试。</div>`; }
  } finally { if (manual) $("refresh-btn").disabled = false; }
}

$("copy-btn").addEventListener("click", copyNumbers);
$("refresh-btn").addEventListener("click", () => loadData(true));
$("history-btn").addEventListener("click", () => { historyOpen = !historyOpen; renderHistory(); });
document.querySelectorAll("[data-tab]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b === button)));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${button.dataset.tab}`));
  });
});
const AUTH_KEY = "xuanshu_access";
function unlock() {
  sessionStorage.setItem(AUTH_KEY, "1");
  document.body.classList.remove("locked");
  if (!state) loadData();
}
$("login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if ($("username").value.trim() === "123" && $("password").value === "123") unlock();
  else {
    $("login-error").textContent = "账号或密码不正确";
    $("password").value = "";
    $("password").focus();
  }
});
$("logout-btn").addEventListener("click", () => {
  sessionStorage.removeItem(AUTH_KEY);
  clearInterval(countdownTimer);
  location.reload();
});
if (sessionStorage.getItem(AUTH_KEY) === "1") {
  document.body.classList.remove("locked");
  loadData();
} else {
  $("username").focus();
}
