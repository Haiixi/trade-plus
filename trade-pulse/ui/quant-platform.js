(function () {
  "use strict";

  const STORAGE = {
    market: "quant:market",
    chartPeriod: "quant:chart-period",
    mainIndicators: "quant:main-indicators",
    subIndicator: "quant:sub-indicator",
    watchGroup: "quant:watch-group",
    strategyDraft: "quant:strategy-draft"
  };

  const stockRows = [
    ["600519", "贵州茅台", "演示价", "+1.26%", "--", "--", "15:00"],
    ["000001", "平安银行", "演示价", "-0.42%", "--", "--", "15:00"],
    ["300750", "宁德时代", "演示价", "+0.87%", "--", "--", "15:00"],
    ["601318", "中国平安", "演示价", "+0.18%", "--", "--", "15:00"],
    ["688981", "中芯国际", "演示价", "-1.03%", "--", "--", "15:00"],
    ["002594", "比亚迪", "演示价", "+0.66%", "--", "--", "15:00"]
  ];

  const cryptoRows = [
    ["BTC/USDT", "Bitcoin", "演示价", "+2.14%", "--", "USDT", "刚刚"],
    ["ETH/USDT", "Ethereum", "演示价", "+1.09%", "--", "USDT", "刚刚"],
    ["SOL/USDT", "Solana", "演示价", "-0.74%", "--", "USDT", "刚刚"],
    ["BNB/USDT", "BNB", "演示价", "+0.31%", "--", "USDT", "刚刚"],
    ["XRP/USDT", "XRP", "演示价", "-0.18%", "--", "USDT", "刚刚"],
    ["DOGE/USDT", "Dogecoin", "演示价", "+0.52%", "--", "USDT", "刚刚"]
  ];

  function $(selector, root) { return (root || document).querySelector(selector); }
  function $$(selector, root) { return Array.from((root || document).querySelectorAll(selector)); }
  function store(key, value) { try { localStorage.setItem(key, value); } catch (_) {} }
  function load(key, fallback) { try { return localStorage.getItem(key) || fallback; } catch (_) { return fallback; } }

  function showToast(message) {
    let toast = $("#toast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "toast";
      toast.className = "toast";
      document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.add("is-visible");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => toast.classList.remove("is-visible"), 2400);
  }

  function openModal(id) { const modal = document.getElementById(id); if (modal) modal.classList.add("is-open"); }
  function closeModal(id) { const modal = document.getElementById(id); if (modal) modal.classList.remove("is-open"); }

  function setActiveNav() {
    const page = document.body.dataset.page;
    $$("[data-nav]").forEach(link => link.classList.toggle("is-active", link.dataset.nav === page));
  }

  function initMarketSwitch() {
    const saved = load(STORAGE.market, "cn-stock");
    $$("[data-market-switch]").forEach(button => {
      const market = button.dataset.marketSwitch;
      button.classList.toggle("is-active", market === saved);
      button.setAttribute("aria-pressed", String(market === saved));
      button.addEventListener("click", () => {
        store(STORAGE.market, market);
        $$("[data-market-switch]").forEach(item => {
          item.classList.toggle("is-active", item === button);
          item.setAttribute("aria-pressed", String(item === button));
        });
        document.dispatchEvent(new CustomEvent("quant:market", { detail: { market } }));
      });
    });
  }

  function initUniversal() {
    setActiveNav();
    initMarketSwitch();
    $$('[data-open-modal]').forEach(button => button.addEventListener('click', () => openModal(button.dataset.openModal)));
    $$('[data-close-modal]').forEach(button => button.addEventListener('click', () => closeModal(button.dataset.closeModal)));
    $$('.modal-backdrop').forEach(backdrop => backdrop.addEventListener('click', event => { if (event.target === backdrop) backdrop.classList.remove('is-open'); }));
    $$("[data-href]").forEach(row => row.addEventListener("click", event => {
      if (event.target.closest("button, a, input, select")) return;
      location.href = row.dataset.href;
    }));
    $$(".star-btn").forEach(button => button.addEventListener("click", event => {
      event.stopPropagation();
      button.classList.toggle("is-active");
      button.setAttribute("aria-pressed", String(button.classList.contains("is-active")));
      showToast(button.classList.contains("is-active") ? "已加入默认自选组" : "已从当前分组移除");
    }));
  }

  function initLogin() {
    const form = $("#login-form");
    if (!form) return;
    form.addEventListener("submit", event => {
      event.preventDefault();
      const account = $("#account");
      const password = $("#password");
      const accountError = $("#account-error");
      const passwordError = $("#password-error");
      let valid = true;
      accountError.textContent = "";
      passwordError.textContent = "";
      account.classList.remove("is-error");
      password.classList.remove("is-error");
      if (!account.value.trim()) { accountError.textContent = "请输入账号"; account.classList.add("is-error"); valid = false; }
      if (!password.value) { passwordError.textContent = "请输入密码"; password.classList.add("is-error"); valid = false; }
      if (!valid) return;
      const submit = $("#login-submit");
      submit.disabled = true;
      submit.textContent = "正在验证...";
      setTimeout(() => { location.href = "market-overview.html"; }, 700);
    });
    const toggle = $("#toggle-password");
    if (toggle) toggle.addEventListener("click", () => {
      const password = $("#password");
      password.type = password.type === "password" ? "text" : "password";
      toggle.textContent = password.type === "password" ? "显示" : "隐藏";
    });
  }

  function renderMarketRows(market, term) {
    const body = $("#market-body");
    if (!body) return;
    const rows = (market === "crypto" ? cryptoRows : stockRows).filter(row => row[0].toLowerCase().includes(term) || row[1].toLowerCase().includes(term));
    $("#market-title").textContent = market === "crypto" ? "加密货币现货" : "A 股市场";
    $("#market-status").textContent = market === "crypto" ? "24/7 交易" : "已闭市";
    $("#market-source").textContent = market === "crypto" ? "演示数据 · 现货口径" : "演示数据 · 交易日口径";
    $("#market-col-change").textContent = market === "crypto" ? "24h 涨跌" : "涨跌幅";
    $("#market-col-volume").textContent = market === "crypto" ? "24h 成交量" : "成交量";
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="8"><div class="empty-state"><div><strong>没有匹配的标的</strong><span>调整搜索词或清除筛选条件。</span></div></div></td></tr>';
      return;
    }
    body.innerHTML = rows.map((row, index) => {
      const changeClass = row[3].startsWith("-") ? "danger" : "success";
      return `<tr data-href="market-analysis.html" tabindex="0">
        <td><button class="star-btn${index === 0 ? " is-active" : ""}" aria-label="切换自选" aria-pressed="${index === 0}">☆</button></td>
        <td><div class="symbol-cell"><span class="symbol-name" title="${row[1]}">${row[1]}</span><span class="symbol-code mono">${row[0]}</span></div></td>
        <td class="num">${row[2]}</td><td class="num ${changeClass}">${row[3]}</td><td class="num">${row[4]}</td><td class="num">${row[5]}</td><td class="num">${row[6]}</td><td><a class="btn btn-sm" href="market-analysis.html">分析</a></td>
      </tr>`;
    }).join("");
    body.querySelectorAll("[data-href]").forEach(row => row.addEventListener("click", event => { if (!event.target.closest("button,a")) location.href = row.dataset.href; }));
    body.querySelectorAll(".star-btn").forEach(button => button.addEventListener("click", event => { event.stopPropagation(); button.classList.toggle("is-active"); showToast(button.classList.contains("is-active") ? "已加入默认自选组" : "已移出自选"); }));
  }

  function initMarketPage() {
    const body = $("#market-body");
    if (!body) return;
    let market = load(STORAGE.market, "cn-stock");
    const search = $("#market-search");
    renderMarketRows(market, "");
    search.addEventListener("input", () => renderMarketRows(market, search.value.trim().toLowerCase()));
    document.addEventListener("quant:market", event => { market = event.detail.market; search.value = ""; renderMarketRows(market, ""); });
    $("#refresh-market").addEventListener("click", () => {
      const button = $("#refresh-market");
      button.textContent = "刷新中...";
      setTimeout(() => { button.textContent = "刷新"; $("#market-updated").textContent = "刚刚"; showToast("演示行情已刷新"); }, 600);
    });
  }

  function seededSeries(seed, count) {
    let value = seed;
    const points = [];
    for (let i = 0; i < count; i += 1) {
      const wave = Math.sin(i * .48) * 1.8 + Math.cos(i * .21) * 1.2;
      const open = value + wave;
      const close = open + Math.sin(i * 1.17) * 2.1;
      const high = Math.max(open, close) + 1.2 + (i % 3) * .25;
      const low = Math.min(open, close) - 1.1 - (i % 4) * .2;
      points.push({ open, high, low, close, volume: 30 + ((i * 17) % 52) });
      value = close + Math.sin(i * .27) * .5;
    }
    return points;
  }

  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

  function drawChart(canvas, sub) {
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const ratio = Math.max(1, window.devicePixelRatio || 1);
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(rect.height * ratio);
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    const width = rect.width;
    const height = rect.height;
    ctx.clearRect(0, 0, width, height);
    const fg = css("--fg");
    const muted = css("--muted");
    const border = css("--border-soft");
    const success = css("--success");
    const danger = css("--danger");
    const accent = css("--accent");
    const warn = css("--warn");
    ctx.lineWidth = 1;
    ctx.strokeStyle = border;
    for (let i = 1; i < 5; i += 1) {
      const y = 20 + (height - 48) * i / 5;
      ctx.beginPath(); ctx.moveTo(44, y); ctx.lineTo(width - 18, y); ctx.stroke();
    }
    if (sub) {
      const mode = load(STORAGE.subIndicator, "macd");
      if (mode === "off") { ctx.fillStyle = muted; ctx.font = "13px " + css("--font-body"); ctx.fillText("副图指标已关闭", 20, 34); return; }
      const points = 40;
      const center = height / 2;
      ctx.strokeStyle = border; ctx.beginPath(); ctx.moveTo(36, center); ctx.lineTo(width - 16, center); ctx.stroke();
      for (let i = 0; i < points; i += 1) {
        const x = 44 + i * (width - 70) / points;
        const value = Math.sin(i * .44) * 26 + Math.cos(i * .16) * 11;
        ctx.fillStyle = value >= 0 ? success : danger;
        ctx.fillRect(x, center, Math.max(3, (width - 80) / points - 2), -value);
      }
      ctx.strokeStyle = accent; ctx.lineWidth = 2; ctx.beginPath();
      for (let i = 0; i < points; i += 1) { const x = 44 + i * (width - 70) / points; const y = center - Math.sin(i * .29) * 20; if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); } ctx.stroke();
      ctx.strokeStyle = warn; ctx.beginPath();
      for (let i = 0; i < points; i += 1) { const x = 44 + i * (width - 70) / points; const y = center - Math.cos(i * .23) * 14; if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); } ctx.stroke();
      return;
    }
    const period = load(STORAGE.chartPeriod, "day");
    const series = seededSeries(period === "year" ? 70 : period === "month" ? 82 : period === "week" ? 92 : 104, 52);
    const min = Math.min.apply(null, series.map(p => p.low));
    const max = Math.max.apply(null, series.map(p => p.high));
    const yFor = value => 28 + (max - value) / (max - min) * (height - 78);
    const step = (width - 78) / series.length;
    const candleWidth = Math.max(3, step * .58);
    series.forEach((point, index) => {
      const x = 48 + index * step + step / 2;
      const up = point.close >= point.open;
      ctx.strokeStyle = up ? success : danger;
      ctx.fillStyle = up ? success : danger;
      ctx.beginPath(); ctx.moveTo(x, yFor(point.high)); ctx.lineTo(x, yFor(point.low)); ctx.stroke();
      const top = yFor(Math.max(point.open, point.close));
      const bottom = yFor(Math.min(point.open, point.close));
      ctx.fillRect(x - candleWidth / 2, top, candleWidth, Math.max(2, bottom - top));
    });
    const main = load(STORAGE.mainIndicators, "ma,boll").split(",");
    if (main.includes("ma")) {
      ctx.strokeStyle = accent; ctx.lineWidth = 2; ctx.beginPath();
      series.forEach((point, index) => { const start = Math.max(0, index - 4); const slice = series.slice(start, index + 1); const avg = slice.reduce((sum, item) => sum + item.close, 0) / slice.length; const x = 48 + index * step + step / 2; const y = yFor(avg); if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); }); ctx.stroke();
    }
    if (main.includes("boll")) {
      [4, -4].forEach(offset => { ctx.strokeStyle = warn; ctx.lineWidth = 1.5; ctx.beginPath(); series.forEach((point, index) => { const start = Math.max(0, index - 6); const slice = series.slice(start, index + 1); const avg = slice.reduce((sum, item) => sum + item.close, 0) / slice.length + offset; const x = 48 + index * step + step / 2; const y = yFor(avg); if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); }); ctx.stroke(); });
    }
    ctx.fillStyle = muted; ctx.font = "12px " + css("--font-mono");
    ctx.fillText("演示数据", width - 88, 18);
    ctx.fillStyle = fg;
  }

  function initAnalysis() {
    const mainCanvas = $("#main-chart");
    if (!mainCanvas) return;
    const subCanvas = $("#sub-chart");
    function redraw() { drawChart(mainCanvas, false); drawChart(subCanvas, true); }
    $$("[data-period]").forEach(button => {
      const period = load(STORAGE.chartPeriod, "day");
      button.classList.toggle("is-active", button.dataset.period === period);
      button.addEventListener("click", () => { store(STORAGE.chartPeriod, button.dataset.period); $$("[data-period]").forEach(item => item.classList.toggle("is-active", item === button)); redraw(); });
    });
    $$("[data-main-indicator]").forEach(button => {
      const active = load(STORAGE.mainIndicators, "ma,boll").split(",");
      button.classList.toggle("is-active", active.includes(button.dataset.mainIndicator));
      button.addEventListener("click", () => {
        const current = load(STORAGE.mainIndicators, "ma,boll").split(",").filter(Boolean);
        const key = button.dataset.mainIndicator;
        const next = current.includes(key) ? current.filter(item => item !== key) : current.concat(key);
        store(STORAGE.mainIndicators, next.join(","));
        button.classList.toggle("is-active"); redraw();
      });
    });
    $$("[data-sub-indicator]").forEach(button => {
      const current = load(STORAGE.subIndicator, "macd");
      button.classList.toggle("is-active", button.dataset.subIndicator === current);
      button.addEventListener("click", () => { store(STORAGE.subIndicator, button.dataset.subIndicator); $$("[data-sub-indicator]").forEach(item => item.classList.toggle("is-active", item === button)); $("#sub-title").textContent = button.dataset.subIndicator === "off" ? "副图" : button.textContent.trim(); redraw(); });
    });
    let resizeTimer;
    window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(redraw, 120); });
    document.addEventListener("quant:market", () => { location.href = "market-overview.html"; });
    redraw();
  }

  function initWatchlists() {
    const list = $("#watch-groups");
    if (!list) return;
    list.addEventListener("click", event => {
      const button = event.target.closest(".group-item");
      if (!button) return;
      $$(".group-item", list).forEach(item => item.classList.toggle("is-active", item === button));
      store(STORAGE.watchGroup, button.dataset.group);
      $("#watch-title").textContent = button.dataset.label;
    });
    $("#create-group").addEventListener("click", () => openModal("group-modal"));
    $("#save-group").addEventListener("click", () => {
      const name = $("#group-name").value.trim();
      const error = $("#group-error");
      if (!name) { error.textContent = "请输入分组名称"; return; }
      const exists = $$(".group-item strong", list).some(item => item.textContent === name);
      if (exists) { error.textContent = "分组名称已存在"; return; }
      const button = document.createElement("button");
      button.type = "button"; button.className = "group-item"; button.dataset.group = name; button.dataset.label = name;
      button.innerHTML = `<strong>${name}</strong><span class="group-count">0</span>`;
      list.appendChild(button); closeModal("group-modal"); $("#group-name").value = ""; error.textContent = ""; showToast("已创建自选分组");
    });
  }

  function initStrategy() {
    const workspace = $("#strategy-workspace");
    if (!workspace) return;
    $$(".workspace-tab").forEach(tab => tab.addEventListener("click", () => {
      $$(".workspace-tab").forEach(item => item.classList.toggle("is-active", item === tab));
      $$(".tab-panel").forEach(panel => panel.classList.toggle("is-active", panel.id === tab.dataset.tab));
    }));
    $$(".strategy-item").forEach(item => item.addEventListener("click", () => { $$(".strategy-item").forEach(other => other.classList.toggle("is-active", other === item)); $("#strategy-name").textContent = item.dataset.strategyName; showToast("已切换策略"); }));
    const editor = $("#strategy-code");
    if (editor) {
      editor.value = load(STORAGE.strategyDraft, editor.value);
      editor.addEventListener("input", () => store(STORAGE.strategyDraft, editor.value));
    }
    $("#validate-strategy").addEventListener("click", () => {
      const diagnostics = $("#diagnostics");
      if (!editor.value.includes("def generate_signals")) { diagnostics.classList.add("is-error"); diagnostics.textContent = "第 4 行：缺少 generate_signals(data) 入口函数。"; return; }
      diagnostics.classList.remove("is-error"); diagnostics.textContent = "校验通过：入口函数、参数与返回结构符合演示规则。"; showToast("策略校验通过");
    });
    $("#save-strategy").addEventListener("click", () => { store(STORAGE.strategyDraft, editor.value); showToast("策略草稿已保存"); });
    const runBacktest = $("#run-backtest");
    if (runBacktest) runBacktest.addEventListener("click", () => simulateTask("backtest-progress", "backtest-status", "backtest-result", "回测已完成"));
    const runScreening = $("#run-screening");
    if (runScreening) runScreening.addEventListener("click", () => simulateTask("screening-progress", "screening-status", "screening-result", "选股任务已完成"));
  }

  function simulateTask(progressId, statusId, resultId, doneMessage) {
    const progress = document.getElementById(progressId);
    const status = document.getElementById(statusId);
    const result = document.getElementById(resultId);
    let value = 12;
    status.textContent = "运行中";
    status.className = "badge badge-warn";
    result.hidden = true;
    progress.style.setProperty("--progress", value + "%");
    const timer = setInterval(() => {
      value += 18;
      progress.style.setProperty("--progress", Math.min(100, value) + "%");
      if (value >= 100) {
        clearInterval(timer); status.textContent = "已完成"; status.className = "badge badge-success"; result.hidden = false; showToast(doneMessage);
      }
    }, 260);
  }

  function initAI() {
    const form = $("#chat-form");
    if (!form) return;
    form.addEventListener("submit", event => {
      event.preventDefault();
      const input = $("#chat-input");
      if (!input.value.trim()) return;
      $("#pending-prompt").textContent = input.value.trim();
      openModal("cli-confirm-modal");
    });
    $("#confirm-cli").addEventListener("click", () => {
      closeModal("cli-confirm-modal");
      const input = $("#chat-input");
      const stream = $("#chat-stream");
      const user = document.createElement("div");
      user.className = "message user";
      user.innerHTML = `<div class="message-bubble">${escapeHtml(input.value.trim())}</div><div class="message-meta">刚刚 · 已引用 BT-2048</div>`;
      stream.appendChild(user);
      const assistant = document.createElement("div");
      assistant.className = "message assistant";
      assistant.innerHTML = '<div class="message-bubble" id="streaming-message"></div><div class="message-meta">Codex CLI · 执行中</div>';
      stream.appendChild(assistant);
      const target = $("#streaming-message");
      const text = "已读取回测任务 BT-2048 的策略快照与演示结果。当前报告将重点说明信号条件、交易分布、风险限制和数据缺失项。报告仅用于研究，不构成投资建议。";
      input.value = "";
      let index = 0;
      const timer = setInterval(() => {
        target.textContent = text.slice(0, index += 3);
        if (index >= text.length) { clearInterval(timer); assistant.querySelector(".message-meta").textContent = "Codex CLI · 已完成"; showToast("Markdown 报告已生成"); }
      }, 34);
    });
  }

  function escapeHtml(value) { return value.replace(/[&<>"]/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[char])); }

  function initTasks() {
    const filters = $$("[data-task-filter]");
    if (!filters.length) return;
    filters.forEach(button => button.addEventListener("click", () => {
      filters.forEach(item => item.classList.toggle("is-active", item === button));
      const filter = button.dataset.taskFilter;
      $$("[data-task-status]").forEach(row => row.hidden = filter !== "all" && row.dataset.taskStatus !== filter);
    }));
    $$("[data-stop-task]").forEach(button => button.addEventListener("click", () => { if (confirm("停止此任务？已产生的日志将保留。")) { const row = button.closest("[data-task-status]"); row.dataset.taskStatus = "cancelled"; row.querySelector(".badge").textContent = "已取消"; row.querySelector(".badge").className = "badge"; button.remove(); showToast("任务已取消"); } }));
    $$("[data-retry-task]").forEach(button => button.addEventListener("click", () => { const row = button.closest("[data-task-status]"); row.dataset.taskStatus = "running"; row.querySelector(".badge").textContent = "运行中"; row.querySelector(".badge").className = "badge badge-warn"; button.textContent = "查看"; showToast("任务已重新提交"); }));
  }

  document.addEventListener("DOMContentLoaded", () => {
    initUniversal();
    initLogin();
    initMarketPage();
    initAnalysis();
    initWatchlists();
    initStrategy();
    initAI();
    initTasks();
  });
})();
