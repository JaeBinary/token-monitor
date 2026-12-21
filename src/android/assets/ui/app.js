"use strict";

// Plan-limit dashboard: for every limit window, how much is left, when it resets and whether the
// current pace lasts until then. MainActivity calls TokenMonitor.snapshot(json) and .status(json).
(function () {
  const STALE_MS = 30000;              // no snapshot for this long: the PC agent is gone
  const LIMIT_STALE_S = 15 * 60;       // limits older than this get an "as of" note
  const TOOLS = [
    { id: "claude", name: "Claude Code", icon: "icons/claude-96.png", brand: "--claude", tint: "--claude-tint",
      waiting: "Claude Code를 실행하면 한도가 표시됩니다." },
    { id: "codex", name: "ChatGPT Codex", icon: "icons/codex-96.png", brand: "--codex", tint: "--codex-tint",
      waiting: "ChatGPT Codex 한도를 확인하는 중입니다." },
  ];
  // Status marks drawn on a 16 x 16 grid so each sits on the exact center of its circle
  // (text glyphs such as ✓ and ! ride on font metrics and land off center).
  const MARKS = {
    good: "M4.6 8.1 7 10.4 11.4 5.6",
    warning: "M8 4.3v4.6M8 11.6v.01",
    critical: "M8 4.3v4.6M8 11.6v.01",
    neutral: "M5 8h6",
  };
  const WINDOW_NAMES = { "5h": "5시간 한도", "7d": "주간 한도" };
  // ChatGPT plan types from Codex, plus the ids the agent derives from the Claude account (max_20x, team_premium).
  // Codex and Claude both use "pro", with different display names.
  const CODEX_PRO_PLANS = { prolite: "Pro 100", pro: "Pro 200", promax: "Pro 500" };
  const PLANS = { free: "Free", go: "Go", plus: "Plus", pro: "Pro", team: "Team",
    business: "Business", enterprise: "Enterprise", edu: "Edu", max: "Max", max_5x: "Max 5x", max_20x: "Max 20x",
    team_premium: "Team Premium" };
  const WEEKDAYS = "일월화수목금토";

  const stage = document.getElementById("stage");
  const live = document.getElementById("live");
  const cardTemplate = document.getElementById("card");
  const limitTemplate = document.getElementById("limit");
  const cards = {};
  let snapshot = null;
  let receivedAt = 0;
  let status = null;

  // ----- layout: the plugin template's 400 x 640 canvas, scaled to fit the screen
  function fit() {
    const scale = Math.min(innerWidth / 400, innerHeight / 640);
    stage.style.transform = "translate(-50%, -50%) scale(" + scale + ")";
  }
  addEventListener("resize", fit);
  fit();

  function parts(root) {
    const found = { root: root };
    root.querySelectorAll("[data-k]").forEach((el) => { found[el.dataset.k] = el; });
    return found;
  }

  for (const tool of TOOLS) {
    const card = parts(cardTemplate.content.firstElementChild.cloneNode(true));
    card.icon.src = tool.icon;
    card.name.textContent = tool.name;
    card.rows = [];
    document.getElementById("cards").appendChild(card.root);
    cards[tool.id] = card;
  }

  // ----- formatting
  const counts = new Intl.NumberFormat("ko-KR");
  const pad = (n) => String(n).padStart(2, "0");
  const trim = (s) => s.replace(/\.0+$/, "").replace(/(\.\d*?)0+$/, "$1");

  function tokens(n) {
    n = Math.max(0, Math.round(n || 0));
    if (n < 1e4) return counts.format(n);
    if (n < 1e6) return trim((n / 1e4).toFixed(1)) + "만";
    if (n < 1e8) return counts.format(Math.round(n / 1e4)) + "만";
    return trim((n / 1e8).toFixed(n < 1e9 ? 2 : 1)) + "억";
  }

  function hm(ts) {
    const d = new Date(ts * 1000);
    return pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  // "17:40" today, otherwise "12/24(수) 18:00".
  function when(ts, now, compact = false) {
    const d = new Date(ts * 1000);
    if (d.toDateString() === new Date(now * 1000).toDateString()) return hm(ts);
    const weekday = compact ? "" : "(" + WEEKDAYS[d.getDay()] + ")";
    return (d.getMonth() + 1) + "/" + d.getDate() + weekday + " " + hm(ts);
  }

  function until(seconds) {
    const minutes = Math.max(1, Math.round(seconds / 60));
    if (minutes < 60) return minutes + "분 뒤";
    const h = Math.floor(minutes / 60);
    if (h < 24) return h + "시간" + (minutes % 60 ? " " + (minutes % 60) + "분" : "") + " 뒤";
    return Math.floor(h / 24) + "일" + (h % 24 ? " " + (h % 24) + "시간" : "") + " 뒤";
  }

  function span(minutes) {
    if (!minutes) return "";
    if (minutes % 1440 === 0) return minutes / 1440 + "일";
    if (minutes % 60 === 0) return minutes / 60 + "시간";
    return minutes + "분";
  }

  // ----- the judgement each limit row shows
  function assess(w, now, observedAt) {
    const used = Math.max(0, Math.min(100, w.usedPercent || 0));
    const length = (w.windowMinutes || 0) * 60;
    if (w.resetsAt <= now) {
      // The last reading belongs to the previous window. A new balance has not arrived yet.
      return { phase: "reset", left: null, state: "neutral", text: "한도 갱신 대기" };
    }
    if (used >= 100) {
      return { phase: "active", left: 0, state: "critical", text: "한도 소진" };
    }
    if (used === 0 && (!length || w.resetsAt - (observedAt || now) >= length - 60)) {
      // An untouched window slides forward. A started window may also report 0% after rounding.
      return { phase: "unused", left: 100, state: "good", text: "여유 있음" };
    }
    const start = w.resetsAt - length;
    const elapsed = length ? Math.max(0, Math.min(1, (now - start) / length)) : null;
    const result = { phase: "active", left: 100 - used };
    if (used === 0) return Object.assign(result, { state: "good", text: "여유 있음" });
    if (elapsed === null || elapsed < 0.05) return Object.assign(result, { state: "neutral", text: "구간 시작" });
    const projected = used / 100 / elapsed;          // share used by the reset if the pace holds
    if (projected > 1) {
      const empty = start + ((now - start) * 100) / used;
      const soon = empty - now < 3600 || used >= 90;
      return Object.assign(result, { state: soon ? "critical" : "warning", text: when(empty, now, true) + " 소진 예상" });
    }
    return Object.assign(result, { state: "good", text: projected > 0.8 ? "적정 속도" : "여유 있음" });
  }

  // ----- rendering
  function render() {
    const now = Date.now() / 1000;
    document.getElementById("clock").textContent = hm(now);
    const text = document.getElementById("live-text");
    const pairing = status && status.pairing;
    stage.classList.toggle("no-data", !snapshot || !!pairing);
    if (!snapshot || pairing) {
      live.classList.remove("ok", "lost");
      const label = status && !status.keySet ? "PC 연결 필요" : pairing ? "연결 코드" : "연결 대기";
      if (text.textContent !== label) text.textContent = label;
      renderWaiting(now);
      return;
    }
    const lost = Date.now() - receivedAt > STALE_MS;
    live.classList.toggle("ok", !lost);
    live.classList.toggle("lost", lost);
    stage.classList.toggle("lost-data", lost);
    const label = lost ? "연결 끊김" : "실시간";
    if (text.textContent !== label) text.textContent = label;
    for (const tool of TOOLS) renderCard(cards[tool.id], snapshot[tool.id] || {}, tool, now, lost);
  }

  // Without data: either the pairing code for the PC program, or a wait for the paired PC's agent.
  function renderWaiting(now) {
    const pairing = status && status.pairing;
    const code = document.getElementById("pair-code");
    code.hidden = !pairing;
    document.getElementById("waiting-title").textContent = pairing ? "PC와 연결" : "PC 에이전트를 기다리는 중";
    const address = status && status.address ? status.address : "주소 확인 중";
    let note = "";
    if (status && status.error) {
      note = "연결을 열지 못했습니다. Wi-Fi를 확인해 주세요. 자동으로 다시 시도합니다.";
    } else if (pairing) {
      code.textContent = pairing.code.slice(0, 3) + " " + pairing.code.slice(3);
      note = "PC에 코드를 입력한 후 두 화면의 인증번호가 일치할 때만 승인하세요. " + when(pairing.expiresAt / 1000, now) + "까지 유효합니다.";
    } else if (status) {
      note = "PC에서 Token Monitor가 실행 중인지 확인해 주세요.";
    }
    document.getElementById("waiting-address").textContent =
      pairing && status.deviceName ? status.deviceName + " · " + address : status && status.address ? address + ":" + status.port : address;
    document.getElementById("waiting-note").textContent = note;
  }

  function renderCard(card, data, tool, now, lost) {
    const limits = data.limits || null;
    const windows = (limits && limits.windows) || [];
    card.busy.hidden = lost || !(data.active && data.active.length);
    card.limits.classList.toggle("pair", windows.length === 2);

    if (card.rows.length !== windows.length || !windows.length) {
      card.limits.textContent = "";
      card.rows = windows.map(() => {
        const row = parts(limitTemplate.content.firstElementChild.cloneNode(true));
        row.root.style.setProperty("--track", "var(" + tool.tint + ")");
        row.root.style.setProperty("--fill", "var(" + tool.brand + ")");
        card.limits.appendChild(row.root);
        return row;
      });
      if (!windows.length) {
        const empty = document.createElement("p");
        empty.className = "limits-empty";
        empty.textContent = tool.waiting;
        card.limits.appendChild(empty);
      }
    }
    windows.forEach((w, i) => renderLimit(card.rows[i], w, now, limits.observedAt, lost));
    if (lost) {
      card.foot.textContent = tool.id === "claude" ? "PC 에이전트와 Wi-Fi 연결을 확인해 주세요." :
        "마지막 수신 " + when(receivedAt / 1000, now) + " · 자동으로 다시 연결합니다.";
    } else {
      renderFoot(card.foot, data, limits, tool, now);
    }
  }

  function renderLimit(row, w, now, observedAt, lost) {
    const a = assess(w, now, observedAt);
    row.name.textContent = WINDOW_NAMES[w.kind] || span(w.windowMinutes) + " 한도";
    row.value.textContent = a.left == null ? "–" : Math.round(a.left) + "%";
    row.remaining.hidden = a.left == null;
    if (a.phase === "unused") {
      row.countdown.textContent = "사용 전";
      row.reset.textContent = "첫 사용부터 " + span(w.windowMinutes);
    } else if (a.phase === "reset") {
      row.countdown.textContent = "초기화 시각 지남";
      row.reset.textContent = when(w.resetsAt, now) + " 초기화";
    } else {
      row.countdown.textContent = until(w.resetsAt - now);
      row.reset.textContent = when(w.resetsAt, now) + " 초기화";
    }
    row.fill.style.width = (a.left || 0) + "%";
    const state = lost ? "neutral" : a.state;
    row.status.className = "limit-status " + state;
    row.statusMark.setAttribute("d", MARKS[state]);
    row.statusText.textContent = lost ? "갱신 중단" : a.text;
  }

  function renderFoot(foot, data, limits, tool, now) {
    foot.textContent = "";
    const add = (text, strong) => {
      if (foot.childNodes.length) foot.appendChild(document.createTextNode(" · "));
      if (strong) {
        foot.appendChild(document.createTextNode("오늘 "));
        const b = document.createElement("b");
        b.textContent = text;
        foot.appendChild(b);
        foot.appendChild(document.createTextNode(" 토큰"));
      } else {
        foot.appendChild(document.createTextNode(text));
      }
    };
    add(tokens((data.today || {}).total), true);
    const stale = limits && limits.observedAt && now - limits.observedAt > LIMIT_STALE_S;
    if (limits && limits.plan && !stale) {
      const codexTier = tool.id === "codex" && CODEX_PRO_PLANS[limits.plan];
      add(codexTier || PLANS[limits.plan] || limits.plan);
    }
    if (limits && limits.resetCredits > 0) add("초기화 크레딧 " + limits.resetCredits + "개");
    if (stale) add("한도 " + when(limits.observedAt, now, true) + " 기준");
  }

  window.TokenMonitor = {
    snapshot(json) {
      try {
        snapshot = JSON.parse(json);
      } catch (e) {
        return;
      }
      receivedAt = Date.now();
      render();
    },
    status(json) {
      try {
        status = JSON.parse(json);
      } catch (e) {
        return;
      }
      // MainActivity resolves the theme: the menu choice, or Android's dark theme setting.
      if (status.theme) document.documentElement.dataset.theme = status.theme;
      render();
    },
  };

  setInterval(render, 1000);
  render();
})();
