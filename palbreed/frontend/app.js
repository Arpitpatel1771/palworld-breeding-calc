"use strict";

// ---- global state ----
const S = {
  pals: [],           // full pal db
  byCode: {},         // codename -> pal
  workKeys: [],
  owned: new Set(),
  completed: new Set(),
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

async function api(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json();
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), 2600);
}

function nameOf(code) {
  const p = S.byCode[code];
  return p ? p.display_name : code;
}

function updateRosterStat() {
  $("#roster-stat").innerHTML =
    `Owned <b>${S.owned.size}</b> · Bred <b>${S.completed.size}</b> / ${S.pals.length} Pals`;
}

// ---- tabs ----
function initTabs() {
  $$(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(".tab").forEach((b) => b.classList.remove("active"));
      $$(".tabpanel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`#tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "reachable") loadReachable();
    });
  });
}

// ============================================================= PICKER
function initPicker() {
  const workSel = $("#picker-work");
  workSel.innerHTML =
    `<option value="">(any work)</option>` +
    S.workKeys.map((k) => `<option value="${k}">${prettyWork(k)}</option>`).join("");
  $("#picker-search").addEventListener("input", renderPicker);
  $("#picker-work").addEventListener("change", renderPicker);
  $("#picker-work-min").addEventListener("input", renderPicker);
  $("#picker-owned-only").addEventListener("change", renderPicker);
  $("#picker-clear").addEventListener("click", async () => {
    if (!confirm("Clear your entire owned roster?")) return;
    S.owned = new Set();
    await saveRoster();
    renderPicker();
    updateRosterStat();
  });
  renderPicker();
}

function prettyWork(k) {
  return k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

const WORK_LABELS = {
  kindling: "Kindling",
  watering: "Watering",
  planting: "Planting",
  generating_electricity: "Generating Electricity",
  handiwork: "Handiwork",
  gathering: "Gathering",
  lumbering: "Lumbering",
  mining: "Mining",
  medicine: "Medicine Production",
  cooling: "Cooling",
  transporting: "Transporting",
  farming: "Farming",
};
function workLabel(k) {
  return WORK_LABELS[k] || prettyWork(k);
}
function workIcon(k) {
  return `/icons/${k}.webp`;
}

function renderPicker() {
  const q = $("#picker-search").value.trim().toLowerCase();
  const wk = $("#picker-work").value;
  const wmin = parseInt($("#picker-work-min").value || "0", 10);
  const ownedOnly = $("#picker-owned-only").checked;

  const list = S.pals.filter((p) => {
    if (q && !p.display_name.toLowerCase().includes(q) && !p.codename.toLowerCase().includes(q))
      return false;
    if (wk && (p.work[wk] || 0) < wmin) return false;
    if (ownedOnly && !S.owned.has(p.codename)) return false;
    return true;
  });

  $("#picker-count").textContent = `${list.length} shown · ${S.owned.size} owned`;
  const box = $("#picker-list");
  box.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (const p of list) frag.appendChild(palCard(p));
  box.appendChild(frag);
}

function palCard(p) {
  const owned = S.owned.has(p.codename);
  const el = document.createElement("div");
  el.className = "pal-card" + (owned ? " owned" : "");
  const topWork = S.workKeys
    .map((k) => [k, p.work[k] || 0])
    .filter(([, v]) => v > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);
  el.innerHTML = `
    <div class="pal-card-head">
      <input type="checkbox" ${owned ? "checked" : ""} />
      <span class="pal-name">${p.display_name}</span>
      ${verifiedBadge(p.verified)}
      <span class="pal-rank">#${p.combi_rank}</span>
    </div>
    <div class="work-chips">
      ${topWork.map(([k, v]) => `<span class="work-chip" title="${workLabel(k)}"><img class="wicon" src="${workIcon(k)}" alt="${workLabel(k)}" /><b>${v}</b></span>`).join("") || `<span class="work-chip muted">no work</span>`}
    </div>`;
  const toggle = async () => {
    if (S.owned.has(p.codename)) S.owned.delete(p.codename);
    else S.owned.add(p.codename);
    el.classList.toggle("owned");
    el.querySelector("input").checked = S.owned.has(p.codename);
    updateRosterStat();
    $("#picker-count").textContent = `${$$("#picker-list .pal-card").length} shown · ${S.owned.size} owned`;
    await saveRoster();
  };
  el.addEventListener("click", (e) => {
    if (e.target.tagName === "INPUT") return; // handled below
    toggle();
  });
  el.querySelector("input").addEventListener("change", toggle);
  return el;
}

function verifiedBadge(v) {
  if (!v) return "";
  if (v === "1.0-verified") return `<span class="badge verified">1.0</span>`;
  if (v === "pre-1.0-pending") return `<span class="badge pending">pending</span>`;
  return `<span class="badge unconfirmed">?</span>`;
}

let saveTimer = null;
async function saveRoster() {
  clearTimeout(saveTimer);
  return new Promise((resolve) => {
    saveTimer = setTimeout(async () => {
      await api("/api/roster", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ owned: Array.from(S.owned) }),
      });
      resolve();
    }, 250);
  });
}

// ============================================================= REACHABLE
// All work suitabilities, in the game's canonical order (from the API).
let REACH_COLS = [];
let reachRows = [];
let reachSort = { key: "level", dir: "asc" };

function initReachable() {
  REACH_COLS = S.workKeys.slice();
  const opts = `<option value="">(none)</option>` +
    S.workKeys.map((k) => `<option value="${k}">${workLabel(k)}</option>`).join("");
  $("#reach-work").innerHTML = opts;
  $("#reach-refresh").addEventListener("click", loadReachable);
  $("#reach-search").addEventListener("input", renderReachTable);
  $("#reach-hide-owned").addEventListener("change", renderReachTable);
}

async function loadReachable() {
  const work = $("#reach-work").value;
  const op = $("#reach-op").value;
  const val = $("#reach-val").value;

  const params = new URLSearchParams();
  if (work) params.append("work", `${work}${op}${val}`);
  // Owned pals are always fetched; hiding is handled client-side so toggling is
  // instant and they can be styled distinctly when shown.

  const data = await api(`/api/reachable?${params.toString()}`);
  reachRows = data.reachable;
  buildReachHeader();
  renderReachTable();
}

function reachHeaderDefs() {
  return [
    { key: "display_name", label: "Pal", cls: "" },
    { key: "level", label: "Gen", cls: "num" },
    { key: "combi_rank", label: "Rank", cls: "num" },
    ...REACH_COLS.map((c) => ({ key: c, label: workLabel(c), cls: "num icon-col", icon: c })),
  ];
}

function buildReachHeader() {
  const defs = reachHeaderDefs();
  const thead = $("#reach-table thead");
  thead.innerHTML =
    "<tr>" +
    defs
      .map((d) => {
        const active = reachSort.key === d.key;
        const arrow = active ? `<span class="arrow">${reachSort.dir === "asc" ? "▲" : "▼"}</span>` : "";
        const inner = d.icon
          ? `<img class="wicon" src="${workIcon(d.icon)}" alt="${d.label}" title="${d.label}" />${arrow}`
          : `${d.label}${arrow}`;
        return `<th class="${d.cls} sortable${active ? " sorted" : ""}" data-key="${d.key}" title="${d.label}">${inner}</th>`;
      })
      .join("") +
    "<th></th></tr>";
  thead.querySelectorAll("th.sortable").forEach((th) =>
    th.addEventListener("click", () => setReachSort(th.dataset.key))
  );
}

function setReachSort(key) {
  if (reachSort.key === key) {
    reachSort.dir = reachSort.dir === "asc" ? "desc" : "asc";
  } else {
    reachSort.key = key;
    // Names/generations read best ascending; ranks and work levels descending.
    reachSort.dir = key === "display_name" || key === "level" ? "asc" : "desc";
  }
  buildReachHeader();
  renderReachTable();
}

function reachCompare(a, b) {
  const k = reachSort.key;
  let d;
  if (k === "display_name") d = a.display_name.localeCompare(b.display_name);
  else if (k === "level") d = a.level - b.level;
  else if (k === "combi_rank") d = a.combi_rank - b.combi_rank;
  else d = (a.work[k] || 0) - (b.work[k] || 0);
  if (d === 0) d = a.order_index - b.order_index; // stable, deterministic tie-break
  return reachSort.dir === "asc" ? d : -d;
}

function renderReachTable() {
  const q = $("#reach-search").value.trim().toLowerCase();
  const hide = $("#reach-hide-owned").checked;
  let rows = reachRows.filter((r) => {
    if (hide && r.owned) return false;
    if (q && !r.display_name.toLowerCase().includes(q) && !r.codename.toLowerCase().includes(q))
      return false;
    return true;
  });
  rows = rows.slice().sort(reachCompare);

  const ownedShown = rows.filter((r) => r.owned).length;
  $("#reach-count").textContent =
    `${rows.length} shown · ${ownedShown} owned` + (hide ? "" : ` / ${reachRows.length} reachable`);

  const tb = $("#reach-table tbody");
  tb.innerHTML = "";
  if (!rows.length) {
    tb.innerHTML = `<tr><td colspan="${REACH_COLS.length + 4}"><div class="empty">Nothing to show — adjust filters or add Pals to your roster.</div></td></tr>`;
    return;
  }
  const frag = document.createDocumentFragment();
  for (const r of rows) {
    const tr = document.createElement("tr");
    if (r.owned) tr.className = "owned";
    tr.innerHTML =
      `<td><span class="row-link">${r.display_name}</span> ${r.owned ? '<span class="pill owned-pill">owned</span>' : ""} ${verifiedBadge(r.verified)}</td>` +
      `<td class="num">${r.level}</td>` +
      `<td class="num">${r.combi_rank}</td>` +
      REACH_COLS.map((c) => {
        const v = r.work[c] || 0;
        return `<td class="num ${v === 0 ? "zero" : ""}">${v}</td>`;
      }).join("") +
      `<td><span class="row-link" data-code="${r.codename}">plan →</span></td>`;
    tr.querySelectorAll(".row-link").forEach((a) =>
      a.addEventListener("click", () => openTarget(r.codename))
    );
    frag.appendChild(tr);
  }
  tb.appendChild(frag);
}

// ============================================================= TARGET
function initTarget() {
  $("#target-datalist").innerHTML = S.pals
    .slice()
    .sort((a, b) => a.display_name.localeCompare(b.display_name))
    .map((p) => `<option value="${p.display_name}">`)
    .join("");
  $("#target-go").addEventListener("click", () => {
    const name = $("#target-search").value.trim();
    const pal = S.pals.find((p) => p.display_name.toLowerCase() === name.toLowerCase());
    if (!pal) return toast("No Pal by that name.");
    openTarget(pal.codename);
  });
  $("#target-search").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("#target-go").click();
  });
}

function openTarget(code) {
  // switch to target tab
  $$(".tab").forEach((b) => b.classList.remove("active"));
  $$(".tabpanel").forEach((p) => p.classList.remove("active"));
  $(`.tab[data-tab="target"]`).classList.add("active");
  $("#tab-target").classList.add("active");
  $("#target-search").value = nameOf(code);
  renderTarget(code);
}

async function renderTarget(code) {
  const box = $("#target-result");
  box.innerHTML = `<div class="empty">Planning…</div>`;
  let data;
  try {
    data = await api(`/api/target/${code}`);
  } catch (e) {
    box.innerHTML = `<div class="empty">${e.message}</div>`;
    return;
  }

  if (data.reachable) {
    box.innerHTML = `
      <div class="target-head">
        <h2>${data.display_name}</h2>
        <span class="status-ok">✔ Reachable</span>
        ${verifiedBadge((S.byCode[code] || {}).verified)}
        <span class="spacer" style="flex:1"></span>
        <button class="btn ghost" id="tree-collapse">Collapse all</button>
        <button class="btn ghost" id="tree-expand">Expand all</button>
        <button class="btn primary" id="mark-bred">Mark bred ✓</button>
      </div>
      <div class="tree" id="tree-root"></div>`;
    const treeRoot = $("#tree-root");
    treeRoot.appendChild(renderTree(data.tree));
    $("#mark-bred").addEventListener("click", () => startCascade(code));
    $("#tree-collapse").addEventListener("click", () => setTreeCollapsed(treeRoot, true));
    $("#tree-expand").addEventListener("click", () => setTreeCollapsed(treeRoot, false));
  } else {
    let html = `
      <div class="target-head">
        <h2>${data.display_name}</h2>
        <span class="status-no">✘ Not reachable yet</span>
      </div>`;
    if (!data.to_catch.length) {
      html += `<div class="empty">No single Pal you can catch unlocks this target. Try expanding your roster.</div>`;
    } else {
      html += `<p class="muted" style="margin:0 0 12px">Catch any one of these to unlock ${data.display_name}:</p>`;
      html += data.to_catch
        .map(
          (s, i) => `
        <details class="catch-card" ${i === 0 ? "open" : ""}>
          <summary>
            <span class="catch-name">Catch ${s.catch_display_name}</span>
            <span class="muted">· ${s.steps} breeding step${s.steps === 1 ? "" : "s"} · rank ${s.combi_rank}</span>
          </summary>
          <div class="tree" data-tree="${i}"></div>
        </details>`
        )
        .join("");
    }
    box.innerHTML = html;
    data.to_catch.forEach((s, i) => {
      const host = box.querySelector(`.tree[data-tree="${i}"]`);
      if (host) host.appendChild(renderTree(s.tree));
    });
  }
}

function renderTree(node) {
  const ul = document.createElement("ul");
  ul.appendChild(treeLi(node));
  return ul;
}

// Number of breeding steps (descendant nodes) hidden when a node collapses.
function subtreeCount(node) {
  if (!node.parents || !node.parents.length) return 0;
  let n = 0;
  for (const p of node.parents) n += 1 + subtreeCount(p);
  return n;
}

function applyCollapsed(li, collapsed) {
  li.classList.toggle("collapsed", collapsed);
  const node = li.querySelector(":scope > .node");
  if (!node) return;
  const caret = node.querySelector(".caret");
  const countEl = node.querySelector(".hidden-count");
  if (caret) caret.textContent = collapsed ? "▸" : "▾";
  if (countEl) countEl.textContent = collapsed ? `+${countEl.dataset.total}` : "";
}

function treeLi(node) {
  const li = document.createElement("li");
  const cls = node.owned ? "owned" : node.to_catch ? "catch" : "";
  const tag = node.owned ? `<span class="tag">owned</span>` : node.to_catch ? `<span class="tag">catch</span>` : "";
  const rank = (S.byCode[node.codename] || {}).combi_rank;
  const hasParents = node.parents && node.parents.length;

  const div = document.createElement("div");
  div.className = "node " + cls + (hasParents ? " has-children" : "");
  const caret = hasParents
    ? `<span class="caret" title="Collapse / expand">▾</span>`
    : `<span class="caret-spacer"></span>`;
  const hidden = hasParents ? `<span class="hidden-count" data-total="${subtreeCount(node)}"></span>` : "";
  div.innerHTML = `${caret}<span class="nname">${node.display_name}</span>${tag}<span class="rk">#${rank ?? "?"}</span>${hidden}`;

  // Clicking the name re-plans that node; clicking elsewhere toggles collapse.
  div.querySelector(".nname").addEventListener("click", (e) => {
    e.stopPropagation();
    if (node.codename) openTarget(node.codename);
  });

  li.appendChild(div);

  if (hasParents) {
    const ul = document.createElement("ul");
    for (const p of node.parents) ul.appendChild(treeLi(p));
    li.appendChild(ul);

    const toggle = (e) => {
      if (e) e.stopPropagation();
      applyCollapsed(li, !li.classList.contains("collapsed"));
    };
    div.querySelector(".caret").addEventListener("click", toggle);
    div.addEventListener("click", (e) => {
      if (e.target.classList.contains("nname")) return;
      toggle(e);
    });
  }
  return li;
}

// Collapse/expand every node with children inside a tree container. When
// collapsing, the root stays open so the target and its direct parents remain
// visible.
function setTreeCollapsed(container, collapsed) {
  const lis = container.querySelectorAll("li");
  lis.forEach((li) => {
    if (li.querySelector(":scope > ul")) applyCollapsed(li, collapsed);
  });
  if (collapsed) {
    const root = container.querySelector(":scope > ul > li");
    if (root) applyCollapsed(root, false);
  }
}

// ============================================================= CASCADE
let cascadeCode = null;
async function startCascade(code) {
  cascadeCode = code;
  const data = await api(`/api/target/${code}/complete`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ commit: false }),
  });
  const list = $("#cascade-list");
  $("#cascade-title").textContent = `Mark bred: ${nameOf(code)}`;
  if (!data.candidates.length) {
    list.innerHTML = `<div class="muted">Every Pal in this tree is already owned. Confirm to mark ${nameOf(code)} as bred.</div>`;
  } else {
    list.innerHTML = data.candidates
      .map(
        (c) => `
      <label class="cascade-item">
        <input type="checkbox" value="${c.codename}" checked />
        <span>${c.display_name}</span>
        <span class="muted" style="margin-left:auto">#${(S.byCode[c.codename] || {}).combi_rank ?? "?"}</span>
      </label>`
      )
      .join("");
  }
  $("#cascade-all").checked = true;
  $("#cascade-backdrop").classList.remove("hidden");
}

function initCascade() {
  $("#cascade-cancel").addEventListener("click", () =>
    $("#cascade-backdrop").classList.add("hidden")
  );
  $("#cascade-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "cascade-backdrop") $("#cascade-backdrop").classList.add("hidden");
  });
  $("#cascade-all").addEventListener("change", (e) => {
    $$("#cascade-list input[type=checkbox]").forEach((c) => (c.checked = e.target.checked));
  });
  $("#cascade-confirm").addEventListener("click", async () => {
    const selected = $$("#cascade-list input[type=checkbox]:checked").map((c) => c.value);
    const data = await api(`/api/target/${cascadeCode}/complete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ commit: true, selected }),
    });
    $("#cascade-backdrop").classList.add("hidden");
    // refresh local roster from server
    const roster = await api("/api/roster");
    S.owned = new Set(roster.owned);
    S.completed = new Set(roster.completed);
    updateRosterStat();
    renderPicker();
    renderTarget(cascadeCode);
    toast(`Added ${data.added.length} Pal(s). Now reachable: ${data.reachable_count}.`);
  });
}

// ============================================================= BOOT
async function boot() {
  const [palData, roster] = await Promise.all([api("/api/pals"), api("/api/roster")]);
  S.pals = palData.pals;
  S.workKeys = palData.work_keys;
  S.byCode = Object.fromEntries(S.pals.map((p) => [p.codename, p]));
  S.owned = new Set(roster.owned);
  S.completed = new Set(roster.completed);

  initTabs();
  initPicker();
  initReachable();
  initTarget();
  initCascade();
  updateRosterStat();
}

boot().catch((e) => {
  document.body.innerHTML = `<div class="empty">Failed to load: ${e.message}</div>`;
});
