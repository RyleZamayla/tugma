/* Tugma (Paluwagan reconciler) – window UI. Talks to Python through window.pywebview.api. */
"use strict";

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
const content = () => $("#content");
const S = {
  page: "files", matchTab: "overview", lastReview: "suggestions", lastDone: "matched", member: null, q: "",
  memberId: null, memTab: "list", loanTab: "open", coop: null,
  items: {}, cards: {}, files: null, counts: null,
  f: {}, facets: null, moreFilters: false,
};
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function cents(s) {                     // "1234.50" -> 123450 (exact for these sizes)
  const neg = String(s).trim().startsWith("-");
  const [a, b = ""] = String(s).replace("-", "").split(".");
  const v = parseInt(a || "0", 10) * 100 + parseInt((b + "00").slice(0, 2), 10);
  return neg ? -v : v;
}
function pesoC(c, sign = false) {
  const neg = c < 0, abs = Math.abs(c);
  const whole = Math.floor(abs / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const txt = "₱" + whole + "." + String(abs % 100).padStart(2, "0");
  return (neg ? "−" : sign && c > 0 ? "+" : "") + txt;
}
const peso = (s, sign = false) => pesoC(cents(s), sign);
function d(iso) {
  if (!iso) return "";
  const [y, m, dd] = iso.split("-").map(Number);
  return `${dd} ${MONTHS[m - 1]} ${y}`;
}
function range(a, b) {
  if (!a) return "";
  const [ya, ma] = a.split("-").map(Number), [yb, mb] = b.split("-").map(Number);
  const da = Number(a.slice(8)), db = Number(b.slice(8));
  if (ya === yb) return `${da} ${MONTHS[ma - 1]} – ${db} ${MONTHS[mb - 1]} ${yb}`;
  return `${d(a)} – ${d(b)}`;
}
function daysBetween(a, b) { return Math.round((new Date(b) - new Date(a)) / 864e5) + 1; }
function plural(n, one, many) { return `${n.toLocaleString()} ${n === 1 ? one : (many || one + "s")}`; }

async function call(name, ...args) {
  const r = await window.pywebview.api[name](...args);
  if (r && r.error) { toast(r.error, "bad"); throw new Error(r.error); }
  return r;
}
function toast(text, kind = "") {
  const t = document.createElement("div");
  t.className = "toast " + kind;
  t.textContent = text;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), kind === "bad" ? 9000 : 5000);
}
function setTitle(t, sub = "") { $("#title").textContent = t; $("#subtitle").textContent = sub; }

const ICONS = {
  coop: '<path d="M3 10.5L12 4l9 6.5"/><path d="M5 9.5V20h14V9.5"/><path d="M10 20v-5h4v5"/>',
  loans: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.6"/><path d="M6 9.5v5M18 9.5v5"/>',
  matching: '<path d="M7 7h10M7 7l3-3M7 7l3 3"/><path d="M17 17H7M17 17l-3-3M17 17l-3 3"/>',
  entries: '<path d="M8 6h12M8 12h12M8 18h12"/><path d="M4 6h.01M4 12h.01M4 18h.01"/>',
  release: '<path d="M4 6h11M4 12h8M4 18h5"/><path d="M17 10v10M14 17l3 3 3-3"/>',
  audit: '<path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.3-7.5 9.5-4.3-1.2-7.5-4.9-7.5-9.5V6z"/><path d="M8.8 12l2.2 2.2 4.4-4.4"/>',
  files: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  summary: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  review: '<path d="M9 11l3 3 8-8"/><path d="M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/>',
  done: '<path d="M4 7h16M4 12h16M4 17h10"/>',
  checks: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12.5l2 2 4-4M8 17h3"/>',
  members: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6"/>',
  names: '<path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
  help: '<circle cx="12" cy="12" r="9.5"/><path d="M9.3 9a2.8 2.8 0 0 1 5.4 1c0 2-2.7 2.5-2.7 4"/><path d="M12 17.5h.01"/>',
};
document.querySelectorAll(".nav").forEach(n => {
  n.querySelector(".ico").innerHTML =
    `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${ICONS[n.dataset.page]}</svg>`;
});

// ------------------------------------------------------------------ navigation
const PAGES = {};
const home = () => (S.files && S.files.coop && S.files.coop.db) ? "coop" : "matching";
async function go(page, opts = {}) {
  if (page === "search" && S.page !== "search") {
    S.beforeSearch = { page: S.page, matchTab: S.matchTab };
    S.searchPinned = !!opts.pinned;           // opened on purpose (sidebar / filters), not just by typing
  }
  delete opts.pinned;
  if (page !== "search") $("#q").value = "";      // leaving search: the box shouldn't look active
  if (page === "search" && opts.q === undefined) S.q = $("#q").value.trim();
  S.page = page;
  Object.assign(S, opts);
  document.querySelectorAll(".nav").forEach(n => n.classList.toggle("on", n.dataset.page === page));
  try {
    await PAGES[page]();
  } catch (e) {
    console.error(e);
  }
}
document.querySelectorAll(".nav").forEach(n => n.addEventListener("click", () => go(n.dataset.page, { pinned: true })));

async function refreshBadges() {
  try {
    const f = await call("files");
    S.files = f;
    const missing = f.periods.filter(p => p.status === "missing").length;
    const b = $("#b-files");
    b.classList.toggle("hidden", !(missing || !f.ready));
    b.classList.add("hot");
    b.textContent = !f.ready ? "!" : missing;
    if (f.ready) {
      S.facets = await call("facets");
      const s = await call("summary");
      S.counts = s.counts;
      const n = s.counts.suggestions + s.counts.check + s.counts.bank + s.counts.sheet;
      const rb = $("#b-match");
      rb.textContent = n.toLocaleString();
      rb.classList.toggle("hidden", !n);
      rb.classList.toggle("hot", n > 0);
      $("#subtitle").dataset.period = range(s.start, s.end);
    }
    const lb = $("#b-loans"), rb2 = $("#b-rel");
    lb.classList.add("hidden"); rb2.classList.add("hidden");
    if (f.coop && f.coop.db) {
      const c = S.coop = await call("coop");
      const od = c.loans ? c.loans.overdue : 0;
      lb.textContent = od;
      lb.classList.toggle("hidden", !od);
      lb.classList.toggle("hot", od > 0);
      rb2.textContent = c.requestsWaiting || 0;
      rb2.classList.toggle("hidden", !c.requestsWaiting);
    }
  } catch (e) { /* toast already shown */ }
}

// ------------------------------------------------------------------ files page
PAGES.files = async function () {
  setTitle("Your files", "BPI statements, the Paluwagan workbook and the coop records");
  const f = S.files = await call("files");
  const bk = (await call("backups")).backups;
  const st = f.statements, wb = f.workbook;
  const stOk = st.some(s => !s.error);
  const wbOk = wb && !wb.error;
  const coop = f.coop || { db: false };

  const stRows = st.length ? st.map(s => s.error ? `
      <tr><td colspan="3"><b>${esc(s.file)}</b><div class="small" style="color:var(--bad)">${esc(s.error)}</div></td>
      <td class="r"><button class="btn sm ghost danger" data-act="rmStmt" data-name="${esc(s.file)}">Remove</button></td></tr>` : `
      <tr><td><b>${range(s.start, s.end)}</b><div class="small muted">${esc(s.file)} · account ${esc(s.account)}</div></td>
      <td class="num">${plural(s.lines, "transaction")}</td>
      <td>${s.problems.length ? `<span class="pill bad" title="${esc(s.problems.join("\n"))}">Doesn't add up – check it</span>`
        : `<span class="pill good">✓ Matches BPI's totals</span>`}</td>
      <td class="r"><button class="btn sm ghost danger" data-act="rmStmt" data-name="${esc(s.file)}">Remove</button></td></tr>`).join("")
    : `<tr><td colspan="4" class="muted" style="padding:18px 10px">No statements yet.</td></tr>`;

  const accWarn = f.accounts.length > 1
    ? `<div class="gap missing" style="margin-top:12px"><div class="txt">These statements are for <b>different accounts</b> (${f.accounts.map(esc).join(", ")}). Only add statements for the paluwagan account.</div></div>` : "";

  content().innerHTML = `<div class="page">
    ${f.homeNote ? `<div class="gap missing" style="margin-bottom:18px"><div class="txt"><b>Where your data is kept:</b> ${esc(f.homeNote)}
      <div class="small muted" style="margin-top:4px">${esc(f.folder)}</div></div></div>` : ""}
    <div class="card"><div class="hd"><h2>Share with others</h2>
      <div class="right btns"><button class="btn" data-act="backupImport" ${adm()}>Import a backup…</button>
        <button class="btn primary" data-act="backupExport" ${adm()}>Export a backup…</button></div></div>
      <div class="bd"><p class="lead" style="margin:0">One password-protected file with everything: the coop records, the matching decisions, the statements and the workbook.
        Send it to another officer and they <b>import</b> it into Tugma. Each of you can keep working; importing merges the changes,
        and if you both changed the same record, Tugma shows you both versions and you choose. Your data is backed up before every import.</p></div></div>

    ${peopleCard()}

    <div class="card"><div class="hd"><span class="step ${stOk ? "done" : ""}">1</span><h2>BPI bank statements</h2>
      <div class="right"><button class="btn primary" data-act="pickStmts">Add statements…</button></div></div>
      <div class="bd"><p class="lead">Add <b>every</b> statement PDF for the account, so every date in the sheet can be checked.
        You can pick several at once. Each one is checked against the totals BPI prints on it.</p>
        <table class="t"><thead><tr><th>Period</th><th>Size</th><th>Check</th><th></th></tr></thead><tbody>${stRows}</tbody></table>
        ${accWarn}
      </div></div>

    <div class="card"><div class="hd"><span class="step ${wbOk || f.bookOnDisk ? "done" : ""}">2</span><h2>Paluwagan workbook</h2>
      <div class="right"><button class="btn ${wbOk || f.bookOnDisk ? "" : "primary"}" data-act="pickWb">${f.bookOnDisk ? "Choose a newer copy…" : "Choose workbook…"}</button></div></div>
      <div class="bd"><p class="lead">${coop.db ? `Only needed to import the coop records again. The app now keeps the entries itself.`
        : `The Excel file with the <b>${esc(f.sheet)}</b> sheet, where the admins log every deposit and withdrawal. Choose it again whenever it has been updated.`}</p>
        ${wb && !wb.db ? (wb.error ? `<div class="gap missing"><div class="txt"><b>${esc(wb.name)}</b>: ${esc(wb.error)}</div></div>`
          : `<div class="target"><div class="grow"><b>${esc(wb.name)}</b><div class="small muted">${plural(wb.rows, "entry", "entries")} on the ${esc(f.sheet)} sheet · ${range(wb.first, wb.last)}</div></div><span class="pill good">✓ Ready</span></div>`)
        : f.bookOnDisk ? `<div class="target"><div class="grow"><b>${esc(f.bookOnDisk)}</b><div class="small muted">in the workspace</div></div></div>`
        : `<div class="muted">No workbook in the workspace.</div>`}
        <div class="drop">Or drag statement PDFs and the workbook from Finder or File Explorer and drop them anywhere in this window.</div>
      </div></div>

    <div class="card"><div class="hd"><span class="step ${coop.db ? "done" : ""}">3</span><h2>Coop records</h2>
      <div class="right"><button class="btn ${coop.db ? "" : "primary"}" data-act="importWb" ${f.bookOnDisk ? adm() : "disabled"}>${coop.db ? "Import again…" : "Import the workbook…"}</button></div></div>
      <div class="bd">${coop.db ? `<div class="target"><div class="grow"><b>Coop records ${esc(coop.year)}</b>
          <div class="small muted">Imported from ${esc(coop.from)} on ${d((coop.at || "").slice(0, 10))}${wb && wb.db ? ` · ${plural(wb.rows, "entry", "entries")} · ${range(wb.first, wb.last)}` : ""}</div></div>
          <span class="pill good">✓ In use</span></div>
        <p class="small muted" style="margin:10px 0 0">Importing again replaces the records with the workbook's current contents. The current records are saved as a backup first.</p>`
      : `<p class="lead" style="margin:0">Copy the members, savings, loans and every entry from the workbook into the app. You'll see a report of anything that
          doesn't add up before anything is saved. After that, the Coop summary, Loans and Members pages work from these records.</p>`}</div></div>

    <div class="card"><div class="hd"><span class="step ${f.periods.some(p => p.status === "missing") ? "" : "done"}">4</span><h2>Which dates have a statement</h2></div>
      <div class="bd">${coverageHtml(f)}</div></div>

    <div class="btns" style="justify-content:flex-end;margin-bottom:18px">
      <button class="btn good" data-act="toSummary" ${f.ready || coop.db ? "" : "disabled"}>${coop.db ? "Go to the Coop summary →" : "Go to Bank matching →"}</button>
    </div>

    ${startOverHtml(bk)}
  </div>`;
};

function peopleCard() {
  const w = S.who || {};
  if (!w.db) return "";
  const me = (w.users || []).find(u => u.name === w.user);
  const can = isAdmin();
  const rows = (w.users || []).map(u => `<tr><td><b>${esc(u.name)}</b>${u.name === w.user ? ' <span class="muted small">(you)</span>' : ""}</td>
      <td>${u.role === "sysadmin" ? `<span class="pill info">${esc(u.roleLabel)}</span>` : esc(u.roleLabel)}</td>
      <td class="small muted">${u.role === "sysadmin" ? "Password" : u.pin ? "PIN" : "No PIN"}</td>
      <td class="r nw">${can ? `<button class="btn sm" data-act="userRole" data-id="${u.id}">Change role…</button>
        ${u.role !== "sysadmin" && u.pin ? `<button class="btn sm" data-act="userClearPin" data-id="${u.id}">Reset PIN…</button>` : ""}` : ""}</td></tr>`).join("");
  return `<div class="card"><div class="hd"><h2>People using Tugma</h2>
      <div class="right btns">${me ? `<button class="btn" data-act="myPin">Change my ${secretWord(me.role)}…</button>` : ""}
        <button class="btn" data-act="userAdd" ${adm()}>Add someone…</button></div></div>
    <div class="bd"><p class="lead" style="margin:0 0 10px">${w.hasAdmin
      ? "The System Administrator adds people and sets what they can do. Only they can share or replace the data, change the release rules, void records and release someone on hold."
      : "Nobody is the System Administrator yet, so everyone can do everything. Make someone the System Administrator to limit who can share or replace the data, change the release rules, void records and release someone on hold."}</p>
      <table class="t"><thead><tr><th>Name</th><th>Role</th><th>Sign-in</th><th></th></tr></thead><tbody>${rows}</tbody></table>
      ${adminNote("add people, change roles or reset a PIN")}</div></div>`;
}
const ROLE_HELP = { officer: "Officer", admin: "Admin (collects and logs money)", sysadmin: "System Administrator (full access)" };
function roleSelect(id, sel) {
  return `<select class="f" id="${id}">${Object.entries(ROLE_HELP).map(([v, l]) => `<option value="${v}" ${v === sel ? "selected" : ""}>${l}</option>`).join("")}</select>`;
}
async function userAddForm() {
  if (!await needUser()) return;
  modal({
    title: "Add someone who uses Tugma", ok: "Add",
    body: `<label class="f">Name</label><input class="f" id="u-name" autocomplete="off">
      <label class="f">Role</label>${roleSelect("u-role", "officer")}
      <label class="f" id="u-pin-l">PIN (optional, 4 digits)</label><div id="u-pin-box">${secretInput("u-pin", "officer")}</div>
      <p class="small muted" style="margin:10px 0 0">A System Administrator signs in with a password. Tell them the password in person, not in the group chat.</p>`,
    onOk: async () => {
      await call("add_user", $("#u-name").value.trim(), $("#u-role").value, $("#u-pin").value);
      toast("Added. It's in the audit log.", "good");
      await afterChange();
    },
  });
  $("#u-role").addEventListener("change", () => {
    const r = $("#u-role").value;
    $("#u-pin-l").textContent = r === "sysadmin" ? "Password (8 or more characters)" : "PIN (optional, 4 digits)";
    $("#u-pin-box").innerHTML = secretInput("u-pin", r);
  });
}
async function userRoleForm(id) {
  if (!await needUser()) return;
  const u = S.who.users.find(x => x.id === id);
  modal({
    title: `Change what ${esc(u.name)} can do`, ok: "Change role",
    body: `<label class="f">Role</label>${roleSelect("u-role", u.role)}
      <div id="u-pw" class="hidden"><label class="f">Their password <span class="muted">(8 or more characters)</span></label>${secretInput("u-pin", "sysadmin")}</div>
      ${reasonField("Why?")}`,
    onOk: async () => {
      await call("user_role", id, $("#u-role").value, $("#f-reason").value, ($("#u-pin") || {}).value || "");
      toast("Role changed. It's in the audit log.", "good");
      await afterChange();
    },
  });
  const pw = () => $("#u-pw").classList.toggle("hidden", !($("#u-role").value === "sysadmin" && u.role !== "sysadmin"));
  $("#u-role").addEventListener("change", pw); pw();
}
async function userClearPinForm(id) {
  if (!await needUser()) return;
  const u = S.who.users.find(x => x.id === id);
  modal({
    title: `Reset ${esc(u.name)}'s PIN?`, ok: "Reset PIN", danger: true,
    body: `<p style="margin:0 0 10px">They can sign in without a PIN and then set a new one.</p>${reasonField("Why?")}`,
    onOk: async () => {
      await call("clear_pin", id, $("#f-reason").value);
      toast("PIN reset. It's in the audit log.", "good");
      await afterChange();
    },
  });
}
async function myPinForm() {
  if (!await needUser()) return;
  const me = S.who.users.find(x => x.name === S.who.user), w = secretWord(me.role);
  modal({
    title: `Change my ${w}`, ok: `Change ${w}`,
    body: `${me.pin ? `<label class="f">Current ${w}</label>${secretInput("p-old", me.role, " ")}` : ""}
      <label class="f">New ${w} ${me.role === "sysadmin" ? '<span class="muted">(8 or more characters)</span>' : '<span class="muted">(4 digits; leave empty for none)</span>'}</label>${secretInput("p-new", me.role)}
      <label class="f">Type it again</label>${secretInput("p-new2", me.role, " ")}`,
    onOk: async () => {
      if ($("#p-new").value !== $("#p-new2").value) { toast(`The two ${w}s don't match.`, "bad"); return false; }
      await call("change_pin", ($("#p-old") || {}).value || "", $("#p-new").value);
      toast(`Your ${w} is changed.`, "good");
      await afterChange();
    },
  });
}

function startOverHtml(bk) {
  const rows = bk.length ? bk.map(b => {
    const [day, time] = b.name.split(" ");
    const label = b.name.includes(" – ") ? b.name.split(" – ").slice(1).join(" – ") : "";
    const what = [b.statements ? plural(b.statements, "statement") : "", b.workbooks.length ? b.workbooks.map(esc).join(", ") : "",
      b.database ? "coop records" : "",
      plural(b.decisions, "decision")].filter(Boolean).join(" · ");
    return `<tr><td><b>${d(day)}</b> <span class="muted">${time ? time.slice(0, 2) + ":" + time.slice(2, 4) + ":" + time.slice(4, 6) : ""}</span>
        ${label ? `<div class="small muted">${esc(label)}</div>` : ""}</td><td class="small">${what}</td>
      <td class="r"><button class="btn sm" data-act="restore" data-name="${esc(b.name)}" ${adm()}>Restore</button></td></tr>`;
  }).join("") : `<tr><td colspan="3" class="muted">No backups yet. One is made every time you start over.</td></tr>`;
  return `<div class="card"><div class="hd"><h2>Start over</h2></div><div class="bd">
    <p class="lead">Begin again whenever you like. Nothing is deleted: what's here now is saved as a backup first, and you can restore it below.</p>
    <div class="btns">
      <button class="btn" data-act="startOver" data-files="0" ${adm()}>Clear my decisions…</button>
      <button class="btn danger" data-act="startOver" data-files="1" ${adm()}>Start over completely…</button>
    </div>
    ${adminNote("start over or restore a backup")}
    <h3 style="font-size:14px;margin:20px 0 6px">Backups</h3>
    <table class="t"><thead><tr><th style="width:240px">When</th><th>What's in it</th><th></th></tr></thead><tbody>${rows}</tbody></table>
  </div></div>`;
}

function coverageHtml(f) {
  const ps = f.periods;
  if (!ps.length) return `<p class="lead">Add the statements and the workbook to see which dates are covered.</p>`;
  const total = daysBetween(ps[0].start, ps[ps.length - 1].end);
  const label = { covered: "Statements", unavailable: "Not from BPI", missing: "Missing", after: "Next statement" };
  const segs = ps.map(p => {
    const w = Math.max(daysBetween(p.start, p.end) / total * 100, 0.8);
    return `<div class="seg-${p.status}" style="width:${w}%" title="${esc(label[p.status])}: ${range(p.start, p.end)}">${w > 11 ? esc(label[p.status]) : ""}</div>`;
  }).join("");
  const gaps = ps.filter(p => p.status !== "covered").map(p => {
    const rows = p.rows ? `${plural(p.rows, "sheet entry", "sheet entries")} (${peso(p.in)} in, ${peso(p.out)} out)` : "no sheet entries";
    if (p.status === "missing") return `<div class="gap missing"><div class="txt"><b>No statement for ${range(p.start, p.end)}.</b>
        ${p.rows ? `${rows} on these dates can't be checked.` : "There are no sheet entries on these dates."}</div>
        <button class="btn sm" data-act="pickStmts">Add the statement</button>
        <button class="btn sm" data-act="markUnav" data-start="${p.start}" data-end="${p.end}">BPI can't provide it</button></div>`;
    if (p.status === "unavailable") return `<div class="gap unavailable"><div class="txt"><b>${range(p.start, p.end)}: no statement from BPI.</b>
        “${esc(p.reason)}”. ${p.rows ? `${rows} won't be checked against the bank.` : ""}</div></div>`;
    return `<div class="gap after"><div class="txt"><b>After your latest statement (${range(p.start, p.end)}).</b>
        ${p.rows ? `${rows} will be checked when you add the next statement.` : ""}</div></div>`;
  }).join("");
  const unav = f.unavailable.length ? f.unavailable.map(u => `<tr><td><b>${range(u.start, u.end)}</b></td><td>${esc(u.reason)}</td>
      <td class="r"><button class="btn sm ghost" data-act="unmarkUnav" data-start="${u.start}" data-end="${u.end}">Remove</button></td></tr>`).join("")
    : `<tr><td colspan="3" class="muted">None. If BPI tells you they can't generate a statement, record it here.</td></tr>`;
  return `<p class="lead">Green dates are checked against the bank. Sheet entries on dates without a statement can't be checked.</p>
    <div class="timeline">${segs}</div>
    <div class="tl-axis"><span>${d(ps[0].start)}</span><span>${d(ps[ps.length - 1].end)}</span></div>
    <div class="legend"><span><i class="seg-covered"></i>Statement added</span><span><i class="seg-missing"></i>Missing – please add</span>
      <span><i class="seg-unavailable"></i>BPI can't provide</span><span><i class="seg-after"></i>After your latest statement</span></div>
    <div class="gaps">${gaps}</div>
    <h3 style="font-size:14px;margin:22px 0 6px">Statements BPI can't provide</h3>
    <table class="t"><thead><tr><th style="width:240px">Dates</th><th>Reason</th><th></th></tr></thead><tbody>${unav}</tbody></table>
    <div style="margin-top:10px"><button class="btn sm" data-act="markUnav">Add dates BPI can't provide…</button></div>`;
}

// ------------------------------------------------------------------ summary page
async function matchOverview() {
  const s = await call("summary");
  if (s.notReady) return notReady();
  S.counts = s.counts;
  setTitle("Bank matching", `${range(s.start, s.end)} · ${plural(s.statements, "statement")} · ${s.workbook}`);
  const gap = cents(s.gap);
  const agree = gap === 0;
  const pct = s.sheetRows ? Math.round(s.sheetFound / s.sheetRows * 100) : 0;
  const pctSet = s.sheetRows ? Math.round(s.sheetSetAside / s.sheetRows * 100) : 0;
  const c = s.counts;
  const left = c.suggestions + c.check + c.bank + c.sheet;

  const parts = s.parts.map(p => {
    const v = cents(p.amount);
    return `<tr class="${p.target ? "click" : ""}" data-act="${p.target ? "openList" : ""}" data-target="${p.target}">
      <td><div class="t1">${esc(p.title)}</div><div class="t2">${esc(p.explain)}</div></td>
      <td class="amt num"><b>${pesoC(v, true)}</b><span class="sideword">${v > 0 ? "bank higher" : "sheet higher"}</span></td></tr>`;
  }).join("");

  const outside = s.outside.map(p => {
    const txt = p.status === "unavailable" ? `no statement from BPI (“${esc(p.reason)}”)`
      : p.status === "missing" ? `<b style="color:var(--bad)">statement missing</b>` : "after your latest statement";
    return `<li>${range(p.start, p.end)}: ${plural(p.rows, "entry", "entries")}, ${txt}</li>`;
  }).join("");

  const months = s.months.map(m => `<tr>
      <td><b>${MONTHS_LONG[Number(m.month.slice(5)) - 1]} ${m.month.slice(0, 4)}</b></td>
      <td class="r num">${peso(m.bankIn)}</td><td class="r num">${peso(m.sheetIn)}</td>
      <td class="r num">${peso(m.bankOut)}</td><td class="r num">${peso(m.sheetOut)}</td>
      <td class="r num">${cents(m.openBank) ? peso(m.openBank) : '<span class="muted">–</span>'}</td>
      <td class="r num">${cents(m.openSheet) ? peso(m.openSheet) : '<span class="muted">–</span>'}</td></tr>`).join("");

  content().innerHTML = `<div class="page">${matchGroups("overview", s.counts)}
    ${s.verified ? "" : `<div class="gap missing" style="margin-bottom:18px"><div class="txt"><b>A statement didn't read correctly.</b> ${s.problems.map(esc).join("<br>")}</div>
      <button class="btn sm" data-act="goFiles">Check files</button></div>`}
    <div class="card hero">
      <div class="mark ${agree ? "good" : "warn"}">${agree ? "✓" : "≠"}</div>
      <div><h2>${agree ? "The sheet and the bank agree." : `The sheet and the bank are ${pesoC(Math.abs(gap))} apart.`}</h2>
      <p>From ${d(s.start)} to ${d(s.end)} the bank balance went from ${peso(s.opening)} to ${peso(s.closing)},
        a change of <b>${peso(s.bankNet, true)}</b>. Over the same dates the sheet's deposits minus withdrawals come to
        <b>${peso(s.sheetNet, true)}</b>. ${agree ? "" : "The list below shows where the difference comes from."}</p></div>
    </div>

    <div class="tiles">
      <div class="card tile"><div class="k">Sheet entries found in the bank</div>
        <div class="v num">${s.sheetFound.toLocaleString()} <span class="muted" style="font-size:15px">of ${s.sheetRows.toLocaleString()}</span></div>
        <div class="bar"><i style="width:${pct}%;background:var(--good)"></i><i style="width:${pctSet}%;background:#b9c2ce"></i></div>
        <div class="d">${pct}% matched${s.sheetSetAside ? `, ${pctSet}% set aside by you` : ""}.</div></div>
      <div class="card tile"><div class="k">Still to review</div>
        <div class="v num">${left.toLocaleString()}</div>
        <div class="d">${plural(c.suggestions, "possible match", "possible matches")} to confirm ·
          ${plural(c.check, "automatic match", "automatic matches")} to check ·
          ${plural(c.bank, "bank transaction")} not in the sheet · ${plural(c.sheet, "sheet entry", "sheet entries")} not in the bank</div>
        <div style="margin-top:10px"><button class="btn primary sm" data-act="toReview">Start reviewing →</button></div></div>
      <div class="card tile"><div class="k">Not checked</div>
        <div class="v num">${s.outside.reduce((a, p) => a + p.rows, 0).toLocaleString()}</div>
        <div class="d">sheet entries on dates with no statement.${outside ? `<ul class="help-list small">${outside}</ul>` : ""}</div>
        ${s.outside.some(p => p.status === "missing") ? `<div style="margin-top:6px"><button class="btn sm" data-act="goFiles">Fix in Files</button></div>` : ""}</div>
    </div>

    <div class="card"><div class="hd"><h2>Where the difference comes from</h2></div>
      <div class="bd"><table class="why">
        <tr class="head"><td>Bank balance change</td><td class="amt num">${peso(s.bankNet, true)}</td></tr>
        <tr class="head"><td>Sheet change (deposits − withdrawals)</td><td class="amt num">${peso(s.sheetNet, true)}</td></tr>
        ${parts}
        <tr class="total"><td>Difference (bank − sheet)</td><td class="amt num">${peso(s.gap, true)}</td></tr>
      </table><p class="small muted" style="margin:10px 0 0">Click a line to see the transactions behind it. The lines always add up exactly to the difference.</p></div></div>

    ${holderHtml(s.holder, s.fund)}

    <div class="card"><div class="hd"><h2>Month by month</h2></div>
      <div class="bd" style="padding-top:8px"><table class="t"><thead><tr><th>Month</th><th class="r">Bank in</th><th class="r">Sheet in</th>
        <th class="r">Bank out</th><th class="r">Sheet out</th><th class="r">Bank, not in sheet</th><th class="r">Sheet, not in bank</th></tr></thead>
        <tbody>${months}</tbody></table></div></div>
  </div>`;
}

function holderHtml(h, f) {
  const net = cents(h.net);
  const none = !h.lines && !h.merchantLines;
  const netText = net > 0 ? "The holder put in more of their own money than they took out, so this much of the bank balance is theirs."
    : net < 0 ? "The holder took out more of their own money than they put in. Unless there's another explanation, the difference came out of paluwagan money."
    : none ? "Nothing is marked yet." : "What the holder put in and took out cancels out.";
  const holder = `<div class="card"><div class="hd"><h2>Account holder's own money</h2></div><div class="bd">
    <p class="small muted" style="margin:0 0 10px">This account also carries the account holder's personal money. Mark bank lines as
      <span class="pill holder">Account holder's own</span> with the <b>Holder's own</b> button, or say which bank names are the holder on the
      <a href="#" data-act="goNames">Members → Bank names</a> page. Those lines are kept out of the matching.</p>
    <table class="kv">
      <tr class="click" data-act="openList" data-target="personal"><td>Put in by the holder<div class="small muted">${plural(h.marked, "line")} marked by you · ${plural(h.byName, "line")} under the holder's own name</div></td><td class="amt num">${peso(h.in)}</td></tr>
      <tr class="click" data-act="openList" data-target="personal"><td>Taken out by the holder</td><td class="amt num">${pesoC(-cents(h.out))}</td></tr>
      ${h.merchantIsPersonal ? `<tr class="click" data-act="openList" data-target="personal"><td>Card and shop payments<div class="small muted">${plural(h.merchantLines, "'Payment to Merchant' debit")}</div></td><td class="amt num">${pesoC(-cents(h.merchant))}</td></tr>` : ""}
      <tr class="total"><td>Holder's net</td><td class="amt num">${peso(h.net, true)}</td></tr>
    </table>
    <p class="small" style="margin:10px 0 0">${netText}</p>
    <label class="toggle"><input type="checkbox" data-act="merchantToggle" ${h.merchantIsPersonal ? "checked" : ""}>
      Count 'Payment to Merchant' (card and shop) debits as the holder's own spending</label>
    ${h.names.length ? `<p class="small muted" style="margin:8px 0 0">Holder's names on the bank: ${h.names.map(esc).join(", ")}</p>` : ""}
  </div></div>`;
  if (!f) return holder;
  const diff = cents(f.diff);
  const fund = `<div class="card"><div class="hd"><h2>Does the bank hold what the sheet says?</h2></div><div class="bd">
    <table class="kv">
      <tr><td>Bank balance on ${d(f.end)}</td><td class="amt num">${peso(f.closing)}</td></tr>
      <tr class="sub"><td>Take away the holder's own money (net)</td><td class="amt num">${pesoC(-cents(f.holder_net), true)}</td></tr>
      <tr><td><b>Bank, without the holder's money</b></td><td class="amt num"><b>${peso(f.in_bank)}</b></td></tr>
      <tr><td>The sheet's balance on ${d(f.end)}<div class="small muted">every Trans row up to that day</div></td><td class="amt num">${peso(f.sheet_end)}</td></tr>
      <tr class="total"><td>${diff < 0 ? "Bank holds less than the sheet says" : diff > 0 ? "Bank holds more than the sheet says" : "They agree"}</td><td class="amt num">${peso(f.diff, true)}</td></tr>
    </table>
    <p class="small muted" style="margin:10px 0 0">They were already ${pesoC(Math.abs(cents(f.start_diff)))} apart on ${d(f.start)}: the bank opened at ${peso(f.opening)}
      and the sheet showed ${peso(f.sheet_start)} the day before. The rest is in "Where the difference comes from" above, mostly sheet entries
      the bank doesn't show (cash kept by an admin, or never deposited) and bank money nobody logged.</p>
    <p class="small muted" style="margin:6px 0 0">This only compares totals. It doesn't prove where any money went, so check the individual items before drawing conclusions.</p>
  </div></div>`;
  return `<div class="two">${holder}${fund}</div>`;
}

function notReady() {
  setTitle("Almost there", "");
  content().innerHTML = `<div class="page"><div class="card"><div class="empty"><div class="big">📄</div>
    Add the BPI statements, and the Paluwagan workbook or the coop records, first.<div style="margin-top:14px">
    <button class="btn primary" data-act="goFiles">Go to Files</button></div></div></div></div>`;
}

// ------------------------------------------------------------------ item rendering
function rowHtml(x, opts = {}) {
  S.items[x.id] = x;
  const isBank = x.side === "bank";
  const title = isBank
    ? (x.name ? `${x.dir === "in" ? "From" : "To"} ${esc(x.name)}` : esc(x.what))
    : `${esc(x.name || "(no member)")}<span class="tsub"> · ${esc(x.what)}</span>`;
  const l2 = isBank
    ? `${x.name ? esc(x.what) + " · " : ""}BPI: “${esc(x.bankText)}${x.details ? " " + esc(x.details) : ""}”`
    : `Logged${x.admin ? " by " + esc(x.admin) : ""}${x.sheetNote ? " · “" + esc(x.sheetNote) + "”" : ""}`;
  const pillCls = { matched: "good", linked: "good", suggested: "info", "unmatched-bank": "warn", "unmatched-sheet": "warn",
    ignored: "", "pass-through": "info", "bank charge": "", "no statement": "", unavailable: "", "transfer charges": "",
    personal: "holder" }[x.status];
  let l3 = "";
  if (x.partners && x.partners.length) {
    l3 += `<div class="ri-note">↔ ${x.partners.map(p => p.side === "bank"
      ? `bank ${d(p.date)} ${peso(p.amount)}${p.name ? " " + esc(p.name) : ""}`
      : `${p.row ? "sheet row " + p.row : "entry " + esc(p.id)}, ${esc(p.name)} ${esc(p.what)} ${peso(p.amount)}`).join("; ")}</div>`;
  }
  if (x.reason) l3 += `<div class="ri-note">${x.status === "ignored" ? "Set aside: " : x.status === "personal" ? "Account holder's own: " : ""}${esc(x.reason)}</div>`;
  if (x.note) l3 += `<div class="ri-note"><span class="notebox">Note: ${esc(x.note)}</span></div>`;
  const acts = [];
  if (["unmatched-bank", "unmatched-sheet", "suggested", "pass-through"].includes(x.status)) {
    acts.push(`<button class="btn sm primary" data-act="match" data-id="${x.id}">Find match</button>`);
    acts.push(`<button class="btn sm" data-act="setAside" data-id="${x.id}">Set aside</button>`);
    if (isBank) acts.push(`<button class="btn sm" data-act="personal" data-id="${x.id}" title="The account holder's personal money, not paluwagan">Holder's own</button>`);
  }
  if (x.status === "personal" && x.kind !== "merchant") acts.push(`<button class="btn sm" data-act="match" data-id="${x.id}">Find match</button>`);
  if (x.status === "linked" || x.status === "ignored" || (x.status === "personal" && x.personalByYou))
    acts.push(`<button class="btn sm" data-act="undo" data-id="${x.id}">Undo</button>`);
  acts.push(`<button class="btn sm" data-act="note" data-id="${x.id}" title="Add a note">Note</button>`);
  const canWhy = ["unmatched-bank", "unmatched-sheet", "suggested", "pass-through"].includes(x.status);
  return `<div class="ri">
    <div class="ri-date">${x.date ? d(x.date) : esc(x.dateRaw || "")}</div>
    <div class="ri-main">
      <div class="ri-title"><span class="dir ${x.dir}">${x.dir.toUpperCase()}</span><span class="t">${title}</span>
        ${opts.noPill ? "" : `<span class="pill ${pillCls}">${esc(x.statusText)}</span>`}</div>
      <div class="ri-sub">${l2}</div>${l3}
      <div class="ri-links">${x.ref ? refHtml(x) : ""}
        ${canWhy ? `<button class="lnk" data-act="why" data-id="${x.id}">Why no match? ▾</button>` : ""}
        <button class="lnk" data-act="copyRef" data-id="${x.id}">${ic("copy", 12)}Copy</button></div>
      <div class="why-panel hidden" id="why-${x.id}"></div>
    </div>
    <div class="ri-amt num">${peso(x.amount)}</div>
    <div class="ri-acts">${opts.noActs ? "" : acts.join("")}</div>
  </div>`;
}

function refHtml(x) {
  return x.side === "bank"
    ? `<button class="ref" data-act="openPdf" data-file="${esc(x.ref.file)}" title="Open this statement">${ic("pdf", 12)}${esc(x.ref.file)} · p.${x.ref.page} · balance after ${peso(x.ref.balance)}</button>`
    : x.ref.entry && S.who && S.who.db
      ? `<button class="ref" data-act="openEntry" data-id="${esc(x.ref.entry)}" title="Open this entry (details, edit, history)">${ic("sheet", 12)}${x.ref.row ? `Trans row ${x.ref.row}` : `Entry ${esc(x.ref.entry)}`}${x.ref.checked ? " · ✓ ticked (col H)" : ""}</button>`
      : `<button class="ref" data-act="openWb" title="Open the workbook">${ic("sheet", 12)}${esc(x.ref.sheet)} row ${x.ref.row}${x.ref.checked ? " · ✓ ticked (col H)" : ""}</button>`;
}

function miniHtml(x, withRef = true) {
  S.items[x.id] = x;
  const who = x.side === "bank"
    ? `<span class="who">${esc(x.name || x.what)}</span>`
    : `<span class="who">${esc(x.name || "(no member)")}</span><span class="tsub"> · ${esc(x.what)}</span>`;
  const meta = x.side === "bank"
    ? `${d(x.date)}${x.name ? " · " + esc(x.what) : ""}`
    : `${d(x.date) || esc(x.dateRaw)}${x.admin ? " · logged by " + esc(x.admin) : ""}${x.sheetNote ? " · “" + esc(x.sheetNote) + "”" : ""}`;
  return `<div class="mini">
    <div class="m-top"><span class="dir ${x.dir}">${x.dir.toUpperCase()}</span><span class="m-who">${who}</span><span class="m-amt num">${peso(x.amount)}</span></div>
    <div class="meta">${meta}</div>${withRef && x.ref ? `<div class="m-ref">${refHtml(x)}</div>` : ""}</div>`;
}

const CHECK_ICON = { good: "✓", warn: "!", bad: "✕", info: "i" };
function checksHtml(checks) {
  return `<ul class="checks">${checks.map(c => `<li class="${c.level}"><span class="ci">${CHECK_ICON[c.level]}</span><span>${esc(c.text)}</span></li>`).join("")}</ul>`;
}
function confHtml(m) {
  return `<span class="conf ${m.confidence}">${esc(m.label)}</span>`;
}
function cardText(m, title) {
  const lines = [title];
  m.bank.forEach(b => lines.push("BANK  – " + b.ref.text));
  m.sheet.forEach(l => lines.push("SHEET – " + l.ref.text));
  if (m.checks) { lines.push("Why:"); m.checks.forEach(c => lines.push("  " + CHECK_ICON[c.level] + " " + c.text)); }
  return lines.join("\n");
}

function pairHtml(m, kind) {
  const total = arr => pesoC(arr.reduce((a, x) => a + cents(x.amount), 0));
  const ids = `data-bank="${m.bank.map(b => b.id).join(",")}" data-sheet="${m.sheet.map(l => l.id).join(",")}"`;
  const titles = { suggestions: "Possible match", check: "Match to check", passthrough: "In and straight out", matched: "Match" };
  const key = "c" + Math.random().toString(36).slice(2);
  S.cards[key] = cardText(m, `${titles[kind]}${m.n ? " #" + m.n : ""} – ${m.label}`);
  let btns;
  if (kind === "suggestions") {
    btns = `<button class="btn sm" data-act="reject" ${ids}>No, not these</button>
      <button class="btn sm" data-act="match" data-id="${m.bank[0].id}">Match differently</button>
      <button class="btn sm good" data-act="accept" ${ids} data-why="${esc(m.why)}">Yes, these match</button>`;
  } else if (kind === "check") {
    btns = `<button class="btn sm" data-act="reject" ${ids}>Not a match</button>
      <button class="btn sm" data-act="match" data-id="${m.bank[0].id}">Match differently</button>
      <button class="btn sm good" data-act="confirm" ${ids}>Yes, it's right</button>`;
  } else if (kind === "passthrough") {
    btns = `<button class="btn sm" data-act="match" data-id="${m.bank[0].id}">Find sheet entries</button>
      <button class="btn sm good" data-act="passOk" data-bank="${m.bank.map(b => b.id).join(",")}">OK – not paluwagan money</button>`;
  } else {
    btns = m.method === "manual"
      ? `<button class="btn sm" data-act="undo" data-id="${m.bank[0].id}">Undo</button>`
      : `<button class="btn sm" data-act="reject" ${ids}>Not a match</button>`;
  }
  const left = kind === "passthrough" ? m.bank.slice(0, 1) : m.bank;
  const right = kind === "passthrough" ? m.bank.slice(1) : m.sheet;
  const evidence = kind === "matched"
    ? `<details class="ev"><summary>Why these were matched</summary>${checksHtml(m.checks)}</details>`
    : `<div class="ev">${checksHtml(m.checks)}</div>`;
  const colHd = (label, arr) => `<div class="colhd"><span class="side-tag">${label}</span><span class="ctot num">${total(arr)}</span></div>`;
  return `<div class="pair">
    <div class="phead">${m.n ? `<span class="pnum">#${m.n}</span>` : ""}${kind === "passthrough" ? "" : confHtml(m)}
      ${m.method === "manual" ? '<span class="pill good">Matched by you</span>' : ""}
      <span class="grow"></span><button class="lnk" data-act="copyCard" data-key="${key}">${ic("copy", 13)}Copy references</button>
      ${kind === "matched" ? btns : ""}</div>
    <div class="cols">
      <div class="col">${colHd(kind === "passthrough" ? "Came in" : "Bank statement", left)}${left.map(x => miniHtml(x)).join("")}</div>
      <div class="arrow"><span>${kind === "passthrough" ? "→" : "⇄"}</span></div>
      <div class="col">${colHd(kind === "passthrough" ? "Went out" : "Sheet", right)}${right.map(x => miniHtml(x)).join("")}</div>
    </div>
    ${evidence}
    ${kind === "matched" ? "" : `<div class="pfoot">${btns}</div>`}</div>`;
}

function rejectedHtml(x) {
  return `<div class="pair"><div class="phead"><span class="pill">You said these don't go together</span>
      <span class="muted small">${x.at ? d(x.at.slice(0, 10)) : ""}</span><span class="grow"></span>
      <button class="btn sm" data-act="unreject" data-i="${x.index}">Undo</button></div>
    <div class="cols"><div class="col"><div class="colhd"><span class="side-tag">Bank statement</span></div>${x.bank.map(b => miniHtml(b)).join("")}</div>
      <div class="arrow"><span>≠</span></div><div class="col"><div class="colhd"><span class="side-tag">Sheet</span></div>${x.sheet.map(l => miniHtml(l)).join("")}</div></div></div>`;
}

// ------------------------------------------------------------------ filters (shared by search and the lists)
const STATUS_CHIPS = [["matched", "Matched"], ["possible", "Possible match"], ["unmatched", "Not matched"],
  ["aside", "Set aside"], ["personal", "Account holder's own"], ["passthrough", "In & straight out"], ["charges", "Bank charges"], ["nostatement", "No statement"]];
const CONF_CHIPS = [["strong", "Strong"], ["likely", "Likely"], ["weak", "Weak"]];
const SORTS = [["date", "Date, oldest first"], ["date-desc", "Date, newest first"], ["amount-desc", "Amount, largest first"], ["amount", "Amount, smallest first"]];

function activeFilters() {
  const f = S.f, out = [];
  if (f.dir) out.push(["dir", f.dir === "in" ? "Money in" : "Money out"]);
  if (f.side) out.push(["side", f.side === "bank" ? "Bank only" : "Sheet only"]);
  if (f.from || f.to) out.push(["dates", f.from && f.to ? range(f.from, f.to) : f.from ? `From ${d(f.from)}` : `Until ${d(f.to)}`]);
  if (f.min || f.max) out.push(["amount", f.min && f.max ? `${peso(f.min)} – ${peso(f.max)}` : f.min ? `${peso(f.min)} or more` : `Up to ${peso(f.max)}`]);
  if (f.member) out.push(["member", f.member]);
  if (f.admin) out.push(["admin", "Logged by " + f.admin]);
  (f.status || []).forEach(v => out.push(["status:" + v, STATUS_CHIPS.find(x => x[0] === v)[1]]));
  (f.types || []).forEach(v => out.push(["types:" + v, v]));
  (f.kinds || []).forEach(v => out.push(["kinds:" + v, (S.facets.kinds.find(k => k.key === v) || {}).label || v]));
  (f.confidence || []).forEach(v => out.push(["confidence:" + v, CONF_CHIPS.find(x => x[0] === v)[1] + " matches"]));
  return out;
}
const hasFilters = () => activeFilters().length > 0;

const IC = {
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  cal: '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  peso: '<path d="M7 20V4h6a4.5 4.5 0 0 1 0 9H7M4 8h16M4 11h16"/>',
  user: '<circle cx="12" cy="8" r="3.6"/><path d="M5 20a7 7 0 0 1 14 0"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  sort: '<path d="M7 4v16M3.5 16.5 7 20l3.5-3.5M17 20V4M13.5 7.5 17 4l3.5 3.5"/>',
  chev: '<path d="M6 9l6 6 6-6"/>',
  pdf: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
  sheet: '<rect x="3.5" y="4" width="17" height="16" rx="2"/><path d="M3.5 9.5h17M3.5 15h17M9.5 4v16"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  down: '<path d="M12 4v12M6.5 10.5 12 16l5.5-5.5M5 20h14"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
};
const ic = (k, sz = 15) => k === "peso" ? `<span class="i glyph" style="width:${sz}px">₱</span>` : `<svg class="i" width="${sz}" height="${sz}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${IC[k]}</svg>`;

function datePresets() {
  const F = S.facets;
  return {
    statements: F.statements.map(st => [st.from + "|" + st.to, range(st.from, st.to)]),
    months: F.months.map(m => { const [y, mm] = m.split("-").map(Number); const last = new Date(y, mm, 0).getDate();
      return [`${m}-01|${m}-${String(last).padStart(2, "0")}`, `${MONTHS[mm - 1]} ${y}`]; }),
  };
}
function dateLabel() {
  const f = S.f;
  if (!f.from && !f.to) return "Any dates";
  const cur = (f.from || "") + "|" + (f.to || "");
  const p = datePresets();
  const hit = [...p.months, ...p.statements].find(x => x[0] === cur);
  if (hit) return hit[1];
  return f.from && f.to ? range(f.from, f.to) : f.from ? "From " + d(f.from) : "Until " + d(f.to);
}
function amountLabel() {
  const f = S.f;
  if (!f.min && !f.max) return "Any amount";
  return f.min && f.max ? `${peso(f.min)} – ${peso(f.max)}` : f.min ? `${peso(f.min)}+` : `Up to ${peso(f.max)}`;
}

function popHtml(name, ctx) {
  const f = S.f, F = S.facets;
  if (name === "dates") {
    const p = datePresets(), cur = (f.from || "") + "|" + (f.to || "");
    const opt = ([v, l]) => `<button class="popt ${v === cur ? "on" : ""}" data-act="fdates" data-v="${v}">${esc(l)}</button>`;
    return `<div class="pop wide">
      <div class="pcol"><div class="ph">Quick pick</div>${opt(["|", "Any dates"])}
        <div class="ph">Statement periods</div>${p.statements.map(opt).join("")}</div>
      <div class="pcol"><div class="ph">Months</div><div class="pgrid">${p.months.map(opt).join("")}</div></div>
      <div class="pcol"><div class="ph">Your own dates</div>
        <label class="pl">From<input class="f" type="date" id="pf-from" value="${f.from || F.first}" min="${F.first}" max="${F.last}"></label>
        <label class="pl">To<input class="f" type="date" id="pf-to" value="${f.to || F.last}" min="${F.first}" max="${F.last}"></label>
        <button class="btn primary sm" data-act="fdatesapply">Apply</button></div></div>`;
  }
  if (name === "amount") {
    const q = [["", "", "Any amount"], ["", "999.99", "Under ₱1,000"], ["1000", "5000", "₱1,000 – ₱5,000"],
      ["5000", "20000", "₱5,000 – ₱20,000"], ["20000", "", "₱20,000 and over"]];
    return `<div class="pop">
      <div class="ph">Quick pick</div>${q.map(([a, b, l]) => `<button class="popt ${(f.min || "") === a && (f.max || "") === b ? "on" : ""}" data-act="famt" data-min="${a}" data-max="${b}">${l}</button>`).join("")}
      <div class="ph">Your own range</div>
      <div class="prow"><input class="f" id="pf-min" placeholder="Min ₱" value="${f.min || ""}" inputmode="decimal"><span class="muted">–</span>
        <input class="f" id="pf-max" placeholder="Max ₱" value="${f.max || ""}" inputmode="decimal"></div>
      <button class="btn primary sm" data-act="famtapply">Apply</button></div>`;
  }
  if (name === "member") {
    return `<div class="pop">
      <input class="f" id="pf-mem" placeholder="Type a name…" autocomplete="off">
      <div class="plist" id="pf-memlist">${memberOptions("")}</div></div>`;
  }
  if (name === "sort") {
    return `<div class="pop">${SORTS.map(o => `<button class="popt ${(f.sort || "date") === o[0] ? "on" : ""}" data-act="fsort" data-v="${o[0]}">${o[1]}</button>`).join("")}</div>`;
  }
  return "";
}
function memberOptions(q) {
  const ms = S.facets.members.filter(m => m.toLowerCase().includes(q.toLowerCase()));
  return `<button class="popt ${!S.f.member ? "on" : ""}" data-act="fmember" data-v="">Any member</button>` +
    ms.map(m => `<button class="popt ${S.f.member === m ? "on" : ""}" data-act="fmember" data-v="${esc(m)}">${esc(m)}</button>`).join("") +
    (ms.length ? "" : `<div class="muted small" style="padding:8px">No member matches “${esc(q)}”.</div>`);
}

function filterBar(ctx) {
  const F = S.facets, f = S.f;
  if (!F) return "";
  const seg = (k, opts) => `<div class="seg">${opts.map(([v, l]) =>
    `<button class="${(f[k] || "") === v ? "on" : ""}" data-act="fset" data-k="${k}" data-v="${v}">${l}</button>`).join("")}</div>`;
  const chips = (k, opts) => opts.map(([v, l]) =>
    `<button class="fchip ${(f[k] || []).includes(v) ? "on" : ""}" data-act="ftoggle" data-k="${k}" data-v="${esc(v)}">${esc(l)}</button>`).join("");
  const dd = (name, icon, label, active) => `<div class="ddwrap">
      <button class="fbtn ${active ? "set" : ""} ${S.pop === name ? "open" : ""}" data-act="fpop" data-v="${name}">${ic(icon)}<span>${esc(label)}</span>${ic("chev", 13)}</button>
      ${S.pop === name ? popHtml(name, ctx) : ""}</div>`;
  const pairs = ctx === "review" || ctx === "done";
  const moreCount = (f.status || []).length + (f.types || []).length + (f.kinds || []).length + (f.confidence || []).length + (f.admin ? 1 : 0);
  const act = activeFilters();
  return `<div class="filters">
    <div class="frow">
      ${seg("dir", [["", "All"], ["in", "In"], ["out", "Out"]])}
      ${ctx === "search" ? seg("side", [["", "Bank & sheet"], ["bank", "Bank"], ["sheet", "Sheet"]]) : ""}
      ${dd("dates", "cal", dateLabel(), f.from || f.to)}
      ${dd("amount", "peso", amountLabel(), f.min || f.max)}
      ${dd("member", "user", f.member || "Any member", f.member)}
      <button class="fbtn ${moreCount ? "set" : ""} ${S.moreFilters ? "open" : ""}" data-act="fmore">${ic("sliders")}<span>More filters${moreCount ? ` · ${moreCount}` : ""}</span>${ic("chev", 13)}</button>
      ${ctx === "search" ? dd("sort", "sort", (SORTS.find(o => o[0] === (f.sort || "date")) || SORTS[0])[1], false) : ""}
      <span class="grow"></span>
      ${act.length ? `<button class="btn sm ghost" data-act="fclearall">Clear all</button>` : ""}
    </div>
    ${S.moreFilters ? `<div class="fmore">
      ${ctx === "search" ? `<div class="fgroup"><span class="fgl">Status</span><div class="fchips">${chips("status", STATUS_CHIPS)}</div></div>` : ""}
      ${pairs ? `<div class="fgroup"><span class="fgl">Match strength</span><div class="fchips">${chips("confidence", CONF_CHIPS)}</div></div>` : ""}
      <div class="fgroup"><span class="fgl">Sheet type</span><div class="fchips">${chips("types", F.types.map(t => [t, t]))}</div></div>
      <div class="fgroup"><span class="fgl">Bank type</span><div class="fchips">${chips("kinds", F.kinds.map(k => [k.key, k.label]))}</div></div>
      ${F.admins.length > 1 ? `<div class="fgroup"><span class="fgl">Logged by</span><div class="fchips">${F.admins.map(a =>
        `<button class="fchip ${f.admin === a ? "on" : ""}" data-act="fset" data-k="admin" data-v="${esc(a)}">${esc(a)}</button>`).join("")}</div></div>` : ""}
    </div>` : ""}
    ${act.length ? `<div class="factive">${act.map(([k, l]) =>
      `<button class="fon" data-act="fclear" data-k="${esc(k)}">${esc(l)}<span class="x">✕</span></button>`).join("")}
      ${ctx !== "search" ? `<span class="grow"></span><button class="btn sm ghost" data-act="fsearch">Search everything with these filters →</button>` : ""}</div>` : ""}
  </div>`;
}

function setFilter(k, v) {
  if (v === "" || v == null) delete S.f[k]; else S.f[k] = v;
  S.pop = null;
  go(S.page);
}
function cleanAmt(v) { return String(v || "").replace(/[,₱\s]/g, ""); }
// close an open dropdown when clicking elsewhere
document.addEventListener("mousedown", e => {
  if (S.pop && !e.target.closest(".ddwrap")) { S.pop = null; document.querySelectorAll(".pop").forEach(x => x.remove());
    document.querySelectorAll(".fbtn.open").forEach(x => x.classList.remove("open")); }
});
document.addEventListener("input", e => {
  if (e.target.id === "pf-mem") $("#pf-memlist").innerHTML = memberOptions(e.target.value);
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && S.pop) { S.pop = null; go(S.page); }
  if (e.key === "Enter" && ["pf-min", "pf-max"].includes(e.target.id)) ACTS.famtapply();
  if (e.key === "Enter" && e.target.id === "pf-mem") { const first = $("#pf-memlist [data-act=fmember]:not([data-v=''])"); if (first) first.click(); }
});

// ------------------------------------------------------------------ review & done pages
const REVIEW_TABS = [
  ["suggestions", "Possible matches", "These amounts add up, but the app isn't sure enough to match them on its own. Each one lists what lines up (✓), what doesn't (✕) and what's worth checking (!). Use the references to look at the statement and the sheet, then confirm it, say no, or match it differently."],
  ["check", "Matches to check", "The app matched these on its own, but something doesn't line up, usually a different name on the bank transfer or other entries with the same amount nearby. Confirm the ones that are right, and say 'Not a match' for the rest. The app then looks for a better match."],
  ["bank", "Bank, not in sheet", "These transactions are on the bank statement, but no sheet entry matches them. Find the sheet entry it belongs to, or set it aside with a reason if it isn't paluwagan money."],
  ["sheet", "Sheet, not in bank", "These were logged in the sheet, but the bank shows no matching transaction. They're often paid in cash, logged with the wrong amount or date, or entered twice."],
  ["passthrough", "In & straight out", "Money that came into the account and went straight back out. It isn't in the sheet and nets to about zero, so it's kept apart from the real differences."],
];
const DONE_TABS = [
  ["matched", "Matched", "Bank transactions and sheet entries that go together. The newest are listed first."],
  ["personal", "Account holder's own", "The account holder's personal money that went through the account: lines you marked as theirs, lines under the holder's own name with no sheet entry, and card/shop payments (if counted as theirs on the Summary page). These aren't paluwagan money, so they're kept out of the matching."],
  ["dismissed", "Set aside by you", "Things you set aside with a reason. Undo puts them back in the review list."],
  ["rejected", "Not a match (by you)", "Pairings you said don't go together. The app will never suggest them again. Undo lets it consider them again."],
  ["charges", "Bank charges & shop payments", "Transfer fees, interest, tax, phone reloads and 'Payment to Merchant' debits. These belong to the bank account, not to members, so they're never expected in the sheet."],
];

const MATCH_GROUPS = [["overview", "Overview"], ["review", "To review"], ["done", "Matched & set aside"]];
const tabGroup = t => t === "overview" ? "overview" : REVIEW_TABS.some(x => x[0] === t) ? "review" : "done";
function matchGroups(tab, c) {
  const g = tabGroup(tab);
  const left = c ? c.suggestions + c.check + c.bank + c.sheet : 0;
  return `<div class="matchnav"><div class="seg">${MATCH_GROUPS.map(([k, l]) =>
    `<button class="${g === k ? "on" : ""}" data-act="matchGroup" data-g="${k}">${l}${k === "review" && left ? ` · ${left.toLocaleString()}` : ""}</button>`).join("")}</div></div>`;
}
async function listPage() {
  const tab = S.matchTab;
  const key = tabGroup(tab) === "review" ? "reviewTab" : "doneTab";
  const tabs = key === "reviewTab" ? REVIEW_TABS : DONE_TABS;
  const title = "Bank matching";
  const res = await call("items", tab, S.f);
  if (res.notReady) return notReady();
  S.counts = res.counts;
  const c = res.counts;
  const n = { suggestions: c.suggestions, check: c.check, bank: c.bank, sheet: c.sheet, passthrough: c.passthrough,
    matched: c.matched, dismissed: c.dismissed, charges: c.charges, rejected: c.rejected, personal: c.personal };
  const info = tabs.find(t => t[0] === tab);
  setTitle(title, $("#subtitle").dataset.period || "");
  let body;
  if (!res.items.length) {
    body = res.filtered ? `<div class="empty">Nothing matches these filters. <button class="btn sm" data-act="fclearall">Clear filters</button></div>`
      : `<div class="empty"><div class="big">✓</div>Nothing here.</div>`;
  } else if (["suggestions", "check", "passthrough", "matched"].includes(tab)) {
    let items = res.items;
    if (tab === "suggestions") {
      const order = { strong: 0, likely: 1, weak: 2 };
      items = [...items].sort((a, b) => order[a.confidence] - order[b.confidence] || a.n - b.n);
    }
    body = items.map(m => pairHtml(m, tab)).join("");
  } else if (tab === "rejected") {
    body = res.items.map(rejectedHtml).join("");
  } else {
    body = res.items.map(x => rowHtml(x, { noActs: tab === "charges", noPill: !["dismissed", "personal"].includes(tab) })).join("");
  }
  let totals = "";
  if (!res.filtered && tab === "bank") totals = ` · ${pesoC(cents(c.bankAmount))}`;
  if (!res.filtered && tab === "sheet") totals = ` · ${pesoC(cents(c.sheetAmount))}`;
  if (!res.filtered && tab === "personal") {
    const tin = res.items.filter(x => x.dir === "in").reduce((a, x) => a + cents(x.amount), 0);
    const tout = res.items.filter(x => x.dir === "out").reduce((a, x) => a + cents(x.amount), 0);
    totals = ` · ${pesoC(tin)} in · ${pesoC(tout)} out`;
  }
  if (res.filtered && ["bank", "sheet", "dismissed", "charges", "personal"].includes(tab)) {
    const tin = res.items.filter(x => x.dir === "in").reduce((a, x) => a + cents(x.amount), 0);
    const tout = res.items.filter(x => x.dir === "out").reduce((a, x) => a + cents(x.amount), 0);
    totals = ` · ${pesoC(tin)} in · ${pesoC(tout)} out`;
  }
  const showCount = t => res.shown && res.shown[t] !== undefined
    ? `<span class="n">${res.shown[t].toLocaleString()}<span class="of"> / ${n[t].toLocaleString()}</span></span>`
    : `<span class="n">${n[t].toLocaleString()}</span>`;
  content().innerHTML = `<div class="page">${matchGroups(tab, c)}
    <nav class="tabbar">${tabs.map(t => `<button class="tb ${t[0] === tab ? "on" : ""}" data-act="tab" data-tab="${t[0]}">${t[1]}${showCount(t[0])}</button>`).join("")}</nav>
    ${filterBar(key === "reviewTab" ? "review" : "done")}
    <div class="card">
      <div class="lhd"><div class="lt"><h2>${info[1]}</h2>
        <span class="lcount">${plural(res.items.length, "item")}${res.filtered ? " match the filters" : ""}${totals}</span></div>
        ${key === "reviewTab" ? `<button class="btn sm ghost" data-act="howfound">${ic("info")}<span>How the app decides</span></button>` : ""}</div>
      <p class="ldesc">${info[2]}</p>
      ${key === "reviewTab" ? `<div class="howfound ${S.howOpen ? "" : "hidden"}">${howFoundBody()}</div>` : ""}
      <div class="list ${["suggestions", "check", "passthrough", "matched", "rejected"].includes(tab) ? "pairs" : ""}">${body}</div></div></div>`;
}
function howFoundBody() {
  return `<div>
    <p><b>Matched automatically</b> when one of these is true:</p>
    <ul class="help-list">
      <li><b>Same amount</b>, same direction, and the bank date is up to 5 days before or 10 days after the sheet date. A payout also counts when the bank sent ₱10 less (the InstaPay fee). If several entries fit, the closest date wins, plus a matching name.</li>
      <li><b>Several sheet entries add up to one bank transfer</b>, but only if they're for the same member, or were logged the same day and either no other combination adds up to that amount or the sender is linked to <i>every</i> member. A sender is linked to a member by name, or by having paid for them in at least 2 other transactions (like a relative who always sends both of two members' savings).</li>
      <li><b>One sheet entry paid as several transfers</b> on the same day, with no other combination fitting.</li>
    </ul>
    <p><b>Possible matches</b> are combinations that add up but don't meet those rules. If more than 3 combinations add up to the same amount, it's treated as coincidence and not suggested at all. The item stays in "Bank money not in the sheet" and you match it by hand.</p>
    <p><b>Different accounts:</b> transfers from other banks (InstaPay/ELINK) don't carry the sender's name, so the app can only use amount and date. Its check says so. When a name <i>is</i> shown and doesn't match the member, the match is flagged ✕ unless that person has paid for the member before.</p>
  </div>`;
}
PAGES.matching = () => {
  const g = tabGroup(S.matchTab);
  if (g === "review") S.lastReview = S.matchTab;
  if (g === "done") S.lastDone = S.matchTab;
  return g === "overview" ? matchOverview() : listPage();
};

// ------------------------------------------------------------------ shared bits for the coop pages
const BANK_PILL = { "in bank": ["good", "In bank"], "not in bank": ["warn", "Not in bank"], "possible match": ["info", "Possible match"],
  "no statement": ["", "No statement"], "set aside": ["", "Set aside"] };
const bankPill = st => st ? `<span class="pill ${BANK_PILL[st]?.[0] || ""}">${esc(BANK_PILL[st]?.[1] || st)}</span>` : "";
const money0 = v => cents(v) ? peso(v) : '<span class="muted">–</span>';
const shareTxt = n => `${Number(n).toLocaleString()} share${Number(n) === 1 ? "" : "s"}`;
const LOAN_PILL = { overdue: ["bad", "Overdue"], active: ["info", "Active"], paid: ["good", "Paid"] };
function loanPill(x) {
  const [cls, txt] = LOAN_PILL[x.status] || ["", x.status];
  return `<span class="pill ${cls}">${txt}${x.status === "overdue" ? ` · ${plural(x.monthsBehind, "month")}` : ""}</span>`;
}
function addMonths(iso, n) {
  const [y, m, dd] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1 + n, 1));
  const last = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth() + 1, 0)).getUTCDate();
  t.setUTCDate(Math.min(dd, last));
  return t.toISOString().slice(0, 10);
}
function noDbHtml(what) {
  const wb = S.files && S.files.bookOnDisk;
  return `<div class="page"><div class="card"><div class="empty"><div class="big">🏠</div>
    <b>No coop records yet.</b><p class="small muted" style="max-width:520px;margin:8px auto 0">${what}
      Import the Paluwagan workbook once: members, savings, loans and every Trans entry are copied into the app.
      The workbook isn't changed, and you can import again until the numbers are right.</p>
    <div style="margin-top:14px">${wb ? `<button class="btn primary" data-act="importWb" ${adm()}>Import ${esc(wb)}…</button>`
      : `<button class="btn primary" data-act="goFiles">Add the workbook on the Files page</button>`}</div></div></div></div>`;
}

// ------------------------------------------------------------------ coop summary
PAGES.coop = async function () {
  const c = S.coop = await call("coop");
  if (c.noDb) { setTitle("Coop summary", ""); content().innerHTML = noDbHtml("The Coop Summary, Loans and Members pages work from the coop records."); return; }
  const im = c.import;
  setTitle(`Coop summary ${c.year}`, `${plural(c.members, "member")} · ${plural(c.non_members, "non-member borrower")}` +
    (im.from ? ` · imported from ${im.from} on ${d(im.at.slice(0, 10))}` : ""));
  const lo = c.loans;
  const sheetDiv = c.sheet && c.sheet.divisor;
  const sheetSph = c.sheet && c.sheet.totals && c.sheet.totals.share_per_head;
  const tile = (k, v, dsc, act = "") => `<div class="card tile ${act ? "click" : ""}" ${act}><div class="k">${k}</div><div class="v num">${v}</div><div class="d">${dsc}</div></div>`;

  const alerts = c.overdue.length || c.dueSoon.length ? `<div class="card"><div class="hd"><h2>Loans that need attention</h2>
      <div class="right"><button class="btn sm" data-act="goLoans" data-tab="overdue">All loans →</button></div></div>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Borrower</th><th>Released</th><th class="r">Balance</th>
        <th class="r">Behind</th><th>Last instalment was due</th><th></th></tr></thead><tbody>
      ${c.overdue.map(x => `<tr class="click" data-act="openLoan" data-id="${x.id}">
        <td><b>${esc(x.borrower)}</b><div class="small muted">${esc(x.membership)}</div></td><td>${d(x.released)}</td>
        <td class="r num">${peso(x.balance)}</td><td class="r num"><b style="color:var(--bad)">${peso(x.behind)}</b></td>
        <td>${d(x.dueDate)}</td><td>${loanPill(x)}</td></tr>`).join("")}
      ${c.dueSoon.map(x => `<tr class="click" data-act="openLoan" data-id="${x.id}">
        <td><b>${esc(x.borrower)}</b></td><td>${d(x.released)}</td><td class="r num">${peso(x.balance)}</td>
        <td class="r muted">–</td><td>next ${d(x.nextDue)}</td><td><span class="pill info">Due soon</span></td></tr>`).join("")}
      </tbody></table></div></div>`
    : `<div class="card"><div class="bd"><span class="pill good">✓</span> No loan is behind on its payments.</div></div>`;

  const b = c.bank;
  const gap = b ? cents(b.gap) : 0;
  const bankCard = `<div class="card"><div class="hd"><h2>Bank check</h2>
      <div class="right"><button class="btn sm" data-act="goMatching">Bank matching →</button></div></div><div class="bd">
      ${!b ? `<p class="small muted" style="margin:0">Add the BPI statements on the Files page to check the coop records against the bank.</p>
        <div style="margin-top:10px"><button class="btn sm" data-act="goFiles">Add statements</button></div>`
      : `<table class="kv">
        <tr><td>Statements</td><td class="amt">${range(b.start, b.end)}${b.verified ? "" : ' <span class="pill bad">read problem</span>'}</td></tr>
        <tr><td>Bank vs the records (${range(b.start, b.end)})</td><td class="amt num">${gap ? `<b style="color:var(--warn)">${peso(b.gap, true)}</b>` : '<span class="pill good">✓ agree</span>'}</td></tr>
        <tr><td>Still to review</td><td class="amt num">${b.left.toLocaleString()}</td></tr>
        ${b.fund ? `<tr><td>Bank on ${d(b.fund.end)}, without the holder's own money</td><td class="amt num">${peso(b.fund.in_bank)}</td></tr>` : ""}
      </table>`}</div></div>`;

  const offEach = c.officers ? ` · ${c.officers} officer${c.officers === 1 ? "" : "s"} × ${peso(c.per_officer)}` : "";
  const profit = `<div class="card"><div class="hd"><h2>Profit share</h2></div><div class="bd"><table class="kv">
      <tr><td>Loan profit (interest on ${c.year} loans)</td><td class="amt num">${peso(c.loan_profit)}</td></tr>
      <tr class="sub"><td>Officer incentive (${Math.round(Number(c.rates.officer) * 100)}% of loan profit${offEach})</td><td class="amt num">${pesoC(-cents(c.officer_incentive))}</td></tr>
      <tr><td>To share between the members</td><td class="amt num">${pesoC(cents(c.loan_profit) - cents(c.officer_incentive))}</td></tr>
      <tr class="sub"><td>÷ members' shares</td><td class="amt num">${Number(c.shares).toLocaleString()}</td></tr>
      <tr class="total"><td>Share per head</td><td class="amt num">${peso(c.share_per_head)}</td></tr></table>
      ${sheetDiv && Number(sheetDiv) !== Number(c.shares) ? `<p class="small muted" style="margin:10px 0 0">The Summary sheet divided by a typed-in ${esc(sheetDiv)} shares
        (${peso(sheetSph)} per head). The app counts the members' shares instead.</p>` : ""}</div></div>`;

  const cash = `<div class="card"><div class="hd"><h2>Cash on hand</h2></div><div class="bd"><table class="kv">
      <tr><td>Coop savings</td><td class="amt num">${peso(c.savings)}</td></tr>
      <tr><td>Loan profit</td><td class="amt num">${peso(c.loan_profit)}</td></tr>
      <tr><td><b>Total coop funds</b></td><td class="amt num"><b>${peso(c.total_funds)}</b></td></tr>
      <tr class="sub"><td>Still out on loans (unpaid)</td><td class="amt num">${pesoC(-cents(c.unpaid))}</td></tr>
      <tr class="total"><td>Expected cash on hand</td><td class="amt num">${peso(c.expected_coh)}</td></tr>
      <tr><td>Logged cash: every entry in − out<div class="small muted">${Object.entries(c.coh_by_admin).map(([k, v]) => `${esc(k)} ${peso(v)}`).join(" · ")}</div></td>
        <td class="amt num">${peso(c.actual_coh)}</td></tr>
      <tr class="total"><td>${cents(c.coh_diff) ? "Logged cash vs expected" : "They agree"}</td><td class="amt num">${cents(c.coh_diff) ? `<b style="color:var(--warn)">${peso(c.coh_diff, true)}</b>` : '<span class="pill good">✓</span>'}</td></tr>
    </table><p class="small muted" style="margin:10px 0 0">Expected cash is what the coop should hold if every loan instalment had been collected and logged.
      A difference usually means unlogged entries or interest not yet collected. Check the loans and entries before drawing conclusions.</p></div></div>`;

  const t = c.totals;
  const payout = `<div class="card"><div class="hd"><h2>Members' payout</h2><span class="muted small">if the coop year closed today</span></div>
    <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Member</th><th class="r">Shares</th><th class="r">Savings</th>
      <th class="r">Profit share</th><th class="r">Officer incentive</th><th class="r">Loan deductions</th><th class="r">Final</th></tr></thead><tbody>
      ${c.rows.map(r => `<tr class="click" data-act="goMemberId" data-id="${r.id}"><td><b>${esc(r.name)}</b>${r.officer ? ' <span class="pill info">officer</span>' : ""}</td>
        <td class="r num">${Number(r.shares).toLocaleString()}</td><td class="r num">${peso(r.savings)}</td><td class="r num">${peso(r.profit_share)}</td>
        <td class="r num">${money0(r.incentive)}</td><td class="r num">${cents(r.loan_deductions) ? `<span style="color:var(--bad)">${pesoC(-cents(r.loan_deductions))}</span>` : '<span class="muted">–</span>'}</td>
        <td class="r num"><b>${peso(r.final)}</b></td></tr>`).join("")}
      <tr class="total"><td>Total</td><td class="r num">${Number(c.shares).toLocaleString()}</td><td class="r num">${peso(t.savings)}</td><td class="r num">${peso(t.profit_share)}</td>
        <td class="r num">${peso(t.incentive)}</td><td class="r num">${pesoC(-cents(t.loan_deductions))}</td><td class="r num">${peso(t.final)}</td></tr>
    </tbody></table><p class="small muted" style="margin:10px 0 0">Loan deductions are each member's unpaid loan balances. Profit shares are rounded to the centavo,
      so they can differ from the total to share by a few centavos.</p></div></div>`;

  const rep = (im.report || []).map(x => `<li><span class="pill ${x.level === "good" ? "good" : x.level === "warn" ? "warn" : ""}">${x.level === "good" ? "✓" : x.level === "warn" ? "!" : "i"}</span>
      <b>${esc(x.title)}</b>${x.detail ? `<div class="small muted">${esc(x.detail)}</div>` : ""}</li>`).join("");

  const au = c.audit && !c.audit.ok ? `<div class="gap missing" style="margin-bottom:14px"><div class="txt"><b>The records were changed outside Tugma.</b>
      The audit log no longer matches the data. Open the audit log to see what.</div><button class="btn sm" data-act="goAudit">Audit log</button></div>` : "";
  content().innerHTML = `<div class="page">${au}
    <div class="tiles four">
      ${tile("Coop savings", peso(c.savings), `${plural(c.members, "member")} · ${Number(c.shares).toLocaleString()} shares`)}
      ${tile("Loan profit", peso(c.loan_profit), `${plural(lo.count, "loan")} · ${peso(lo.released)} released in ${c.year}`)}
      ${tile("Unpaid loans", peso(c.unpaid), lo.overdue ? `<b style="color:var(--bad)">${plural(lo.overdue, "loan")} overdue</b> · ${peso(lo.behind)} behind` : `${plural(lo.active, "active loan")}`, 'data-act="goLoans" data-tab="open"')}
      ${tile("Share per head", peso(c.share_per_head), `${peso(c.officer_incentive)} officer incentive`)}
    </div>
    ${alerts}
    <div class="two">${profit}${cash}</div>
    ${bankCard}
    ${payout}
    ${rep ? `<details class="card"><summary class="hd" style="cursor:pointer"><h2>Import report</h2><span class="muted small">what didn't add up when the workbook was imported</span></summary>
      <div class="bd"><ul class="report">${rep}</ul></div></details>` : ""}
  </div>`;
};

// ------------------------------------------------------------------ loans
const LOAN_TABS = [["open", "Not yet paid"], ["overdue", "Overdue"], ["paid", "Paid"], ["all", "All"]];
PAGES.loans = async function () {
  const res = await call("loans");
  if (res.noDb) { setTitle("Loans", ""); content().innerHTML = noDbHtml("Loans come from the coop records."); return; }
  const all = res.loans;
  const n = { open: all.filter(x => x.status !== "paid").length, overdue: all.filter(x => x.status === "overdue").length,
    paid: all.filter(x => x.status === "paid").length, all: all.length };
  S.lf = S.lf || {};
  const q = (S.lf.q || "").trim().toLowerCase(), kind = S.lf.kind || "";
  const rows = all.filter(x => (S.loanTab === "all" || (S.loanTab === "open" ? x.status !== "paid" : x.status === S.loanTab))
    && (!kind || (kind === "member" ? x.membership.toLowerCase().startsWith("member") : !x.membership.toLowerCase().startsWith("member")))
    && (!q || x.borrower.toLowerCase().includes(q)))
    .sort((a, b) => S.loanTab === "paid" || S.loanTab === "all" ? b.released.localeCompare(a.released) : cents(b.behind) - cents(a.behind) || a.released.localeCompare(b.released));
  const sum = k => rows.reduce((t, x) => t + cents(x[k]), 0);
  setTitle("Loans", `${plural(all.length, "loan")} · term in months, paid monthly`);
  content().innerHTML = `<div class="page">
    <nav class="tabbar">${LOAN_TABS.map(([k, l]) => `<button class="tb ${S.loanTab === k ? "on" : ""}" data-act="loanTab" data-tab="${k}">${l}<span class="n">${n[k]}</span></button>`).join("")}</nav>
    ${tbar([tSeg("lf", "kind", [["", "Everyone"], ["member", "Members"], ["non", "Non-members"]]), tSearch("lf", "Find a borrower…")])}
    <div class="card"><div class="lhd"><div class="lt"><h2>${LOAN_TABS.find(t => t[0] === S.loanTab)[1]}</h2>
      <span class="lcount">${plural(rows.length, "loan")} · ${pesoC(sum("principal"))} released · ${pesoC(sum("balance"))} still owed</span></div></div>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Released</th><th>Borrower</th><th class="r">Principal</th><th class="r">Term</th>
        <th class="r">Total</th><th class="r">Paid</th><th class="r">Balance</th><th>Status</th>${res.statementsReady ? "<th>Release in bank</th>" : ""}</tr></thead><tbody>
      ${rows.map(x => `<tr class="click" data-act="openLoan" data-id="${x.id}">
        <td class="nw">${d(x.released)}</td><td><b>${esc(x.borrower)}</b><div class="small muted">${esc(x.membership)}${x.row ? ` · Loans row ${x.row}` : ""}</div></td>
        <td class="r num">${peso(x.principal)}</td><td class="r num">${x.term} mo</td><td class="r num">${peso(x.total)}</td>
        <td class="r num">${peso(x.paid)}</td><td class="r num">${cents(x.balance) > 0 ? `<b>${peso(x.balance)}</b>` : '<span class="muted">–</span>'}</td>
        <td class="nw">${loanPill(x)}${x.notes.length ? ' <span class="pill warn" title="' + esc(x.notes.join("\n")) + '">!</span>' : ""}</td>
        ${res.statementsReady ? `<td class="nw">${x.releaseTxn ? bankPill(x.releaseBank) : '<span class="pill warn">No release row</span>'}</td>` : ""}</tr>`).join("")
        || `<tr><td colspan="9" class="muted">No loans here.</td></tr>`}
      </tbody></table></div></div>
    ${res.unlinked.length ? `<div class="card"><div class="lhd"><div class="lt"><h2>Money released with no loan</h2>
      <span class="lcount">${plural(res.unlinked.length, "entry", "entries")} · ${pesoC(res.unlinked.reduce((t, x) => t + cents(x.amount), 0))}</span></div></div>
      <p class="ldesc">Loan releases in the entries that aren't tied to any loan. Often the loan was recorded under another name or amount.</p>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Date</th><th>Name</th><th class="r">Amount</th><th>Entry</th><th></th></tr></thead><tbody>
      ${res.unlinked.map(x => `<tr><td>${d(x.date)}</td><td><b>${esc(x.member)}</b></td><td class="r num">${peso(x.amount)}</td>
        <td><button class="lnk" data-act="openEntry" data-id="${esc(x.id)}">${x.row ? `Trans row ${x.row}` : esc(x.id)}</button></td><td>${bankPill(x.bank)}</td></tr>`).join("")}
      </tbody></table></div></div>` : ""}
  </div>`;
};

async function openLoan(id) {
  const x = await call("loan", Number(id));
  closeDrawer();
  const sched = Array.from({ length: x.term }, (_, k) => {
    const due = addMonths(x.released, k + 1);
    const cum = k === x.term - 1 ? cents(x.total) : Math.min(cents(x.instalment) * (k + 1), cents(x.total));   // last one takes the rounding
    return `<tr><td>${k + 1}</td><td>${d(due)}</td><td class="r num">${peso(x.instalment)}</td><td class="r num">${pesoC(cum)}</td>
      <td>${cents(x.paid) >= cum ? '<span class="pill good">covered</span>' : due <= new Date().toISOString().slice(0, 10) ? '<span class="pill bad">not covered</span>' : '<span class="muted small">upcoming</span>'}</td></tr>`;
  }).join("");
  const pays = x.paymentList.map(p => `<tr><td>${p.seq}</td><td>${p.date ? d(p.date) : '<span class="muted">no date</span>'}</td>
      <td class="r num">${peso(p.amount)}</td><td>${p.txn ? `<button class="lnk" data-act="openEntry" data-id="${esc(p.txn)}">${esc(p.txn)}</button>` : ""}</td><td>${bankPill(p.bank)}</td></tr>`).join("")
    || `<tr><td colspan="5" class="muted">No payments yet.</td></tr>`;
  document.body.insertAdjacentHTML("beforeend", `<div id="shade"></div><div id="drawer">
    <div class="dh"><h3>${esc(x.borrower)} · ${peso(x.principal)} loan</h3>
      <div>${loanPill(x)} <span class="muted small">${esc(x.membership)} · released ${d(x.released)}${x.row ? ` · Loans row ${x.row}` : ""}</span></div></div>
    <div class="db" style="padding:16px 22px">
      <table class="kv">
        <tr><td>Principal</td><td class="amt num">${peso(x.principal)}</td></tr>
        <tr><td>Interest (${Number(x.rate).toLocaleString()}% × ${x.term} month${x.term === 1 ? "" : "s"})</td><td class="amt num">${peso(x.interest)}</td></tr>
        ${cents(x.charge) ? `<tr><td>Transfer charge</td><td class="amt num">${peso(x.charge)}</td></tr>` : ""}
        <tr class="total"><td>Total to pay</td><td class="amt num">${peso(x.total)}</td></tr>
        <tr><td>Paid so far</td><td class="amt num">${peso(x.paid)}</td></tr>
        <tr class="total"><td>Balance</td><td class="amt num">${peso(x.balance)}</td></tr>
        ${cents(x.behind) ? `<tr><td><b style="color:var(--bad)">Behind</b><div class="small muted">due by today but not paid</div></td><td class="amt num"><b style="color:var(--bad)">${peso(x.behind)}</b></td></tr>` : ""}
      </table>
      ${x.notes.length ? `<div class="gap after" style="margin-top:12px"><div class="txt">${x.notes.map(esc).join("<br>")}</div></div>` : ""}
      <h3 style="font-size:14px;margin:18px 0 6px">Schedule · ${peso(x.instalment)} a month</h3>
      <table class="t"><thead><tr><th>#</th><th>Due</th><th class="r">Instalment</th><th class="r">Due so far</th><th></th></tr></thead><tbody>${sched}</tbody></table>
      <h3 style="font-size:14px;margin:18px 0 6px">Payments</h3>
      <table class="t"><thead><tr><th>#</th><th>Date</th><th class="r">Amount</th><th>Entry</th><th>Bank</th></tr></thead><tbody>${pays}</tbody></table>
      <h3 style="font-size:14px;margin:18px 0 6px">Release</h3>
      <p class="small" style="margin:0">${x.releaseTxn ? `Logged as <button class="lnk" data-act="openEntry" data-id="${esc(x.releaseTxn)}">${esc(x.releaseTxn)}</button> ${bankPill(x.releaseBank)}`
        : "No release entry was found for this loan. It may have been logged under another name or amount."}</p>
      <h3 style="font-size:14px;margin:18px 0 6px">History</h3>${histHtml(x.history)}
    </div>
    <div class="df"><div class="btns" style="justify-content:flex-end">
      <button class="btn danger" data-act="voidLoan" ${adm()}>Void…</button><button class="btn" data-act="editLoan">Edit…</button>
      ${x.memberId ? `<button class="btn" data-act="goMemberId" data-id="${x.memberId}">Borrower's page</button>` : ""}
      ${x.status !== "paid" ? `<button class="btn primary" data-act="payLoan" data-id="${x.id}">Record payment</button>` : `<button class="btn primary" data-act="closeDrawer">Close</button>`}</div></div></div>`);
  S.loan = x;
  $("#shade").addEventListener("click", closeDrawer);
}

// ------------------------------------------------------------------ members (coop records + bank names)
const MEM_TABS = [["list", "Members"], ["names", "Bank names"]];
const memTabs = () => `<nav class="tabbar">${MEM_TABS.map(([k, l]) => `<button class="tb ${S.memTab === k ? "on" : ""}" data-act="memTab" data-tab="${k}">${l}</button>`).join("")}</nav>`;
PAGES.members = async function () {
  if (S.memTab === "names") return bankNamesPage();
  const res = await call("coop_members");
  if (res.noDb) return reconMembersPage();
  setTitle("Members", `${res.year} · shares, savings, loans and entries`);
  const ms = res.members;
  const mem = ms.filter(m => m.kind === "member"), non = ms.filter(m => m.kind !== "member");
  if (!S.memberId || !ms.some(m => m.id === S.memberId)) S.memberId = (mem[0] || non[0] || {}).id || null;
  const row = m => `<tr class="click ${m.id === S.memberId ? "sel" : ""}" data-act="memberId" data-id="${m.id}">
      <td><b>${esc(m.name)}</b>${m.officer ? ' <span class="pill info">officer</span>' : ""}
        <div class="small muted">${m.kind === "member" ? `${shareTxt(m.shares)} · ${peso(m.savings)}` : plural(m.loans, "loan")}</div></td>
      <td class="r">${m.overdue ? `<span class="pill bad">${peso(m.owed)}</span>` : cents(m.owed) ? `<span class="pill warn">${peso(m.owed)}</span>` : ""}</td></tr>`;
  content().innerHTML = `<div class="page">${memTabs()}<div class="split">
    <div class="card"><div class="scroll"><table class="t"><thead><tr><th>Member</th><th class="r">Owes</th></tr></thead><tbody>
      ${mem.map(row).join("")}
      ${non.length ? `<tr class="grp"><td colspan="2">Non-member borrowers</td></tr>${non.map(row).join("")}` : ""}
      ${res.unassigned.length ? `<tr class="grp"><td colspan="2">Names in entries that aren't clearly one person</td></tr>
        ${res.unassigned.map(n => `<tr><td colspan="2"><button class="lnk" data-act="findRow" data-q="${esc(n)}">${esc(n)}</button></td></tr>`).join("")}` : ""}
    </tbody></table></div></div>
    <div class="card" id="member-detail"><div class="loading">Loading…</div></div></div></div>`;
  if (S.memberId) renderCoopMember(S.memberId);
};

async function renderCoopMember(id) {
  const m = await call("coop_member", Number(id));
  const el = $("#member-detail");
  if (!el) return;
  const sm = m.summary;
  const diff = cents(m.saved) - cents(m.logged);
  const months = ["Initial", ...MONTHS];
  const grid = m.kind === "member" ? `<h3 style="font-size:14px;margin:18px 0 6px">Savings ${m.year}</h3>
    <div class="scroll-x"><table class="t mgrid"><thead><tr>${months.map(x => `<th class="r">${x}</th>`).join("")}<th class="r">Total</th></tr></thead>
      <tbody><tr>${months.map((_, i) => `<td class="r num">${m.months[String(i)] ? peso(m.months[String(i)]).replace("₱", "") : '<span class="muted">–</span>'}</td>`).join("")}
      <td class="r num"><b>${peso(m.saved)}</b></td></tr></tbody></table></div>
    <p class="small muted" style="margin:6px 0 0">Savings entries logged: ${peso(m.logged)}${diff ? ` · <b style="color:var(--warn)">${pesoC(Math.abs(diff))} ${diff > 0 ? "more credited than logged" : "more logged than credited"}</b>` : " · they agree"}.</p>` : "";
  const loans = m.loans.length ? `<h3 style="font-size:14px;margin:18px 0 6px">Loans</h3><table class="t"><thead><tr><th>Released</th><th class="r">Principal</th>
      <th class="r">Total</th><th class="r">Paid</th><th class="r">Balance</th><th></th></tr></thead><tbody>
      ${m.loans.map(x => `<tr class="click" data-act="openLoan" data-id="${x.id}"><td>${d(x.released)}</td><td class="r num">${peso(x.principal)}</td>
        <td class="r num">${peso(x.total)}</td><td class="r num">${peso(x.paid)}</td><td class="r num">${money0(x.balance)}</td><td>${loanPill(x)}</td></tr>`).join("")}</tbody></table>` : "";
  const tiles = sm ? `<div class="tiles four small-tiles">
      <div class="card tile"><div class="k">Savings</div><div class="v num">${peso(sm.savings)}</div><div class="d">${shareTxt(m.shares)}</div></div>
      <div class="card tile"><div class="k">Profit share</div><div class="v num">${peso(sm.profit_share)}</div><div class="d">${cents(sm.incentive) ? `+ ${peso(sm.incentive)} officer incentive` : "&nbsp;"}</div></div>
      <div class="card tile"><div class="k">Loan deductions</div><div class="v num">${money0(sm.loan_deductions)}</div><div class="d">unpaid loan balances</div></div>
      <div class="card tile"><div class="k">Final</div><div class="v num">${peso(sm.final)}</div><div class="d">if the year closed today</div></div></div>` : "";
  S.mem = m;
  el.innerHTML = `<div class="hd" style="padding-bottom:6px"><h2>${esc(m.name)}</h2>
      <span class="pill ${m.kind === "member" ? "good" : ""}">${m.kind === "member" ? "Member" : "Non-member"}</span>${m.officer ? ' <span class="pill info">Officer</span>' : ""}
      <div class="right btns">${m.kind === "member" ? `<button class="btn sm" data-act="memSavings">Record savings</button>` : ""}
        <button class="btn sm" data-act="memLoan">Release loan</button><button class="btn sm" data-act="holdMember">Hold…</button>
        <button class="btn sm" data-act="editMember">Edit…</button>
        ${m.kind === "member" ? `<button class="btn sm" data-act="adjustSav" title="Correct a credit with no money behind it">Correct savings…</button>` : ""}</div></div>
    <div class="bd" style="padding-top:6px">
      ${m.note ? `<p class="small muted" style="margin:0 0 10px">${esc(m.note)}</p>` : ""}
      ${tiles}${grid}${loans}
      <h3 style="font-size:14px;margin:18px 0 6px">Names on bank transfers</h3>
      <p class="small" style="margin:0">${m.bankNames.length ? m.bankNames.map(esc).join(", ") : '<span class="muted">None yet.</span>'}
        <button class="lnk" data-act="goNames">Set on the Bank names tab</button></p>
      <details style="margin-top:14px"><summary class="lnk" style="font-weight:600">History of changes (${m.history.length})</summary><div style="margin-top:8px">${histHtml(m.history, { ids: true })}</div></details>
      <h3 style="font-size:14px;margin:18px 0 6px">Entries · ${plural(m.entries.length, "entry", "entries")}</h3>
      ${entriesTable(m.entries.slice().reverse().map(x => ({ id: x.id, date: x.date, dateRaw: x.dateRaw, type: x.what, dir: x.dir, amount: x.amount,
        admin: x.admin, row: x.row, note: x.sheetNote, bank: x.status ? ({ matched: "in bank", linked: "in bank", "unmatched-sheet": "not in bank", suggested: "possible match",
        ignored: "set aside", "no statement": "no statement", unavailable: "no statement" })[x.status] || "" : "" })), m.statementsReady, { noMember: true, compact: true })}</div>`;
}

// before the coop records exist: members as they appear in the entries
async function reconMembersPage() {
  const res = await call("members");
  if (res.notReady) return notReady();
  setTitle("Members", "Each member's entries and whether the bank shows them");
  const ms = res.members;
  if (!S.member && ms.length) S.member = ms[0].member;
  const rows = ms.map(m => `<tr class="click ${m.member === S.member ? "sel" : ""}" data-act="member" data-member="${esc(m.member)}">
      <td><b>${esc(m.member)}</b>${m.bankNames ? `<div class="small muted">${esc(m.bankNames)}</div>` : ""}</td>
      <td class="r num">${m.found}/${m.rows}</td>
      <td class="r">${m.open ? `<span class="pill warn">${m.open} · ${peso(m.openAmount)}</span>` : `<span class="pill good">✓</span>`}</td></tr>`).join("");
  content().innerHTML = `<div class="page">${memTabs()}
    <div class="gap after" style="margin-bottom:14px"><div class="txt">Import the workbook into the coop records to see shares, savings, loans and payouts here.</div>
      <button class="btn sm" data-act="importWb" ${adm()}>Import…</button></div>
    <div class="split"><div class="card"><div class="scroll"><table class="t"><thead><tr><th>Member</th><th class="r">Found</th><th class="r">Not in bank</th></tr></thead>
      <tbody>${rows}</tbody></table></div></div>
    <div class="card" id="member-detail"><div class="loading">Loading…</div></div></div></div>`;
  if (S.member) renderMember(S.member);
}
async function renderMember(name) {
  const res = await call("member_rows", name);
  const el = $("#member-detail");
  if (!el) return;
  const tin = res.items.filter(x => x.dir === "in").reduce((a, x) => a + cents(x.amount), 0);
  const tout = res.items.filter(x => x.dir === "out").reduce((a, x) => a + cents(x.amount), 0);
  el.innerHTML = `<div class="hd" style="padding-bottom:10px"><h2>${esc(name)}</h2>
      <span class="muted">${plural(res.items.length, "entry", "entries")} · ${pesoC(tin)} in · ${pesoC(tout)} out</span></div>
    <div class="list scroll">${res.items.map(x => rowHtml(x)).join("")}</div>`;
}

async function bankNamesPage() {
  const res = await call("names");
  if (res.notReady) { setTitle("Members", ""); content().innerHTML = `<div class="page">${memTabs()}<div class="card"><div class="empty">Add the BPI statements first: the names come from them.</div></div></div>`; return; }
  setTitle("Members", "Who is behind each name on a bank transfer");
  const opts = res.members.map(m => `<option value="${esc(m)}">`).join("");
  const rows = res.names.map((n, i) => `<tr>
      <td><b>${esc(n.name)}</b><div class="small muted">${n.in ? plural(n.in, "transfer") + " in" : ""}${n.in && n.out ? " · " : ""}${n.out ? plural(n.out, "transfer") + " out" : ""} · last ${d(n.last)}</div></td>
      <td class="r num">${peso(n.total)}</td>
      <td style="width:300px"><input class="f" list="member-list" id="alias-${i}" data-name="${esc(n.name)}" value="${esc(n.member)}" placeholder="Which member is this?"></td>
      <td>${n.source === "you" ? '<span class="pill good">set by you</span>' : n.source === "learned" ? '<span class="pill info">guessed by the app</span>' : ""}</td>
      <td class="r"><button class="btn sm" data-act="saveAlias" data-i="${i}">Save</button></td>
      <td><label class="toggle" style="margin:0"><input type="checkbox" data-act="holderToggle" data-name="${esc(n.name)}" ${n.holder ? "checked" : ""}>Account holder</label></td></tr>`).join("");
  content().innerHTML = `<div class="page">${memTabs()}
    <p class="explain">BPI shows the sender's or receiver's name on some transfers, for example <i>FROM: JUAN D DELA CRUZ</i>.
      Telling the app which member each name belongs to helps it match more payments on its own.
      Names marked <span class="pill info">guessed by the app</span> were learned from earlier matches. You can correct them.</p>
    <p class="explain">Tick <b>Account holder</b> for the names that are the account holder themself (their own other accounts).
      Transfers under those names that don't match an entry count as the holder's own money, not coop money.
      Transfers that do match an entry stay matched, because the holder may also be depositing members' cash.</p>
    <datalist id="member-list">${opts}</datalist>
    <div class="card"><table class="t"><thead><tr><th>Name on the bank transfer</th><th class="r">Total</th><th>Member</th><th></th><th></th><th></th></tr></thead>
      <tbody>${rows || `<tr><td colspan="6" class="muted">No names found on the statements.</td></tr>`}</tbody></table></div></div>`;
}

// ------------------------------------------------------------------ import (workbook -> coop records)
async function importFlow() {
  const r = await call("import_preview");
  const c = r.counts;
  if (r.changes) {
    modal({
      title: "Importing again is locked", ok: "Discard my changes and import", danger: true,
      body: `<p style="margin:0 0 8px"><b>${plural(r.changes, "change")}</b> ${r.changes === 1 ? "was" : "were"} made in Tugma since the workbook was imported.
          The app is the record now, so importing the workbook again would replace ${r.changes === 1 ? "it" : "them"}.</p>
        <p class="small muted" style="margin:0 0 8px">Only do this if the changes were a test or a mistake. The current records, with their audit log, are kept in a backup that you can restore on this page.</p>
        <label class="toggle"><input type="checkbox" id="i-sure"> I understand: replace the records with ${esc(r.workbook)}</label>`,
      onOk: async () => {
        if (!$("#i-sure").checked) { toast("Tick the box to confirm.", "bad"); return false; }
        const res = await call("import_run", true);
        toast(`Imported. The previous records are in ${res.backup}.`, "good");
        await refreshBadges(); go("coop");
      },
    });
    return;
  }
  modal({
    title: `Import ${esc(r.workbook)} into the coop records?`, ok: r.replaces ? "Import again" : "Import",
    body: `<p style="margin:0 0 10px">${plural(c.members, "member")}, ${plural(c.non_members, "non-member borrower")}, ${plural(c.transactions, "entry", "entries")},
        ${plural(c.loans, "loan")} with ${plural(c.payments, "payment")}, savings for ${r.year}. The workbook itself isn't changed.</p>
      ${r.replaces ? `<div class="gap missing" style="margin-bottom:10px"><div class="txt">This replaces the current coop records. They're saved as a backup first, so you can restore them on the Files page.</div></div>` : ""}
      <ul class="report">${r.report.map(x => `<li><span class="pill ${x.level === "good" ? "good" : x.level === "warn" ? "warn" : ""}">${x.level === "good" ? "✓" : x.level === "warn" ? "!" : "i"}</span>
        <b>${esc(x.title)}</b>${x.detail ? `<div class="small muted">${esc(x.detail)}</div>` : ""}</li>`).join("")}</ul>`,
    onOk: async () => {
      const res = await call("import_run");
      toast(res.backup ? `Imported. The previous records are in ${res.backup}.` : "Imported. The coop records are ready.", "good");
      await refreshBadges();
      go("coop");
    },
  });
  $("#modal").classList.add("wide");
}

// ------------------------------------------------------------------ who is using the app
// System Administrator: only they can manage people, share or replace the data, change the release rules,
// void records and release someone on hold. While nobody is one, everyone can (the server checks too).
const ADMIN_TIP = "Only the System Administrator can do this";
const isAdmin = () => !S.who || !S.who.hasAdmin || !!S.who.admin;
const adm = () => isAdmin() ? "" : `disabled title="${ADMIN_TIP}"`;
const adminNote = what => isAdmin() ? "" : `<p class="small muted lock">${ic("lock")} Only the System Administrator can ${what}.</p>`;
const secretWord = role => role === "sysadmin" ? "password" : "PIN";
function secretInput(id, role, ph = "") {
  return role === "sysadmin"
    ? `<input class="f" id="${id}" type="password" autocomplete="off" placeholder="${ph || "8 or more characters"}" style="max-width:260px">`
    : `<input class="f" id="${id}" type="password" inputmode="numeric" maxlength="4" autocomplete="off" placeholder="${ph}" style="max-width:120px">`;
}
function updateWho() {
  const b = $("#btn-who"), nb = $("#btn-new");
  const w = S.who || {};
  b.classList.toggle("hidden", !w.db);
  nb.classList.toggle("hidden", !w.db);
  const me = (w.users || []).find(u => u.name === w.user);
  b.innerHTML = ic("user") + `<span>${w.user ? esc(w.user) + ' <span class="muted">· switch</span>' : "Choose who you are"}</span>`;
  b.title = me ? `${me.name} · ${me.roleLabel}` : "";
}
async function loadWho() {
  try { S.who = await call("who"); } catch (e) { S.who = { db: false }; }
  updateWho();
  return S.who;
}
async function whoGate(why = "") {
  const w = await loadWho();
  if (!w.db) return;
  modal({
    title: "Who's using Tugma?", ok: "Continue", cancel: "Just look around",
    body: `<p style="margin:0 0 10px">${why ? esc(why) + " " : ""}Every change is saved with your name, the date and time, and the reason, in the audit log.</p>
      <div class="people">${w.users.map(u => `<label class="person"><input type="radio" name="who" value="${u.id}" data-pin="${u.pin ? 1 : 0}" data-role="${esc(u.role)}"
        ${u.name === (w.user || w.last) ? "checked" : ""}><span><b>${esc(u.name)}</b><span class="muted small"> · ${esc(u.roleLabel)}${u.pin && u.role !== "sysadmin" ? " · PIN" : ""}</span></span></label>`).join("")
        || '<p class="muted small">Nobody is on the list yet. Add yourself below.</p>'}</div>
      <div id="pin-row" class="hidden"><label class="f" id="who-pin-l">PIN</label><div id="who-pin-box"></div></div>
      ${w.hasAdmin ? `<p class="small muted" style="margin:12px 0 0">Not on the list? Ask the System Administrator to add you.</p>`
      : `<details ${w.users.length ? "" : "open"} style="margin-top:12px"><summary class="lnk">Not on the list? Add yourself</summary>
        <label class="f">Your name</label><input class="f" id="new-name" autocomplete="off">
        <label class="f">Role</label><select class="f" id="new-role"><option value="officer">Officer</option><option value="admin">Admin (collects and logs money)</option></select>
        <label class="f">PIN (optional, 4 digits)</label>${secretInput("new-pin", "officer")}
      </details>`}`,
    onOk: async () => {
      const name = ($("#new-name") || {}).value ? $("#new-name").value.trim() : "";
      if (name) {
        await call("add_user", name, $("#new-role").value, $("#new-pin").value.trim());
      } else {
        const r = document.querySelector("input[name=who]:checked");
        if (!r) { toast("Choose your name, or add yourself.", "bad"); return false; }
        await call("sign_in", Number(r.value), r.dataset.role === "sysadmin" ? ($("#who-pin") || {}).value || "" : (($("#who-pin") || {}).value || "").trim());
      }
      await loadWho();
      toast(`Hi ${S.who.user}. Your changes are logged under your name.`, "good");
      if (S.page) go(S.page);
    },
  });
  const pinShow = () => {
    const r = document.querySelector("input[name=who]:checked"), on = !!(r && r.dataset.pin === "1");
    $("#pin-row").classList.toggle("hidden", !on);
    if (!on) return;
    const role = r.dataset.role;
    if ($("#who-pin-box").dataset.role !== role) {
      $("#who-pin-box").dataset.role = role;
      $("#who-pin-box").innerHTML = secretInput("who-pin", role, role === "sysadmin" ? " " : "");
      $("#who-pin-l").textContent = role === "sysadmin" ? "Password" : "PIN";
    }
    $("#who-pin").focus();
  };
  document.querySelectorAll("input[name=who]").forEach(r => r.addEventListener("change", pinShow));
  pinShow();
}
async function needUser() {
  if (S.who && S.who.user) return true;
  await whoGate("Choose who you are before changing the records.");
  return false;
}

// ------------------------------------------------------------------ forms
const TODAY = () => new Date().toISOString().slice(0, 10);
const MONTH_OPTS = (sel) => ["Initial", ...MONTHS_LONG].map((m, i) => `<option value="${i}" ${Number(sel) === i ? "selected" : ""}>${m}</option>`).join("");
function personOptions(fd, sel, membersOnly = false) {
  const opt = m => `<option value="${m.id}" ${Number(sel) === m.id ? "selected" : ""}>${esc(m.name)}</option>`;
  const mem = fd.members.filter(m => m.kind === "member"), non = fd.members.filter(m => m.kind !== "member");
  return `<option value="">${membersOnly ? "Choose a member…" : "No one in particular"}</option>
    <optgroup label="Members">${mem.map(opt).join("")}</optgroup>
    ${membersOnly ? "" : `<optgroup label="Non-members">${non.map(opt).join("")}</optgroup>`}`;
}
function reasonField(label = "Why are you changing this?") {
  return `<label class="f">${label} <span class="muted">(required – goes in the audit log)</span></label>
    <input class="f" id="f-reason" placeholder="e.g. typo in the amount, confirmed with the member" autocomplete="off">`;
}
const ENTRY_KINDS = [
  ["Savings", "Savings deposit", "A member's savings for a month"],
  ["Loan Payments", "Loan payment", "A borrower paying back part of a loan"],
  ["request", "Loan request", "Someone asks for a loan: they join the release queue"],
  ["loan", "New loan", "Release a loan now (records the money going out too)"],
  ["Other money in", "Other money in", "Any other money received"],
  ["Other money out", "Other money out", "Any other money paid out"],
  ["transfer charges", "Transfer charge", "A bank or e-wallet transfer fee"],
  ["member", "New member", "Add a member or a non-member borrower"],
];
async function newMenu() {
  if (!await needUser()) return;
  modal({
    title: "What are you recording?", ok: "", cancel: "Close",
    body: `<div class="choices">${ENTRY_KINDS.map(([k, l, dsc]) => `<button class="choice" data-k="${esc(k)}"><b>${l}</b><span class="muted small">${dsc}</span></button>`).join("")}</div>`,
  });
  document.querySelectorAll(".choice").forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.k;
    closeModal();
    if (k === "loan") loanForm();
    else if (k === "request") requestForm();
    else if (k === "member") memberForm();
    else entryForm({ type: k });
  }));
}

async function entryForm({ type, entry = null, memberId = null, loanId = null }) {
  if (!await needUser()) return;
  const fd = await call("form_data");
  const e = entry || {};
  const t = entry ? entry.type : type;
  const isSav = t.toLowerCase() === "savings", isPay = t.toLowerCase() === "loan payments";
  const loans = fd.loans.slice().sort((a, b) => a.borrower.localeCompare(b.borrower));
  const loanSel = loanId || e.loanId;
  const date = e.date || TODAY();
  const body = `
    ${entry ? `<p class="small muted" style="margin:0 0 6px">${esc(entry.id)} · ${esc(t)}${entry.row ? ` · imported from Trans row ${entry.row}` : " · entered in Tugma"}</p>` : ""}
    <div class="fgrid"><div><label class="f">Date</label><input class="f" type="date" id="f-date" value="${esc(date)}"></div>
      <div><label class="f">Amount (₱)</label><input class="f num" id="f-amount" inputmode="decimal" value="${e.amount ? esc(e.amount) : ""}" placeholder="0.00" autocomplete="off"></div></div>
    ${isPay ? (entry
      ? `<label class="f">Loan</label><div class="small">${esc(entry.member)} · loan ${esc(String(entry.loanId))} <span class="muted">(void and re-enter to move it to another loan)</span></div>`
      : `<label class="f">Loan</label><select class="f" id="f-loan"><option value="">Choose the loan…</option>${loans.map(l =>
          `<option value="${l.id}" ${Number(loanSel) === l.id ? "selected" : ""}>${esc(l.borrower)} · released ${d(l.released)} · ${peso(l.balance)} left${l.status === "overdue" ? " · overdue" : ""}</option>`).join("")}</select>
        <div class="small muted" id="f-loanhint" style="margin-top:4px"></div>`)
    : `<label class="f">${isSav ? "Member" : "Member (optional)"}</label><select class="f" id="f-member">${personOptions(fd, e.memberId || memberId, isSav)}</select>`}
    ${isSav ? `<div class="fgrid"><div><label class="f">Savings for</label><select class="f" id="f-month">${MONTH_OPTS(e.month ?? new Date(date).getMonth() + 1)}</select></div>
      <div><label class="f">Coop year</label><input class="f num" id="f-year" value="${esc(String(e.year || fd.year))}" inputmode="numeric"></div></div>` : ""}
    <label class="f">Logged by <span class="muted">(who received or paid the money)</span></label>
    <input class="f" id="f-admin" list="admin-list" value="${esc(e.admin ?? fd.user)}" autocomplete="off"><datalist id="admin-list">${fd.admins.map(a => `<option value="${esc(a)}">`).join("")}</datalist>
    <label class="f">Note (optional)</label><input class="f" id="f-note" value="${esc(e.note || "")}" autocomplete="off">
    ${entry ? reasonField() : ""}`;
  modal({
    title: entry ? "Edit entry" : { Savings: "Savings deposit", "Loan Payments": "Loan payment" }[t] || t,
    ok: entry ? "Save changes" : "Record", body,
    onOk: async () => {
      const v = id => ($("#" + id) || {}).value;
      const amt = cleanAmt(v("f-amount"));
      if (!entry) {
        const r = await call("add_entry", { type: t, date: v("f-date"), amount: amt, memberId: v("f-member") ? Number(v("f-member")) : null,
          loanId: v("f-loan") ? Number(v("f-loan")) : null, month: v("f-month"), year: v("f-year"), admin: v("f-admin"), note: v("f-note") });
        toast(`Recorded as ${r.result}.`, "good");
      } else {
        const ch = {};
        if (v("f-date") !== entry.date) ch.date = v("f-date");
        if (cents(amt) !== cents(entry.amount)) ch.amount = amt;
        if ($("#f-member") && String(v("f-member") || "") !== String(entry.memberId || "")) ch.member_id = v("f-member") ? Number(v("f-member")) : null;
        if ($("#f-month") && Number(v("f-month")) !== Number(entry.month)) ch.month = Number(v("f-month"));
        if ($("#f-year") && Number(v("f-year")) !== Number(entry.year)) ch.year = Number(v("f-year"));
        if (v("f-admin") !== (entry.admin || "")) ch.admin = v("f-admin");
        if (v("f-note") !== (entry.note || "")) ch.note = v("f-note");
        if (!Object.keys(ch).length) { toast("Nothing was changed.", "bad"); return false; }
        await call("edit_entry", entry.id, ch, v("f-reason"));
        toast("Saved. The change is in the audit log.", "good");
      }
      await afterChange();
      if (entry) openEntry(entry.id);
      else if (loanId) openLoan(loanId);
    },
  });
  const ls = $("#f-loan");
  if (ls) {
    const hint = () => { const l = loans.find(x => x.id === Number(ls.value)); $("#f-loanhint").textContent = l ? `${peso(l.instalment)} a month · ${peso(l.balance)} left` : "";
      if (l && !$("#f-amount").value) $("#f-amount").value = cents(l.instalment) <= cents(l.balance) ? l.instalment : l.balance; };
    ls.addEventListener("change", hint); hint();
  }
  const dt = $("#f-date"), mo = $("#f-month");
  if (dt && mo && !entry) dt.addEventListener("change", () => { if (dt.value) { mo.value = String(new Date(dt.value).getMonth() + 1); mo.dispatchEvent(new Event("change")); } });
}

async function loanForm(loan = null, memberId = null) {
  if (!await needUser()) return;
  const fd = await call("form_data");
  const l = loan || {};
  const rate = loan ? Number(loan.rate) / 100 : 0.05;
  modal({
    title: loan ? "Edit loan" : "New loan", ok: loan ? "Save changes" : "Release loan",
    body: `
      <label class="f">Borrower</label>
      ${loan ? `<select class="f" id="l-member">${personOptions(fd, l.memberId)}</select>`
        : `<select class="f" id="l-member">${personOptions(fd, memberId).replace("No one in particular", "Choose…")}<option value="new">+ Someone new…</option></select>
           <div id="l-newrow" class="hidden"><div class="fgrid"><div><label class="f">New borrower's name</label><input class="f" id="l-newname" autocomplete="off"></div>
             <div><label class="f">They are</label><select class="f" id="l-kind"><option value="non-member">a non-member</option><option value="member">a member</option></select></div></div></div>`}
      <div class="fgrid"><div><label class="f">Released on</label><input class="f" type="date" id="l-date" value="${esc(l.released || TODAY())}"></div>
        <div><label class="f">Principal (₱)</label><input class="f num" id="l-principal" inputmode="decimal" value="${esc(l.principal || "")}" placeholder="0.00" autocomplete="off"></div></div>
      <div class="fgrid"><div><label class="f">Term (months, paid monthly)</label><input class="f num" id="l-term" inputmode="numeric" value="${esc(String(l.term || ""))}" placeholder="e.g. 3"></div>
        <div><label class="f">Transfer charge (₱, optional)</label><input class="f num" id="l-charge" inputmode="decimal" value="${cents(l.charge || "0") ? esc(l.charge) : ""}" placeholder="0.00"></div></div>
      <div class="calc" id="l-calc"></div>
      ${loan ? "" : `<label class="toggle"><input type="checkbox" id="l-release" checked> Also record the release (money out) as an entry</label>
        <label class="f">Logged by</label><input class="f" id="l-admin" list="admin-list2" value="${esc(fd.user)}" autocomplete="off"><datalist id="admin-list2">${fd.admins.map(a => `<option value="${esc(a)}">`).join("")}</datalist>`}
      <label class="f">Note (optional)</label><input class="f" id="l-note" value="${esc(l.note || "")}" autocomplete="off">
      ${loan ? reasonField() : ""}`,
    onOk: async () => {
      const v = id => ($("#" + id) || {}).value;
      if (!loan) {
        const who = v("l-member");
        const r = await call("add_loan", { released: v("l-date"), principal: cleanAmt(v("l-principal")), term: v("l-term"), charge: cleanAmt(v("l-charge")) || "0",
          memberId: who && who !== "new" ? Number(who) : null, newBorrower: who === "new" ? v("l-newname") : "", kind: v("l-kind"),
          releaseEntry: $("#l-release").checked, admin: v("l-admin"), note: v("l-note") });
        toast("Loan recorded.", "good");
        await afterChange();
        openLoan(r.result);
      } else {
        const ch = {};
        if (v("l-date") !== loan.released) ch.released = v("l-date");
        if (cents(cleanAmt(v("l-principal"))) !== cents(loan.principal)) ch.principal = cleanAmt(v("l-principal"));
        if (Number(v("l-term")) !== loan.term) ch.term = Number(v("l-term"));
        if (cents(cleanAmt(v("l-charge")) || "0") !== cents(loan.charge)) ch.charge = cleanAmt(v("l-charge")) || "0";
        if (v("l-member") && Number(v("l-member")) !== loan.memberId) ch.member_id = Number(v("l-member"));
        if (v("l-note") !== (loan.note || "")) ch.note = v("l-note");
        if (!Object.keys(ch).length) { toast("Nothing was changed.", "bad"); return false; }
        await call("edit_loan", loan.id, ch, v("f-reason"));
        toast("Saved. The change is in the audit log.", "good");
        await afterChange();
        openLoan(loan.id);
      }
    },
  });
  $("#modal").classList.add("wide");
  const calc = () => {
    const p = cents(cleanAmt($("#l-principal").value)), t = parseInt($("#l-term").value, 10) || 0, c = cents(cleanAmt($("#l-charge").value) || "0");
    if (!p || !t) { $("#l-calc").innerHTML = '<span class="muted small">Type the principal and term to see the interest and instalments.</span>'; return; }
    const interest = Math.round(p * rate * t), total = p + interest + c;
    $("#l-calc").innerHTML = `<span>Interest ${(rate * 100).toLocaleString()}% × ${t} mo = <b>${pesoC(interest)}</b></span>
      <span>Total <b>${pesoC(total)}</b></span><span>${t} × <b>${pesoC(Math.round(total / t))}</b> a month</span>`;
  };
  ["l-principal", "l-term", "l-charge"].forEach(id => $("#" + id).addEventListener("input", calc));
  calc();
  const sel = $("#l-member");
  if (!loan) sel.addEventListener("change", () => $("#l-newrow").classList.toggle("hidden", sel.value !== "new"));
}

async function memberForm(m = null) {
  if (!await needUser()) return;
  modal({
    title: m ? `Edit ${esc(m.name)}` : "New member", ok: m ? "Save changes" : "Add",
    body: `<label class="f">Name</label><input class="f" id="m-name" value="${esc(m ? m.name : "")}" autocomplete="off">
      <div class="fgrid"><div><label class="f">They are</label><select class="f" id="m-kind">
          <option value="member" ${!m || m.kind === "member" ? "selected" : ""}>a member (has savings and shares)</option>
          <option value="non-member" ${m && m.kind !== "member" ? "selected" : ""}>a non-member (borrows only)</option></select></div>
        <div><label class="f">Shares</label><input class="f num" id="m-shares" inputmode="decimal" value="${esc(m ? String(Number(m.shares)) : "1")}"></div></div>
      <label class="toggle"><input type="checkbox" id="m-officer" ${m && m.officer ? "checked" : ""}> Officer (shares the officer incentive)</label>
      <label class="f">Note (optional)</label><input class="f" id="m-note" value="${esc(m ? m.note || "" : "")}" autocomplete="off">
      ${m ? `${reasonField()}<p class="small muted" style="margin:8px 0 0">A new name is also changed on their entries and loans. Shares and officers change the profit share for everyone.</p>` : ""}`,
    onOk: async () => {
      const v = id => $("#" + id).value;
      if (!m) {
        const r = await call("add_member", { name: v("m-name"), kind: v("m-kind"), shares: v("m-shares"), officer: $("#m-officer").checked, note: v("m-note") });
        toast("Added.", "good");
        S.memberId = r.result;
        await afterChange();
        if (S.page !== "members") go("members", { memTab: "list", memberId: r.result });
      } else {
        const ch = {};
        if (v("m-name").trim() !== m.name) ch.name = v("m-name");
        if (v("m-kind") !== m.kind) ch.kind = v("m-kind");
        if (Number(v("m-shares")) !== Number(m.shares)) ch.shares = v("m-shares");
        if ($("#m-officer").checked !== !!m.officer) ch.officer = $("#m-officer").checked;
        if (v("m-note") !== (m.note || "")) ch.note = v("m-note");
        if (!Object.keys(ch).length) { toast("Nothing was changed.", "bad"); return false; }
        await call("edit_member", m.id, ch, v("f-reason"));
        toast("Saved. The change is in the audit log.", "good");
        await afterChange();
      }
    },
  });
}

async function adjustForm(m) {
  if (!await needUser()) return;
  modal({
    title: `Correct ${esc(m.name)}'s savings`, ok: "Save correction",
    body: `<p class="small" style="margin:0 0 6px">Use this only for a credit with no money behind it, for example a mistake carried over from the sheet.
        For money the member paid, record a <b>Savings deposit</b> instead, so it can be checked against the bank.</p>
      <div class="fgrid"><div><label class="f">Month</label><select class="f" id="a-month">${MONTH_OPTS(new Date().getMonth() + 1)}</select></div>
        <div><label class="f">Coop year</label><input class="f num" id="a-year" value="${esc(String(m.year))}" inputmode="numeric"></div>
        <div><label class="f">Change (₱, minus to reduce)</label><input class="f num" id="a-amount" inputmode="decimal" placeholder="-500.00" autocomplete="off"></div></div>
      ${reasonField("Why?")}`,
    onOk: async () => {
      await call("adjust_savings", m.id, Number($("#a-year").value), Number($("#a-month").value), cleanAmt($("#a-amount").value), $("#f-reason").value);
      toast("Saved. The correction is in the audit log.", "good");
      await afterChange();
    },
  });
  $("#modal").classList.add("wide");
}

function voidForm({ what, detail, onVoid }) {
  return needUser().then(ok => ok && modal({
    title: `Void this ${what}?`, ok: "Void", danger: true,
    body: `<p style="margin:0 0 8px">${detail}</p>
      <p class="small muted" style="margin:0">Voiding takes it out of every total but keeps it, marked as voided with your reason. Nothing is deleted.</p>
      ${reasonField("Why is it being voided?")}`,
    onOk: async () => { await onVoid($("#f-reason").value); toast("Voided. It's kept in the audit log.", "good"); await afterChange(); },
  }));
}

// ------------------------------------------------------------------ change history (audit entries)
const ACTION_TXT = { add: "Added", edit: "Changed", void: "Voided", adjust: "Corrected", link: "Linked", import: "Imported",
  upgrade: "Upgraded", pin: "PIN changed", "pin cleared": "PIN cleared", release: "Released", cancel: "Cancelled", reopen: "Reopened",
  move: "Moved", hold: "Put on hold", lift: "Hold lifted", set: "Set", remove: "Removed", merge: "Merged" };
function histHtml(list, opts = {}) {
  if (!list || !list.length) return '<p class="muted small" style="margin:0">No changes recorded.</p>';
  return `<ol class="hist">${list.map(h => `<li class="h-${esc(h.action)}">
    <div class="h-top"><b>${esc(ACTION_TXT[h.action] || h.action)}</b> ${esc(h.what)}${opts.ids ? ` <span class="muted">${esc(h.entityId)}</span>` : ""}
      <span class="muted small"> · ${esc(h.user)} · ${d(h.at.slice(0, 10))} ${esc(h.at.slice(11, 16))}</span></div>
    ${h.reason ? `<div class="h-why">“${esc(h.reason)}”</div>` : ""}
    ${h.changes.length && h.action !== "import" && h.action !== "upgrade" ? `<table class="h-ch">${h.changes.map(c => `<tr><td>${esc(c.field)}</td>
      <td>${h.action === "add" ? "" : `<s>${esc(c.from || "–")}</s> → `}${esc(c.to || "–")}</td></tr>`).join("")}</table>` : ""}
    ${h.action === "import" || h.action === "upgrade" ? `<div class="small muted">${esc(h.changes.map(c => c.field + ": " + c.to).join(" · "))}</div>` : ""}
  </li>`).join("")}</ol>`;
}

// ------------------------------------------------------------------ one entry
async function openEntry(id) {
  const x = await call("entry", id);
  closeDrawer();
  S.entry = x;
  const src = x.row ? `Imported from Trans row ${x.row}` : "Entered in Tugma";
  document.body.insertAdjacentHTML("beforeend", `<div id="shade"></div><div id="drawer">
    <div class="dh"><h3>${esc(x.type)} · ${peso(x.amount)}</h3>
      <div>${x.voided ? '<span class="pill bad">Voided</span> ' : ""}<span class="dir ${x.dir}">${x.dir.toUpperCase()}</span>
        <span class="muted small">${esc(x.id)} · ${src}</span> ${bankPill(x.bank)}</div></div>
    <div class="db" style="padding:16px 22px">
      ${x.voided ? `<div class="gap missing" style="margin-bottom:12px"><div class="txt"><b>Voided:</b> ${esc(x.voided)}</div></div>` : ""}
      <table class="kv">
        <tr><td>Date</td><td class="amt">${x.date ? d(x.date) : esc(x.dateRaw || "–")}</td></tr>
        <tr><td>Amount</td><td class="amt num">${peso(x.amount)} ${x.dir === "in" ? "in" : "out"}</td></tr>
        <tr><td>Member</td><td class="amt">${x.memberId ? `<button class="lnk" data-act="goMemberId" data-id="${x.memberId}">${esc(x.member)}</button>` : esc(x.member || "–")}</td></tr>
        ${x.month !== null && x.month !== undefined ? `<tr><td>Savings for</td><td class="amt">${["Initial", ...MONTHS_LONG][x.month]} ${esc(String(x.year))}</td></tr>` : ""}
        ${x.loanId ? `<tr><td>Loan</td><td class="amt"><button class="lnk" data-act="openLoan" data-id="${x.loanId}">Open the loan</button></td></tr>` : ""}
        <tr><td>Logged by</td><td class="amt">${esc(x.admin || "–")}</td></tr>
        ${x.note ? `<tr><td>Note</td><td class="amt">${esc(x.note)}</td></tr>` : ""}
      </table>
      ${x.match ? `<h3 style="font-size:14px;margin:18px 0 6px">In the bank</h3>${x.match.partners && x.match.partners.length
        ? x.match.partners.map(p => miniHtml(p)).join("") : `<p class="small muted" style="margin:0">${esc(x.match.statusText)}</p>`}` : ""}
      <h3 style="font-size:14px;margin:18px 0 6px">History</h3>${histHtml(x.history)}
    </div>
    <div class="df"><div class="btns" style="justify-content:flex-end">
      ${x.voided ? "" : `<button class="btn danger" data-act="voidEntry" ${adm()}>Void…</button>
        ${x.type.toLowerCase() === "loans" && x.loanId ? `<button class="btn" data-act="openLoan" data-id="${x.loanId}">Edit on the loan</button>` : `<button class="btn" data-act="editEntry">Edit…</button>`}`}
      <button class="btn primary" data-act="closeDrawer">Close</button></div></div></div>`);
  $("#shade").addEventListener("click", closeDrawer);
}

// ------------------------------------------------------------------ entries page
const ENTRY_SHOW = [["active", "Current"], ["app", "Entered in Tugma"], ["edited", "Changed"], ["voided", "Voided"], ["all", "All"]];
const TYPE_TXT = { "Loan Payments": "Loan payment", Loans: "Loan release", "transfer charges": "Transfer charge", Savings: "Savings" };
const typeTxt = t => TYPE_TXT[t] || t;
function entriesTable(rows, statementsReady, opts = {}) {
  return `<table class="t"><thead><tr><th>Date</th><th>Type</th>${opts.noMember ? "" : "<th>Member</th>"}<th class="r">In</th><th class="r">Out</th>
      ${opts.compact ? "" : "<th>By</th><th>Source</th>"}${statementsReady ? "<th>Bank</th>" : ""}<th></th></tr></thead><tbody>
    ${rows.map(x => `<tr class="click ${x.voided ? "voided" : ""}" data-act="openEntry" data-id="${esc(x.id)}">
      <td class="nw">${x.date ? d(x.date) : esc(x.dateRaw || "")}</td><td class="nw">${esc(typeTxt(x.type))}</td>
      ${opts.noMember ? "" : `<td><b>${esc(x.member || "")}</b>${x.note ? `<div class="small muted">${esc(x.note)}</div>` : ""}</td>`}
      <td class="r num nw">${x.dir === "in" ? peso(x.amount) : ""}</td><td class="r num nw">${x.dir === "out" ? peso(x.amount) : ""}</td>
      ${opts.compact ? "" : `<td class="nw">${esc(x.admin || "")}</td><td class="nw small muted">${x.row ? `Trans row ${x.row}` : esc(x.id)}</td>`}
      ${statementsReady ? `<td class="nw">${bankPill(x.bank)}</td>` : ""}
      <td class="nw">${x.voided ? '<span class="pill bad">voided</span>' : x.edited ? '<span class="pill info">changed</span>' : x.source === "app" ? '<span class="pill good">new</span>' : ""}</td></tr>`).join("")
      || `<tr><td colspan="9" class="empty-row">No entries here.</td></tr>`}</tbody></table>`;
}
PAGES.entries = async function () {
  S.ef = S.ef || { show: "active" };
  const res = await call("entries", S.ef);
  if (res.noDb) { setTitle("Entries", ""); content().innerHTML = noDbHtml("Entries are the coop's money in and out."); return; }
  setTitle("Entries", "Every peso in and out, imported from the workbook or entered in Tugma");
  const rows = res.entries;
  const tin = rows.filter(x => x.dir === "in" && !x.voided).reduce((t, x) => t + cents(x.amount), 0);
  const tout = rows.filter(x => x.dir === "out" && !x.voided).reduce((t, x) => t + cents(x.amount), 0);
  content().innerHTML = `<div class="page">
    ${tbar([tSeg("ef", "show", ENTRY_SHOW), tSel("ef", "type", "sliders", "Any type", res.types.map(t => [t, typeTxt(t)])), tDates("ef"), tSearch("ef", "Name, amount, note, id…")])}
    <div class="card"><div class="lhd"><div class="lt"><h2>${ENTRY_SHOW.find(x => x[0] === (S.ef.show || "active"))[1]} entries</h2>
      <span class="lcount">${plural(res.total, "entry", "entries")}${res.total > rows.length ? ` (first ${rows.length} shown)` : ""} · ${pesoC(tin)} in · ${pesoC(tout)} out</span></div></div>
      <div class="bd" style="padding-top:4px">${entriesTable(rows, res.statementsReady)}</div></div></div>`;
};

// ------------------------------------------------------------------ audit log page
PAGES.audit = async function () {
  S.af = S.af || {};
  const res = await call("audit_log", S.af);
  if (res.noDb) { setTitle("Audit log", ""); content().innerHTML = noDbHtml("The audit log records every change to the coop records."); return; }
  const c = res.check;
  setTitle("Audit log", "Every change to the coop records: who, when, what and why");
  const problems = [];
  const REC = { transactions: "entry", loans: "loan", loan_payments: "loan payment", savings_credits: "savings credit", members: "member", users: "person" };
  const recs = l => l.slice(0, 8).map(k => { const [t, i] = k.split(":"); return `${REC[t] || t} ${esc(i)}`; }).join(", ") + (l.length > 8 ? "…" : "");
  const are = n => n === 1 ? "record" : "records";
  if (c.broken) problems.push(`The log itself was changed from entry ${c.broken.id || "?"}${c.broken.at ? ` (${esc(c.broken.at.replace("T", " "))})` : ""} onwards${c.broken.note ? `: ${esc(c.broken.note)}` : ""}.`);
  if (c.changed.length) problems.push(`${c.changed.length} ${are(c.changed.length)} ${c.changed.length === 1 ? "differs" : "differ"} from the last logged version: ${recs(c.changed)}`);
  if (c.unknown.length) problems.push(`${c.unknown.length} ${are(c.unknown.length)} appeared without a log entry: ${recs(c.unknown)}`);
  if (c.missing.length) problems.push(`${c.missing.length} ${are(c.missing.length)} disappeared: ${recs(c.missing)}`);
  const integrity = `<div class="card"><div class="hd"><h2>Is the log intact?</h2></div><div class="bd">
    ${c.ok ? `<p style="margin:0"><span class="pill good">✓ Intact</span> All ${plural(c.entries, "change")} check out, and every record matches its last logged version.</p>`
      : `<div class="gap missing"><div class="txt"><b>Something was changed outside Tugma.</b><ul style="margin:6px 0 0 18px;padding:0">${problems.map(p => `<li>${p}</li>`).join("")}</ul>
        <div class="small" style="margin-top:6px">Restore the most recent backup from before this (Files page), or ask whoever has the file what they changed.</div></div></div>`}
    <p class="small muted" style="margin:10px 0 0">Fingerprint <b class="num" style="letter-spacing:.5px">${esc(c.fingerprint)}</b>.
      Each change is chained to the one before it, so editing the file outside the app shows up here. Note the fingerprint down now and then, or share it in the group chat:
      if the log were ever rebuilt from scratch, it wouldn't match. <button class="lnk" data-act="copyFp" data-fp="${esc(c.fingerprint)}">Copy</button></p></div></div>`;
  const WHAT = { transactions: "Entries", loans: "Loans", loan_payments: "Loan payments", savings_credits: "Savings credits", members: "Members",
    loan_requests: "Loan requests", payouts: "Payouts", holds: "Holds", rotation: "Rotation", settings: "Settings", users: "People", records: "All records" };
  content().innerHTML = `<div class="page">${integrity}
    ${tbar([tSel("af", "user", "user", "Anyone", res.users.map(u => [u, u])), tSel("af", "action", "sliders", "Any change", res.actions.map(a => [a, ACTION_TXT[a] || a])),
      tSel("af", "entity", "sheet", "Anything", Object.entries(WHAT)), tDates("af"), tSearch("af", "Id, reason, name, amount…")])}
    <div class="card"><div class="lhd"><div class="lt"><h2>Changes</h2><span class="lcount">${plural(res.total, "change")}, newest first</span></div></div>
      <div class="bd">${histHtml(res.entries, { ids: true })}
      ${res.total > res.offset + res.entries.length || res.offset ? `<div class="btns" style="margin-top:12px">
        ${res.offset ? `<button class="btn sm" data-act="apage" data-o="${Math.max(res.offset - 200, 0)}">← Newer</button>` : ""}
        ${res.total > res.offset + res.entries.length ? `<button class="btn sm" data-act="apage" data-o="${res.offset + 200}">Older →</button>` : ""}</div>` : ""}</div></div></div>`;
};

// ------------------------------------------------------------------ page toolbar (one look for every list page)
// state lives in S[st] (e.g. S.ef for Entries); dropdowns use the same popover as the bank filters
function tbar(parts, right = "") {
  return `<div class="filters"><div class="frow">${parts.filter(Boolean).join("")}<span class="grow"></span>${right}</div></div>`;
}
function tSeg(st, k, opts) {
  const cur = S[st][k] || "";
  return `<div class="seg">${opts.map(([v, l]) => `<button class="${cur === v ? "on" : ""}" data-act="tset" data-st="${st}" data-k="${k}" data-v="${esc(v)}">${l}</button>`).join("")}</div>`;
}
function tSel(st, k, icon, anyLabel, opts) {
  const cur = S[st][k] || "", name = `t:${st}:${k}`;
  const lab = cur ? (opts.find(o => o[0] === cur) || [cur, cur])[1] : anyLabel;
  return `<div class="ddwrap"><button class="fbtn ${cur ? "set" : ""} ${S.pop === name ? "open" : ""}" data-act="tpop" data-v="${name}">${ic(icon)}<span>${esc(lab)}</span>${ic("chev", 13)}</button>
    ${S.pop === name ? `<div class="pop">${opts.length > COMBO_SEARCH_MIN ? `<input class="f tsel-q" placeholder="Search ${opts.length}…" autocomplete="off">` : ""}<div class="plist">${[["", anyLabel], ...opts].map(([v, l]) =>
      `<button class="popt ${cur === v ? "on" : ""}" data-act="tset" data-st="${st}" data-k="${k}" data-v="${esc(v)}">${esc(l)}</button>`).join("")}</div></div>` : ""}</div>`;
}
function tDates(st) {
  const f = S[st], name = `t:${st}:dates`;
  const t = new Date(), y = t.getFullYear(), m = t.getMonth();
  const iso = dt => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
  const pre = [["This month", iso(new Date(y, m, 1)), iso(new Date(y, m + 1, 0))], ["Last month", iso(new Date(y, m - 1, 1)), iso(new Date(y, m, 0))],
    ["Last 3 months", iso(new Date(y, m - 2, 1)), iso(new Date(y, m + 1, 0))], [`This year (${y})`, `${y}-01-01`, `${y}-12-31`]];
  const hit = pre.find(p => p[1] === f.from && p[2] === f.to);
  const lab = !f.from && !f.to ? "Any dates" : hit ? hit[0] : f.from && f.to ? range(f.from, f.to) : f.from ? "From " + d(f.from) : "Until " + d(f.to);
  return `<div class="ddwrap"><button class="fbtn ${f.from || f.to ? "set" : ""} ${S.pop === name ? "open" : ""}" data-act="tpop" data-v="${name}">${ic("cal")}<span>${esc(lab)}</span>${ic("chev", 13)}</button>
    ${S.pop === name ? `<div class="pop">
      <div class="ph">Quick pick</div>
      <button class="popt ${!f.from && !f.to ? "on" : ""}" data-act="tdates" data-st="${st}" data-from="" data-to="">Any dates</button>
      ${pre.map(p => `<button class="popt ${hit === p ? "on" : ""}" data-act="tdates" data-st="${st}" data-from="${p[1]}" data-to="${p[2]}">${p[0]}</button>`).join("")}
      <div class="ph">Your own dates</div>
      <label class="pl">From<input class="f" type="date" id="tp-from" value="${esc(f.from || "")}"></label>
      <label class="pl">To<input class="f" type="date" id="tp-to" value="${esc(f.to || "")}"></label>
      <button class="btn primary sm" data-act="tdatesapply" data-st="${st}">Apply</button></div>` : ""}</div>`;
}
function tSearch(st, placeholder) {
  return `<label class="tsearch">${ic("search", 14)}<input id="ts-${st}" data-st="${st}" placeholder="${esc(placeholder)}" value="${esc(S[st].q || "")}" autocomplete="off"></label>`;
}
// search inside a long toolbar dropdown: hide the options that don't match
document.addEventListener("input", e => {
  if (!e.target.classList?.contains("tsel-q")) return;
  const words = normTxt(e.target.value).split(/\s+/).filter(Boolean);
  e.target.parentElement.querySelectorAll(".plist .popt").forEach((b, i) =>
    b.classList.toggle("hidden", i > 0 && !words.every(w => normTxt(b.textContent).includes(w))));
});
// typing in a toolbar search box: re-render the page after a pause, keeping the caret
document.addEventListener("input", e => {
  const st = e.target.dataset && e.target.dataset.st;
  if (!st || !e.target.id.startsWith("ts-")) return;
  S[st].q = e.target.value;
  clearTimeout(S.tsTimer);
  S.tsTimer = setTimeout(() => go(S.page).then(() => { const i = $("#ts-" + st); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }), 280);
});

// ------------------------------------------------------------------ release page
const REL_TABS = [["requests", "Loan requests"], ["payout", "Year-end payout"], ["holds", "On hold"], ["rules", "Order & rules"]];
const HOLD_PILL = { overdue: "bad", savings: "warn", bank: "warn", manual: "holder" };
// one pill per kind of hold, with a count: "Overdue loan (2)"; the details are in the tooltip (or listed in full)
function holdPills(hs, full = false) {
  const groups = [];
  for (const h of hs) {
    const g = groups.find(x => x.kind === h.kind && x.label === h.label);
    if (g) g.items.push(h); else groups.push({ kind: h.kind, label: h.label, items: [h] });
  }
  const pill = g => `<span class="pill ${HOLD_PILL[g.kind]}" title="${esc(g.items.map(h => h.text).join("\n"))}">${esc(g.label)}${g.items.length > 1 ? ` (${g.items.length})` : ""}</span>`;
  if (!full) return `<span class="pills">${groups.map(pill).join("")}</span>`;
  return groups.map(g => `<div class="hold">${pill(g)}${g.items.length === 1 ? ` <span class="small">${esc(g.items[0].text)}</span>`
    : `<ul class="hold-items small">${g.items.map(h => `<li>${esc(h.text)}</li>`).join("")}</ul>`}</div>`).join("");
}
function queueStatus(x) {
  if (x.status === "released") return '<span class="pill good">Released</span>';
  if (x.status === "cancelled") return '<span class="pill">Cancelled</span>';
  if (x.holds.length) return holdPills(x.holds);
  return x.nextUp ? '<span class="pill good">Next up</span>' : '<span class="pill info">Waiting</span>';
}
PAGES.release = async function () {
  S.relTab = S.relTab || "requests";
  const r = S.rel = await call("release_page");
  if (r.noDb) { setTitle("Release", ""); content().innerHTML = noDbHtml("Releases come from the coop records."); return; }
  setTitle("Release", "Who gets money first, and who is held back");
  const waitL = r.loans.filter(x => x.status === "waiting"), waitP = r.payouts.filter(x => x.status === "waiting");
  const n = { requests: waitL.length, payout: waitP.length, holds: r.held.length, rules: null };
  const tabs = `<nav class="tabbar">${REL_TABS.map(([k, l]) => `<button class="tb ${S.relTab === k ? "on" : ""}" data-act="relTab" data-tab="${k}">${l}${n[k] !== null ? `<span class="n">${n[k]}</span>` : ""}</button>`).join("")}</nav>`;
  const body = { requests: relRequests, payout: relPayout, holds: relHolds, rules: relRules }[S.relTab](r);
  content().innerHTML = `<div class="page">${tabs}${body}</div>`;
};
const orderNote = (r, k) => `<button class="lnk" data-act="relTab" data-tab="rules">${esc(r.modes[r.settings[k]])}</button>`;
function relRequests(r) {
  const wait = r.loans.filter(x => x.status === "waiting"), done = r.loans.filter(x => x.status !== "waiting");
  const nxt = wait.find(x => x.nextUp);
  const manual = r.settings.order_loans === "manual";
  const tile = (k, v, dsc, txt = false) => `<div class="card tile"><div class="k">${k}</div><div class="v ${txt ? "txt" : "num"}">${v}</div><div class="d">${dsc}</div></div>`;
  const rows = wait.map((x, i) => `<tr class="${x.nextUp ? "next" : ""}">
      <td class="r num muted">${x.place}</td><td class="nw">${d(x.requested)}</td>
      <td><b>${esc(x.name)}</b><div class="small muted">${x.kind === "member" ? "Member" : "Non-member"}${x.note ? " · " + esc(x.note) : ""}</div></td>
      <td class="r num">${peso(x.amount)}</td><td class="r num nw">${x.term} mo</td><td>${queueStatus(x)}</td>
      <td class="r nw acts">${manual ? `<button class="btn sm icon" data-act="qmove" data-k="loan" data-id="${x.id}" data-dir="-1" ${i ? "" : "disabled"} title="Move up">↑</button><button class="btn sm icon" data-act="qmove" data-k="loan" data-id="${x.id}" data-dir="1" ${i < wait.length - 1 ? "" : "disabled"} title="Move down">↓</button>` : ""}
        <button class="btn sm" data-act="reqEdit" data-id="${x.id}">Edit</button>
        <button class="btn sm ${x.nextUp ? "primary" : ""}" data-act="reqRelease" data-id="${x.id}">Release…</button></td></tr>`).join("");
  return `<div class="tiles four">
      ${tile("Cash on hand", peso(r.cash), "logged cash: every entry in − out")}
      ${tile("Waiting", pesoC(cents(r.waitingTotal)), plural(wait.length, "request"))}
      ${tile("Next up", nxt ? esc(nxt.name) : "–", nxt ? `${peso(nxt.amount)} · asked ${d(nxt.requested)}` : wait.length ? "everyone waiting is on hold" : "nobody is waiting", true)}
      ${tile("Order", esc(r.modes[r.settings.order_loans]), `<button class="lnk" data-act="relTab" data-tab="rules">Change</button>`, true)}</div>
    <div class="card"><div class="lhd"><div class="lt"><h2>Waiting</h2><span class="lcount">in release order · ${orderNote(r, "order_loans")}</span></div></div>
      <p class="ldesc">People on hold keep their place but are skipped. To add a request, use <b>+ New → Loan request</b>.</p>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th class="r">#</th><th>Asked</th><th>Borrower</th><th class="r">Amount</th><th class="r">Term</th><th>Status</th><th></th></tr></thead>
      <tbody>${rows || `<tr><td colspan="7" class="empty-row">Nobody is waiting for a loan.</td></tr>`}</tbody></table></div></div>
    ${done.length ? `<details class="card"><summary class="hd"><h2>Released & cancelled</h2><span class="muted small">${plural(done.length, "request")}</span></summary>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Asked</th><th>Borrower</th><th class="r">Amount</th><th>Status</th><th></th></tr></thead><tbody>
      ${done.map(x => `<tr><td class="nw">${d(x.requested)}</td><td><b>${esc(x.name)}</b>${x.closed_reason ? `<div class="small muted">${esc(x.closed_reason)}</div>` : ""}</td>
        <td class="r num">${peso(x.amount)}</td><td>${queueStatus(x)}</td>
        <td class="r">${x.loan_id ? `<button class="btn sm" data-act="openLoan" data-id="${x.loan_id}">Open loan</button>` : ""}</td></tr>`).join("")}</tbody></table></div></details>` : ""}`;
}
function relPayout(r) {
  if (!r.payoutStarted) return `<div class="card"><div class="empty"><div class="big">🎉</div><b>Year-end payout ${r.year}</b>
      <p class="small muted" style="max-width:520px;margin:8px auto 0">Each member is paid their final amount: savings + profit share + officer incentive − unpaid loans.
        Starting the list puts every member on it, in the order set under <b>Order & rules</b> (${esc(r.modes[r.settings.order_payout])}).
        Nothing is paid until you release each one.</p>
      <div style="margin-top:14px"><button class="btn primary" data-act="payStart">Start the ${r.year} payout list</button></div></div></div>`;
  const wait = r.payouts.filter(x => x.status === "waiting"), done = r.payouts.filter(x => x.status !== "waiting");
  const manual = r.settings.order_payout === "manual";
  const toPay = wait.reduce((t, x) => t + Math.max(cents(x.final), 0), 0);
  const tile = (k, v, dsc) => `<div class="card tile"><div class="k">${k}</div><div class="v num">${v}</div><div class="d">${dsc}</div></div>`;
  return `<div class="tiles four">
      ${tile("Cash on hand", peso(r.cash), "logged cash")}
      ${tile("Still to pay", pesoC(toPay), plural(wait.length, "member"))}
      ${tile("Paid out", pesoC(done.reduce((t, x) => t + cents(x.amount), 0)), plural(done.length, "member"))}
      ${tile("On hold", String(wait.filter(x => x.holds.length).length), "skipped until cleared")}</div>
    <div class="card"><div class="lhd"><div class="lt"><h2>To pay</h2><span class="lcount">in release order · ${orderNote(r, "order_payout")}</span></div></div>
      <p class="ldesc">Final amounts are worked out live until the member is paid, then fixed.</p>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th class="r">#</th><th>Member</th><th class="r">Savings</th><th class="r">Share + incentive</th>
        <th class="r">Loans</th><th class="r">Final</th><th>Status</th><th></th></tr></thead><tbody>
      ${wait.map((x, i) => { const b = x.breakdown || {}; return `<tr class="${x.nextUp ? "next" : ""}"><td class="r num muted">${x.place}</td><td class="nw"><b>${esc(x.name)}</b></td>
        <td class="r num">${peso(b.savings || "0")}</td><td class="r num">${pesoC(cents(b.profit_share || "0") + cents(b.incentive || "0"))}</td>
        <td class="r num">${cents(b.loan_deductions || "0") ? `<span class="neg">${pesoC(-cents(b.loan_deductions))}</span>` : '<span class="muted">–</span>'}</td>
        <td class="r num"><b>${peso(x.final)}</b></td><td>${queueStatus(x)}</td>
        <td class="r nw acts">${manual ? `<button class="btn sm icon" data-act="qmove" data-k="payout" data-id="${x.id}" data-dir="-1" ${i ? "" : "disabled"}>↑</button><button class="btn sm icon" data-act="qmove" data-k="payout" data-id="${x.id}" data-dir="1" ${i < wait.length - 1 ? "" : "disabled"}>↓</button>` : ""}
          <button class="btn sm ${x.nextUp ? "primary" : ""}" data-act="payRelease" data-id="${x.id}">Pay out…</button></td></tr>`; }).join("")
        || `<tr><td colspan="8" class="empty-row">Everyone has been paid.</td></tr>`}</tbody></table></div></div>
    ${done.length ? `<details class="card"><summary class="hd"><h2>Paid</h2><span class="muted small">${plural(done.length, "member")}</span></summary>
      <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Paid on</th><th>Member</th><th class="r">Amount</th><th></th></tr></thead><tbody>
      ${done.map(x => `<tr><td class="nw">${d(x.released)}</td><td><b>${esc(x.name)}</b></td><td class="r num">${peso(x.amount)}</td>
        <td class="r"><button class="btn sm" data-act="openEntry" data-id="${esc(x.transaction_id)}">Open entry</button></td></tr>`).join("")}</tbody></table></div></details>` : ""}`;
}
function relHolds(r) {
  const on = r.settings;
  const rules = [["hold_overdue", "an overdue loan"], ["hold_savings", "missing savings"], ["hold_bank", "a payment not in the bank"]].filter(([k]) => on[k] === "1").map(x => x[1]);
  return `<div class="card"><div class="lhd"><div class="lt"><h2>On hold</h2><span class="lcount">${plural(r.held.length, "person", "people")}</span></div>
      <button class="btn sm" data-act="holdAdd">Hold someone…</button></div>
    <p class="ldesc">Held automatically for ${rules.length ? rules.join(", ") : "nothing (all automatic holds are off)"}${rules.length ? "" : ""}, or by an officer with a reason.
      Automatic holds clear by themselves once the cause is fixed. ${on.hold_bank === "1" && !r.statementsReady ? "<b>The bank check needs the statements</b> (Files page)." : ""}</p>
    <div class="bd" style="padding-top:4px"><table class="t"><thead><tr><th>Name</th><th>Why</th><th></th></tr></thead><tbody>
    ${r.held.map(h => `<tr><td class="nw"><b>${esc(h.name)}</b><div class="small muted">${h.kind === "member" ? "Member" : "Non-member"}</div></td>
      <td>${holdPills(h.holds, true)}</td>
      <td class="r nw">${h.holds.filter(x => x.holdId).map(x => `<button class="btn sm" data-act="holdLift" data-id="${x.holdId}" data-name="${esc(h.name)}">Lift hold…</button>`).join("")}</td></tr>`).join("")
      || `<tr><td colspan="3" class="empty-row">Nobody is on hold.</td></tr>`}</tbody></table></div></div>`;
}
function relRules(r) {
  const st = r.settings;
  const modeSeg = k => `<div class="seg">${Object.entries(r.modes).map(([v, l]) => `<button class="${st[k] === v ? "on" : ""}" data-act="relMode" data-k="${k}" data-v="${v}" ${adm()}>${l}</button>`).join("")}</div>`;
  const tog = (k, l, dsc) => `<label class="rule"><input type="checkbox" data-act="relToggle" data-k="${k}" ${st[k] === "1" ? "checked" : ""} ${adm()}><span><b>${l}</b><span class="small muted">${dsc}</span></span></label>`;
  const rotIds = new Set(r.rotation.map(x => x.id));
  return `<div class="two">
    <div class="card"><div class="hd"><h2>Who goes first</h2></div><div class="bd">
      ${adminNote("change the order, the rotation or the hold rules")}
      <div class="rulerow"><div><b>Loan requests</b><div class="small muted">money going out during the year</div></div>${modeSeg("order_loans")}</div>
      <div class="rulerow"><div><b>Year-end payout</b><div class="small muted">each member's final amount</div></div>${modeSeg("order_payout")}</div>
      <ul class="help-list small" style="margin:12px 0 0">
        <li><b>First come, first served</b>: by the date the request was made (payout: by when they joined).</li>
        <li><b>Officers set the order</b>: move people up and down on the list with ↑ ↓.</li>
        <li><b>Fixed rotation</b>: the turn list on the right. Anyone not on it goes after, first come first served.</li></ul></div></div>
    <div class="card"><div class="hd"><h2>Fixed rotation</h2><span class="muted small">${plural(r.rotation.length, "person", "people")}</span></div><div class="bd">
      ${r.rotation.length ? `<ol class="rot">${r.rotation.map((x, i) => `<li><span class="num muted">${i + 1}</span><b>${esc(x.name)}</b>
        <span class="grow"></span><button class="btn sm icon" data-act="rotMove" data-i="${i}" data-dir="-1" ${i ? adm() : "disabled"}>↑</button><button class="btn sm icon" data-act="rotMove" data-i="${i}" data-dir="1" ${i < r.rotation.length - 1 ? adm() : "disabled"}>↓</button>
        <button class="btn sm icon" data-act="rotRemove" data-i="${i}" ${isAdmin() ? 'title="Take off the rotation"' : adm()}>✕</button></li>`).join("")}</ol>`
        : '<p class="small muted" style="margin:0 0 10px">No rotation yet. Add people in the order they take their turn.</p>'}
      <div class="fbar" style="margin-top:10px"><select class="f" id="rot-add" style="max-width:260px" ${adm()}><option value="">Add someone…</option>
        ${r.members.filter(m => !rotIds.has(m.id)).sort((a, b) => a.name.localeCompare(b.name)).map(m => `<option value="${m.id}">${esc(m.name)}${m.kind === "member" ? "" : " (non-member)"}</option>`).join("")}</select>
        <button class="btn sm" data-act="rotAdd" ${adm()}>Add to the end</button></div></div></div></div>
    <div class="card"><div class="hd"><h2>Hold back automatically when someone has…</h2></div><div class="bd rules">
      ${tog("hold_overdue", "An overdue loan", "Any loan of theirs is behind on its monthly payments.")}
      ${tog("hold_savings", "Missing savings", "A member with a month this year (up to last month) that has no savings credited.")}
      ${tog("hold_bank", "A payment not in the bank", "A savings or loan payment they made, logged in the last " +
        `<input class="f num inline" id="bank-days" value="${esc(st.hold_bank_days)}" inputmode="numeric" ${adm()}> days, that isn't on the BPI statements.`)}
      <p class="small muted" style="margin:10px 0 0">${S.who && S.who.hasAdmin ? "The System Administrator" : "Officers"} can still release someone on hold, but must say why. That and every change here go in the audit log.</p></div></div>`;
}

// ------------------------------------------------------------------ release forms
async function requestForm(x = null) {
  if (!await needUser()) return;
  const fd = await call("form_data");
  modal({
    title: x ? "Edit loan request" : "Loan request", ok: x ? "Save changes" : "Add to the queue",
    body: `${x ? `<p class="small muted" style="margin:0 0 4px">${esc(x.name)}</p>` : `<label class="f">Who is asking</label>
        <select class="f" id="q-member">${personOptions(fd, null).replace("No one in particular", "Choose…")}<option value="new">+ Someone new…</option></select>
        <div id="q-newrow" class="hidden"><div class="fgrid"><div><label class="f">Name</label><input class="f" id="q-newname" autocomplete="off"></div>
          <div><label class="f">They are</label><select class="f" id="q-kind"><option value="non-member">a non-member</option><option value="member">a member</option></select></div></div></div>`}
      <div class="fgrid"><div><label class="f">Amount (₱)</label><input class="f num" id="q-amount" inputmode="decimal" value="${esc(x ? x.amount : "")}" placeholder="0.00" autocomplete="off"></div>
        <div><label class="f">Term (months)</label><input class="f num" id="q-term" inputmode="numeric" value="${esc(x ? String(x.term) : "")}" placeholder="e.g. 3"></div>
        <div><label class="f">Asked on</label><input class="f" type="date" id="q-date" value="${esc(x ? x.requested : TODAY())}"></div></div>
      <label class="f">Note (optional)</label><input class="f" id="q-note" value="${esc(x ? x.note || "" : "")}" autocomplete="off">
      ${x ? reasonField() + `<div class="mfoot-left"><button class="btn sm danger" data-act="reqCancel" data-id="${x.id}">Cancel this request…</button></div>` : ""}`,
    onOk: async () => {
      const v = id => ($("#" + id) || {}).value;
      if (!x) {
        const who = v("q-member");
        await call("request_add", { memberId: who && who !== "new" ? Number(who) : null, newBorrower: who === "new" ? v("q-newname") : "",
          kind: v("q-kind"), amount: cleanAmt(v("q-amount")), term: v("q-term"), requested: v("q-date"), note: v("q-note") });
        toast("Added to the loan queue.", "good");
        await afterChange();
        if (S.page !== "release") go("release", { relTab: "requests" });
      } else {
        const ch = {};
        if (cents(cleanAmt(v("q-amount"))) !== cents(x.amount)) ch.amount = cleanAmt(v("q-amount"));
        if (Number(v("q-term")) !== x.term) ch.term = Number(v("q-term"));
        if (v("q-date") !== x.requested) ch.requested = v("q-date");
        if (v("q-note") !== (x.note || "")) ch.note = v("q-note");
        if (!Object.keys(ch).length) { toast("Nothing was changed.", "bad"); return false; }
        await call("request_edit", x.id, ch, v("f-reason"));
        toast("Saved. The change is in the audit log.", "good");
        await afterChange();
      }
    },
  });
  const sel = $("#q-member");
  if (sel) sel.addEventListener("change", () => $("#q-newrow").classList.toggle("hidden", sel.value !== "new"));
}
function holdBox(x) {
  if (x.holds.length && !isAdmin()) return `<div class="gap missing" style="margin:0 0 10px"><div class="txt"><b>${esc(x.name)} is on hold</b>${holdPills(x.holds, true)}
    <p class="small" style="margin:8px 0 0">${ic("lock")} Only the System Administrator can release someone on hold.</p></div></div>`;
  return x.holds.length ? `<div class="gap missing" style="margin:0 0 10px"><div class="txt"><b>${esc(x.name)} is on hold</b>${holdPills(x.holds, true)}</div></div>
    <label class="f">Release anyway? Say why <span class="muted">(required – goes in the audit log)</span></label>
    <input class="f" id="r-override" placeholder="e.g. approved by all officers at the 15 Dec meeting" autocomplete="off">` : "";
}
async function releaseRequestForm(x) {
  if (!await needUser()) return;
  const fd = await call("form_data");
  const p = cents(x.amount), t = x.term, interest = Math.round(p * 0.05 * t);
  modal({
    title: `Release ${peso(x.amount)} to ${esc(x.name)}?`, ok: x.holds.length ? "Release anyway" : "Release loan", danger: !!x.holds.length,
    body: `${holdBox(x)}
      <div class="calc"><span>${t} month${t === 1 ? "" : "s"} at 5% = interest <b>${pesoC(interest)}</b></span><span>Total <b>${pesoC(p + interest)}</b></span>
        <span>${t} × <b>${pesoC(Math.round((p + interest) / t))}</b> a month</span></div>
      <div class="fgrid"><div><label class="f">Released on</label><input class="f" type="date" id="r-date" value="${TODAY()}"></div>
        <div><label class="f">Transfer charge (₱, optional)</label><input class="f num" id="r-charge" inputmode="decimal" placeholder="0.00"></div></div>
      <label class="f">Logged by</label><input class="f" id="r-admin" list="r-admins" value="${esc(fd.user)}" autocomplete="off"><datalist id="r-admins">${fd.admins.map(a => `<option value="${esc(a)}">`).join("")}</datalist>
      <p class="small muted" style="margin:10px 0 0">This creates the loan and records the money going out. Its schedule starts from the release date.</p>`,
    onOk: async () => {
      const res = await call("request_release", x.id, { released: $("#r-date").value, charge: cleanAmt($("#r-charge").value) || "0",
        admin: $("#r-admin").value, override: ($("#r-override") || {}).value || "" });
      toast("Released. The loan is on the Loans page.", "good");
      await afterChange();
      openLoan(res.result);
    },
  });
  $("#modal").classList.add("wide");
}
async function payoutForm(x) {
  if (!await needUser()) return;
  if (cents(x.final) <= 0) {
    modal({ title: `Nothing to pay ${esc(x.name)}`, ok: "", cancel: "Close",
      body: `<p style="margin:0">${esc(x.name)}'s final amount is ${peso(x.final)}: their unpaid loans are more than their savings and share.
        Collect the difference or settle the loans first.</p>` });
    return;
  }
  const fd = await call("form_data");
  const b = x.breakdown || {};
  modal({
    title: `Pay out ${esc(x.name)}?`, ok: x.holds.length ? "Pay out anyway" : "Pay out", danger: !!x.holds.length,
    body: `${holdBox(x)}<table class="kv">
        <tr><td>Savings</td><td class="amt num">${peso(b.savings || "0")}</td></tr>
        <tr><td>Profit share</td><td class="amt num">${peso(b.profit_share || "0")}</td></tr>
        ${cents(b.incentive || "0") ? `<tr><td>Officer incentive</td><td class="amt num">${peso(b.incentive)}</td></tr>` : ""}
        ${cents(b.loan_deductions || "0") ? `<tr class="sub"><td>Unpaid loans</td><td class="amt num">${pesoC(-cents(b.loan_deductions))}</td></tr>` : ""}
        <tr class="total"><td>Final</td><td class="amt num">${peso(x.final)}</td></tr></table>
      <div class="fgrid"><div><label class="f">Paid on</label><input class="f" type="date" id="p-date" value="${TODAY()}"></div>
        <div><label class="f">Amount paid (₱)</label><input class="f num" id="p-amount" inputmode="decimal" value="${esc(x.final)}"></div></div>
      <label class="f">Logged by</label><input class="f" id="p-admin" list="p-admins" value="${esc(fd.user)}" autocomplete="off"><datalist id="p-admins">${fd.admins.map(a => `<option value="${esc(a)}">`).join("")}</datalist>
      <label class="f">Note (optional)</label><input class="f" id="p-note" autocomplete="off">`,
    onOk: async () => {
      await call("payout_release", x.id, { date: $("#p-date").value, amount: cleanAmt($("#p-amount").value), admin: $("#p-admin").value,
        note: $("#p-note").value, override: ($("#p-override") || $("#r-override") || {}).value || "" });
      toast(`Paid out. Recorded as money out.`, "good");
      await afterChange();
    },
  });
  $("#modal").classList.add("wide");
}
async function holdForm() {
  if (!await needUser()) return;
  const fd = await call("form_data");
  modal({
    title: "Hold someone back", ok: "Put on hold",
    body: `<label class="f">Who</label><select class="f" id="h-member">${personOptions(fd, null).replace("No one in particular", "Choose…")}</select>
      ${reasonField("Why?").replace("e.g. typo in the amount, confirmed with the member", "e.g. payment under dispute, waiting for proof of transfer")}
      <p class="small muted" style="margin:8px 0 0">They stay in the queues but are skipped for every release until the hold is lifted.</p>`,
    onOk: async () => {
      if (!$("#h-member").value) { toast("Choose who.", "bad"); return false; }
      await call("hold_add", Number($("#h-member").value), $("#f-reason").value);
      toast("On hold.", "good"); await afterChange();
    },
  });
}

// ------------------------------------------------------------------ one dropdown for the whole app
// Every <select class="f"> is drawn as a Tugma picker. The <select> stays (hidden) and holds the value, so forms
// read .value and listen for "change" as before. Lists longer than COMBO_SEARCH_MIN get a search box.
const COMBO_SEARCH_MIN = 8;
const normTxt = t => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
let COMBO = null;
function comboItems(sel) {
  const out = [];
  [...sel.children].forEach(el => {
    if (el.tagName === "OPTGROUP") [...el.children].forEach(o => out.push({ v: o.value, t: o.textContent, g: el.label, dis: o.disabled }));
    else out.push({ v: el.value, t: el.textContent, g: "", dis: el.disabled });
  });
  return out.map((it, i) => ({ ...it, i, ph: i === 0 && it.v === "" && /(…|\.\.\.)$/.test(it.t.trim()) }));
}
function enhanceSelect(sel) {
  if (sel.dataset.combo) return;
  sel.dataset.combo = "1";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "f combo-btn";
  btn.style.cssText = sel.style.cssText;
  if (sel.id) btn.dataset.for = sel.id;
  sel.classList.add("combo-src");
  sel.after(btn);
  sel._comboSync = () => {
    const o = sel.selectedOptions[0];
    btn.innerHTML = `<span class="cl ${!o || o.value === "" ? "cph" : ""}">${esc(o ? o.textContent : "")}</span>${ic("chev", 14)}`;
    btn.disabled = sel.disabled;
  };
  sel._comboSync();
  sel.addEventListener("change", sel._comboSync);
  btn.addEventListener("click", () => comboOpen(sel, btn));
  btn.addEventListener("keydown", e => {
    if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) { e.preventDefault(); e.stopPropagation(); comboOpen(sel, btn); }
    else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); comboOpen(sel, btn, e.key); }
  });
}
function comboOpen(sel, btn, typed = "") {
  if (COMBO && COMBO.sel === sel) { comboClose(); return; }
  comboClose();
  const items = comboItems(sel);
  const searchable = items.filter(x => !x.ph).length > COMBO_SEARCH_MIN;
  const el = document.createElement("div");
  el.className = "combo-pop";
  el.innerHTML = `${searchable ? `<label class="combo-q">${ic("search", 14)}<input placeholder="Search ${items.filter(x => !x.ph && x.v !== "new").length}…" autocomplete="off" spellcheck="false"></label>` : ""}
    <div class="combo-list" role="listbox" tabindex="-1"></div>${searchable ? '<div class="combo-foot"></div>' : ""}`;
  document.body.appendChild(el);
  btn.classList.add("open");
  COMBO = { sel, btn, el, items, q: searchable ? typed : "", active: -1 };
  comboRender(true);
  comboPlace();
  const inp = el.querySelector("input");
  if (inp) {
    inp.value = COMBO.q;
    inp.focus();
    inp.addEventListener("input", () => { COMBO.q = inp.value; COMBO.active = 0; comboRender(); });
  } else el.querySelector(".combo-list").focus();
  el.addEventListener("keydown", comboKey);
  el.addEventListener("mousedown", e => { const b = e.target.closest(".copt"); if (b) { e.preventDefault(); comboPick(+b.dataset.i); } });
  el.addEventListener("mousemove", e => { const b = e.target.closest(".copt"); if (b && +b.dataset.k !== COMBO.active) { COMBO.active = +b.dataset.k; comboMark(); } });
}
function comboRender(first = false) {
  const c = COMBO;
  const words = normTxt(c.q).split(/\s+/).filter(Boolean);
  const hit = it => words.every(w => normTxt(it.t).includes(w));
  const vis = c.items.filter(it => !it.ph && !it.dis && (it.v === "new" || hit(it)));
  const real = vis.filter(it => it.v !== "new");
  c.vis = vis;
  if (first) c.active = Math.max(vis.findIndex(it => it.v === c.sel.value && c.sel.value !== ""), 0);
  c.active = Math.min(Math.max(c.active, 0), vis.length - 1);
  const mark = t => {
    if (!words.length) return esc(t);
    const n = normTxt(t), w = words.find(x => n.includes(x));
    if (!w) return esc(t);
    const i = n.indexOf(w);
    return esc(t.slice(0, i)) + "<mark>" + esc(t.slice(i, i + w.length)) + "</mark>" + esc(t.slice(i + w.length));
  };
  let html = "", g = null;
  vis.forEach((it, k) => {
    if (it.v !== "new" && it.g && it.g !== g) { g = it.g; html += `<div class="combo-g">${esc(g)}</div>`; }
    html += `<button type="button" class="copt ${it.v === "new" ? "new" : ""} ${it.v === c.sel.value && it.v !== "" ? "on" : ""}" data-i="${it.i}" data-k="${k}" role="option">${it.v === "new" ? esc(it.t) : mark(it.t)}</button>`;
  });
  if (!real.length) html = `<div class="combo-empty">${words.length ? `Nothing matches “${esc(c.q)}”.` : "Nothing to choose."}</div>` + html;
  c.el.querySelector(".combo-list").innerHTML = html;
  const foot = c.el.querySelector(".combo-foot");
  if (foot) foot.textContent = words.length ? `${real.length} of ${c.items.filter(x => !x.ph && x.v !== "new").length}` : "Type to narrow the list · ↑ ↓ Enter";
  comboMark();
}
function comboMark() {
  const c = COMBO;
  c.el.querySelectorAll(".copt").forEach(b => b.classList.toggle("act", +b.dataset.k === c.active));
  const a = c.el.querySelector(".copt.act");
  if (a) a.scrollIntoView({ block: "nearest" });
}
function comboPlace() {
  const c = COMBO, r = c.btn.getBoundingClientRect();
  const below = window.innerHeight - r.bottom - 12, above = r.top - 12;
  const up = below < 260 && above > below;
  const room = Math.min(up ? above : below, 380);
  c.el.style.left = Math.min(r.left, window.innerWidth - Math.max(r.width, 260) - 8) + "px";
  c.el.style.width = Math.max(r.width, 260) + "px";
  c.el.style.top = up ? "" : (r.bottom + 4) + "px";
  c.el.style.bottom = up ? (window.innerHeight - r.top + 4) + "px" : "";
  c.el.querySelector(".combo-list").style.maxHeight = Math.max(room - (c.el.querySelector(".combo-q") ? 80 : 10), 120) + "px";
}
function comboKey(e) {
  const c = COMBO;
  if (!c) return;
  e.stopPropagation();                   // Enter / Esc here must not submit or close the form behind
  if (e.key === "ArrowDown") { e.preventDefault(); c.active = Math.min(c.active + 1, c.vis.length - 1); comboMark(); }
  else if (e.key === "ArrowUp") { e.preventDefault(); c.active = Math.max(c.active - 1, 0); comboMark(); }
  else if (e.key === "Enter") { e.preventDefault(); const it = c.vis[c.active]; if (it) comboPick(it.i); }
  else if (e.key === "Escape") { e.preventDefault(); const b = c.btn; comboClose(); b.focus(); }
  else if (e.key === "Tab") { comboClose(); }
}
function comboPick(i) {
  const c = COMBO, it = c.items[i];
  if (!it) return;
  const changed = c.sel.value !== it.v;
  c.sel.value = it.v;
  const b = c.btn;
  comboClose();
  if (changed) c.sel.dispatchEvent(new Event("change", { bubbles: true }));
  b.focus();
}
function comboClose() {
  if (!COMBO) return;
  COMBO.btn.classList.remove("open");
  COMBO.el.remove();
  COMBO = null;
}
document.addEventListener("mousedown", e => { if (COMBO && !COMBO.el.contains(e.target) && !COMBO.btn.contains(e.target)) comboClose(); }, true);
document.addEventListener("scroll", e => { if (COMBO && !COMBO.el.contains(e.target)) comboClose(); }, true);
window.addEventListener("resize", comboClose);
new MutationObserver(muts => {
  for (const m of muts) {
    const t = m.target;
    if (t.tagName === "SELECT" || t.parentElement?.tagName === "SELECT") (t.closest("select")?._comboSync || (() => {}))();
    m.addedNodes.forEach(n => {
      if (n.nodeType !== 1) return;
      if (n.matches?.("select.f")) enhanceSelect(n);
      n.querySelectorAll?.("select.f").forEach(enhanceSelect);
    });
  }
}).observe(document.body, { childList: true, subtree: true });
document.querySelectorAll("select.f").forEach(enhanceSelect);

// ------------------------------------------------------------------ share: backup file export / import (merge)
function backupExportForm() {
  modal({
    title: "Export a backup", ok: "Choose where to save…",
    body: `<p style="margin:0 0 6px">Everything goes in one file: coop records, matching decisions, statements and the workbook.
        It's locked with a password, so it can be sent by chat or email or kept in the cloud.</p>
      <div class="fgrid"><div><label class="f">Password</label><input class="f" type="password" id="b-pw" autocomplete="new-password" placeholder="at least 8 characters"></div>
        <div><label class="f">Type it again</label><input class="f" type="password" id="b-pw2" autocomplete="new-password"></div></div>
      <div class="gap missing" style="margin:12px 0 0"><div class="txt small"><b>Don't lose the password.</b> Without it the file can't be opened by anyone, including you.
        Send it separately from the file (e.g. tell them in person or by phone), not in the same message.</div></div>`,
    onOk: async () => {
      const pw = $("#b-pw").value;
      if (pw.length < 8) { toast("Use a password of at least 8 characters.", "bad"); return false; }
      if (pw !== $("#b-pw2").value) { toast("The two passwords don't match.", "bad"); return false; }
      const r = await call("backup_export", pw);
      if (r.cancelled) return false;
      modal({ title: "Backup saved", ok: "", cancel: "Done",
        body: `<p style="margin:0 0 8px"><b>${esc(r.name)}</b> (${(r.size / 1048576).toFixed(1)} MB)</p>
          <div class="small muted" style="word-break:break-all">${esc(r.path)}</div>
          <p class="small" style="margin:12px 0 0">It holds ${r.records ? "the coop records, " : ""}${plural(r.statements, "statement")} and your matching decisions.
            ${r.fingerprint ? `Audit log fingerprint at export: <b class="num">${esc(r.fingerprint)}</b>.` : ""}</p>
          <p class="small muted" style="margin:8px 0 0">Anyone with the file <b>and</b> the password can see every member's records. Share both only with officers.</p>` });
      return false;
    },
  });
}
async function backupImportFlow() {
  if (!await needUser()) return;
  const f = await call("backup_pick");
  if (f.cancelled) return;
  modal({
    title: "Import a backup", ok: "Open",
    body: `<p style="margin:0 0 4px"><b>${esc(f.name)}</b></p>
      <label class="f">Password</label><input class="f" type="password" id="b-pw" autocomplete="off">
      <p class="small muted" style="margin:10px 0 0">Nothing changes yet: you'll see what the backup would add or change first.</p>`,
    onOk: async () => {
      const r = await call("backup_preview", f.path, $("#b-pw").value);
      setTimeout(() => backupPreview(r), 0);
    },
  });
}
function backupPreview(r) {
  const fr = r.from || {};
  const who = fr.by ? `${esc(fr.by)}'s copy` : "another copy";
  const when = fr.made ? ` from ${d(fr.made.slice(0, 10))} ${esc(fr.made.slice(11, 16))}` : "";
  if (r.nothing) {
    call("backup_cancel");
    modal({ title: "Already up to date", ok: "", cancel: "Close",
      body: `<p style="margin:0">Everything in <b>${esc(r.name)}</b> (${who}${when}) is already here. Nothing to import.</p>` });
    return;
  }
  const byType = o => Object.entries(o).map(([k, n]) => `${n} ${esc(k.toLowerCase())}${n === 1 ? "" : "s"}`).join(", ");
  const line = (n, txt) => n ? `<li>${txt}</li>` : "";
  const lastTxt = e => e ? `${esc(e.user || "someone")} · ${d(e.at.slice(0, 10))} ${esc(e.at.slice(11, 16))}${e.reason ? ` · “${esc(e.reason)}”` : ""}` : "no record of who";
  const val = v => v === null || v === undefined || v === "" ? '<span class="muted">empty</span>' : esc(String(v));
  const conflicts = r.conflicts.map((c, i) => `<div class="conflict">
      <div class="ch"><span class="pill warn">${esc(c.what)}</span> <b>${esc(c.title)}</b></div>
      <table class="t small"><thead><tr><th></th><th>On this computer</th><th>In the backup</th></tr></thead><tbody>
        ${c.fields.map(x => `<tr><td class="muted nw">${esc(x.field.replace(/_/g, " "))}</td><td>${val(x.ours)}</td><td>${val(x.theirs)}</td></tr>`).join("")}
        <tr><td class="muted nw">changed by</td><td>${lastTxt(c.ours)}</td><td>${lastTxt(c.theirs)}</td></tr></tbody></table>
      <div class="pick"><label><input type="radio" name="cf${i}" value="ours" data-key="${esc(c.key)}"> Keep this computer's</label>
        <label><input type="radio" name="cf${i}" value="theirs" data-key="${esc(c.key)}"> Take the backup's</label></div></div>`).join("");
  modal({
    title: r.kind === "install" ? "Set up this computer from the backup?" : "Merge this backup?",
    ok: r.kind === "install" ? "Set up" : "Merge",
    body: `<p style="margin:0 0 10px"><b>${esc(r.name)}</b> · ${who}${when}${fr.copy ? ` <span class="muted small">(copy ${esc(fr.copy)})</span>` : ""}</p>
      ${fr.intact === false ? `<div class="gap missing" style="margin:0 0 10px"><div class="txt"><b>The audit log in this backup was not intact when it was exported.</b> Check with whoever sent it before importing.</div></div>` : ""}
      ${r.kind === "install" ? `<p style="margin:0 0 8px">This computer has no coop records yet. It will get everything in the backup and from then on be a copy of its own that can be merged back.</p>` : ""}
      <ul class="help-list" style="margin:0 0 6px">
        ${line(r.new, `<b>${r.new}</b> new: ${byType(r.newByType)}`)}
        ${line(r.updated, `<b>${r.updated}</b> changed in the backup: ${byType(r.updatedByType)}`)}
        ${line(r.kept, `<b>${r.kept}</b> changed here more recently: yours are kept`)}
        ${line(r.log, `<b>${r.log}</b> audit log entries added, with who, when and why`)}
        ${line(r.decisions, `<b>${r.decisions}</b> matching decisions added`)}
        ${line(r.statements.length, `<b>${r.statements.length}</b> new statement${r.statements.length === 1 ? "" : "s"}: ${r.statements.map(esc).join(", ")}`)}
        ${r.workbook ? `<li>The workbook <b>${esc(r.workbook)}</b></li>` : ""}
      </ul>
      ${r.statementsKept.length ? `<p class="small muted" style="margin:4px 0">Kept your copy of ${r.statementsKept.map(esc).join(", ")} (the backup has a different file with the same name).</p>` : ""}
      ${r.notes.map(n => `<p class="small muted" style="margin:4px 0">${esc(n)}</p>`).join("")}
      ${r.conflicts.length ? `<h3 style="font-size:14px;margin:14px 0 4px">Changed on both computers · ${r.conflicts.length}</h3>
        <p class="small muted" style="margin:0 0 8px">Choose which version to keep for each. Your choice goes in the audit log.</p>${conflicts}` : ""}
      <p class="small muted" style="margin:12px 0 0">Your current data is backed up first (Files → Backups), so this can be undone.</p>`,
    onOk: async () => {
      const choices = {};
      for (const c of r.conflicts) {
        const el = document.querySelector(`#modal input[data-key="${CSS.escape(c.key)}"]:checked`);
        if (!el) { toast("Choose a version for every record changed on both computers.", "bad"); return false; }
        choices[c.key] = el.value;
      }
      const res = await call("backup_apply", choices);
      toast(res.installed ? "Set up from the backup." : `Merged: ${res.added} new, ${res.updated} changed${res.conflicts ? `, ${res.conflicts} chosen by you` : ""}.`, "good");
      await afterChange();
    },
  });
  $("#modal").classList.add("wide");
  $("#m-cancel").addEventListener("click", () => call("backup_cancel"));
  $("#mshade").addEventListener("click", () => call("backup_cancel"));
}

// ------------------------------------------------------------------ search
PAGES.search = async function () {
  const any = S.q || hasFilters();
  const res = any ? await call("search", S.q, S.f) : { items: [], total: 0 };
  const what = [S.q ? `“${S.q}”` : "", ...activeFilters().map(x => x[1])].filter(Boolean).join(" · ");
  setTitle("Search & filter", what || "Everything in the bank statements and the sheet");
  content().innerHTML = `<div class="page">
    ${filterBar("search")}
    <p class="explain small">Type in the search box at the top (a name, an amount like <code>5000</code>, <code>4000..6000</code> or <code>&gt;20000</code>, a month like <code>2026-03</code>), use the filters above, or both. They work together.</p>
    ${any ? `<div class="card"><div class="hd" style="padding-bottom:10px"><h2>${plural(res.total || 0, "result")}</h2>
      ${res.total ? `<span class="muted">${peso(res.in)} in · ${peso(res.out)} out${res.total > 500 ? " · showing the first 500" : ""}</span>
        <span class="grow"></span>
        <button class="btn sm primary" data-act="exportSearch" data-fmt="xlsx" title="Workbook with totals and a summary that update as you edit or filter">${ic("down", 14)}<span>Export ${res.total.toLocaleString()} to Excel</span></button>
        <button class="btn sm" data-act="exportSearch" data-fmt="csv" title="Plain rows, no formulas">CSV</button>` : ""}</div>
      <div class="list">${(res.items || []).map(x => rowHtml(x)).join("") || `<div class="empty">Nothing found. Try fewer words or filters.</div>`}</div></div>`
      : `<div class="card"><div class="empty">Search for something or pick a filter to see results.</div></div>`}</div>`;
};
let qTimer;
function leaveSearch() {
  clearTimeout(qTimer);
  if (S.page !== "search") return;
  if (S.searchPinned || hasFilters()) return go("search", { q: "" });   // stay: show what the filters find
  const back = S.beforeSearch || { page: home() };
  go(back.page, { matchTab: back.matchTab || S.matchTab });
}
function runSearch(v) {
  clearTimeout(qTimer);
  if (v) go("search", { q: v }); else leaveSearch();
}
$("#q").addEventListener("input", e => {
  clearTimeout(qTimer);
  const v = e.target.value.trim();
  if (!v) return leaveSearch();                    // emptied by typing or the ✕ button
  qTimer = setTimeout(() => runSearch(v), 350);
});
$("#q").addEventListener("search", e => runSearch(e.target.value.trim()));   // Enter or the ✕ button
$("#q").addEventListener("keydown", e => {
  if (e.key === "Enter") runSearch(e.target.value.trim());
  if (e.key === "Escape") { e.target.value = ""; leaveSearch(); e.target.blur(); }
});

// ------------------------------------------------------------------ help
PAGES.help = async function () {
  setTitle("How it works", "");
  content().innerHTML = `<div class="page"><div class="card"><div class="bd" style="line-height:1.65;max-width:820px">
    <h2 style="font-size:17px">What the app does</h2>
    <p>Tugma keeps the coop's records (members, shares, savings, loans and every deposit and withdrawal) and checks them against BPI's statements.</p>
    <ul class="help-list">
      <li><b>Coop summary</b>: savings, loan profit, the officer incentive, share per head, cash on hand and each member's payout if the year closed today.</li>
      <li><b>Loans</b>: every loan with its schedule (term in months, paid monthly, 5% interest a month), what's been paid and what's overdue.</li>
      <li><b>Members</b>: each member's savings by month, loans, profit share and entries, and the names their transfers come from.</li>
      <li><b>Release</b>: who gets a loan or their year-end payout first, and who is held back (overdue loan, missing savings, a payment not in the bank, or an officer's hold).</li>
      <li><b>Entries</b>: every peso in and out, to find, open, correct or void.</li>
      <li><b>Files → Share with others</b>: export everything into one password-protected file for another officer, or import theirs. Changes from both computers are merged; if you both changed the same record, you choose.</li>
      <li><b>Bank matching</b>: every entry lined up with the bank statements, with whatever doesn't match.</li>
      <li><b>Audit log</b>: every change to the records, with who made it, when and why.</li>
    </ul>
    <h3 style="font-size:15px">Moving off the spreadsheet</h3>
    <p>On the <b>Files</b> page, <b>Import the workbook</b> copies the Trans, Savings and Loans sheets into the app once (the Bank Accounts and Final sheets are never read).
      A report shows anything that doesn't add up first. Share per head is worked out from the members' shares and the number of officers,
      not typed-in numbers. From then on, record everything in Tugma. Once anything has been changed in the app, importing again is locked, so the workbook can't overwrite your work.</p>
    <h3 style="font-size:15px">Recording and correcting</h3>
    <ul class="help-list">
      <li><b>+ New</b> (top right) records a savings deposit, a loan payment, a new loan, other money in or out, or a new member.
        Linked records move together: a savings deposit also credits that member's month, a payment goes on the loan, and a new loan records the money going out.</li>
      <li>To correct something, open it (any entry, loan or member) and choose <b>Edit</b>. You must say why. The old and new values are kept.</li>
      <li>Something that shouldn't be there is <b>voided</b>, never deleted: it stops counting but stays visible, with the reason.</li>
    </ul>
    <h3 style="font-size:15px">Who did what: the audit log</h3>
    <p>When the app opens, choose your name (a 4-digit PIN is optional). Every change is saved with your name, the time and the reason in the <b>Audit log</b>.
      Each change is chained to the one before it, so if anyone edits the database file outside the app, the Audit log and the Coop summary say so.
      The log's <b>fingerprint</b> changes with every change. Sharing it now and then (for example in the group chat) means even a rebuilt log would be noticed.</p>
    <h3 style="font-size:15px">How it matches</h3>
    <ol class="help-list">
      <li><b>Your own matches</b> always come first.</li>
      <li><b>Same amount, close dates.</b> The bank date can be up to 5 days before or 10 days after the sheet date. A payout also matches when the bank shows ₱10 less (the InstaPay fee).</li>
      <li><b>Several sheet entries paid in one transfer</b>, e.g. savings plus a loan payment. If the app isn't sure, it lists them under <i>Possible matches</i> for you to confirm.</li>
      <li><b>One sheet entry paid in several transfers</b> on the same day, e.g. a loan released as 2 × ₱50,000.</li>
      <li><b>In and straight out.</b> Money that came in and went back out within 2 days, with neither in the sheet.</li>
      <li><b>Bank charges</b> such as fees, interest, tax, phone reloads and shop payments are never expected in the sheet.</li>
    </ol>
    <h3 style="font-size:15px">What you do</h3>
    <ul class="help-list">
      <li><b>Find match</b> links a bank transaction to the sheet entry or entries it belongs to.</li>
      <li><b>Set aside</b> takes something out of the review list, with a reason, e.g. “paid in cash to Maria”.</li>
      <li><b>Note</b> adds a comment. Notes are included in the Excel export.</li>
    </ul>
    <h3 style="font-size:15px">Missing statements</h3>
    <p>Sheet entries can only be checked on dates a statement covers. If BPI can't produce a statement (for example January 2026),
      record those dates on the <b>Files</b> page. The entries are then shown as “No statement from BPI” instead of as a problem.</p>
    <h3 style="font-size:15px">Starting over</h3>
    <p>At the bottom of the <b>Files</b> page you can <b>clear your decisions</b> (keep the files) or <b>start over completely</b>.
      Each time, the current state is saved as a backup that you can restore later, so you can do this as often as you like.</p>
    <h3 style="font-size:15px">Your files</h3>
    <p>The app works on copies kept in its workspace folder and never changes your workbook or PDFs. The coop records are in <code>tugma.db</code>,
      and your matches, notes and settings in <code>recon_state.json</code>, in the same folder.</p>
  </div></div></div>`;
};

// ------------------------------------------------------------------ drawer: find a match
async function openMatch(id) {
  const x = S.items[id];
  if (!x) return;
  const isBank = x.side === "bank";
  const sel = new Map();
  if (x.partners) x.partners.forEach(p => sel.set(p.id, p));
  closeDrawer();
  document.body.insertAdjacentHTML("beforeend", `<div id="shade"></div><div id="drawer">
    <div class="dh"><h3>Match this ${isBank ? "bank transaction" : "sheet entry"}</h3>
      <div class="target"><div class="grow">${miniHtml(x)}</div></div>
      <p class="small muted" style="margin:10px 0 6px">Tick the ${isBank ? "sheet entries" : "bank transactions"} that go with it. You can tick more than one.
        The closest amounts and dates are listed first.</p>
      <input class="f" id="cand-q" placeholder="Search by name, amount or date…" autocomplete="off"></div>
    <div class="db" id="cands"><div class="loading">Looking…</div></div>
    <div class="df"><div class="cmp" id="cmp"></div>
      <input class="f" id="link-note" placeholder="Note (optional), e.g. sent together with loan payment" style="margin-bottom:10px">
      <div class="btns" style="justify-content:flex-end"><button class="btn" data-act="closeDrawer">Cancel</button>
      <button class="btn primary" id="do-link" disabled>Match</button></div></div></div>`);
  $("#shade").addEventListener("click", closeDrawer);

  const updateCmp = () => {
    const a = cents(x.amount), b = [...sel.values()].reduce((t, y) => t + cents(y.amount), 0);
    const diff = isBank ? a - b : b - a;
    $("#cmp").innerHTML = `<span>This ${isBank ? "bank transaction" : "entry"}: <b>${pesoC(a)}</b></span>
      <span>Ticked: <b>${pesoC(b)}</b> (${sel.size})</span>
      <span>${!sel.size ? "" : diff === 0 ? '<span class="pill good">Amounts agree</span>'
        : `<span class="pill warn">Bank ${diff > 0 ? "higher" : "lower"} by ${pesoC(Math.abs(diff))}</span>`}</span>`;
    $("#do-link").disabled = !sel.size;
  };
  const load = async (q = "") => {
    const res = await call("candidates", id, q);
    const list = res.items;
    sel.forEach((v, k) => { if (!list.some(y => y.id === k)) list.unshift(v); });
    $("#cands").innerHTML = list.length ? list.map(y => {
      S.items[y.id] = y;
      const busy = ["matched", "linked", "ignored"].includes(y.status);
      return `<label class="cand ${sel.has(y.id) ? "sel" : ""}" data-id="${y.id}">
        <input type="checkbox" ${sel.has(y.id) ? "checked" : ""}>
        <span class="small">${d(y.date)}</span>
        <span>${y.side === "bank" ? `<b>${esc(y.name || y.what)}</b><div class="small muted">bank · ${esc(y.what)}</div>`
          : `<b>${esc(y.name || "(no member)")}</b> · ${esc(y.what)}<div class="small muted">${y.row ? "sheet row " + y.row : "entry " + esc(y.id)}${y.admin ? " · " + esc(y.admin) : ""}</div>`}
          ${busy ? `<span class="pill" style="margin-top:3px">${esc(y.statusText)} already</span>` : ""}</span>
        <span class="num"><b>${peso(y.amount)}</b></span></label>`;
    }).join("") : `<div class="empty">Nothing close. Try searching by name or amount.</div>`;
    $("#cands").querySelectorAll(".cand").forEach(el => el.addEventListener("change", ev => {
      const y = S.items[el.dataset.id];
      if (ev.target.checked) sel.set(y.id, y); else sel.delete(y.id);
      el.classList.toggle("sel", ev.target.checked);
      updateCmp();
    }));
    updateCmp();
  };
  let t;
  $("#cand-q").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => load(e.target.value), 250); });
  $("#do-link").addEventListener("click", async () => {
    const others = [...sel.keys()];
    const bank = isBank ? [id] : others, sheet = isBank ? others : [id];
    const res = await call("link", bank, sheet, $("#link-note").value);
    closeDrawer();
    toast(cents(res.diff) ? `Matched. The amounts differ by ${peso(res.diff, true)}.` : "Matched.", "good");
    afterChange();
  });
  load();
}
function closeDrawer() { $("#drawer")?.remove(); $("#shade")?.remove(); }

// ------------------------------------------------------------------ modal
function modal({ title, body, ok = "Save", onOk, cancel = "Cancel", danger = false }) {
  closeModal();
  document.body.insertAdjacentHTML("beforeend", `<div id="mshade"></div><div id="modal">
    <div class="mh"><h3>${title}</h3></div><div class="mb">${body}</div>
    <div class="mf"><button class="btn" id="m-cancel">${cancel}</button>${ok ? `<button class="btn primary ${danger ? "danger-solid" : ""}" id="m-ok">${ok}</button>` : ""}</div></div>`);
  $("#mshade").addEventListener("click", closeModal);
  $("#m-cancel").addEventListener("click", closeModal);
  let busy = false;
  if (ok) $("#m-ok").addEventListener("click", async () => {
    if (busy) return;                 // no double-recording on a double click
    busy = true; $("#m-ok").disabled = true;
    try { if (await onOk() !== false) closeModal(); } catch (e) { /* shown */ }
    busy = false; const b = $("#m-ok"); if (b) b.disabled = false;
  });
  const first = $("#modal input, #modal textarea");
  if (first) first.focus();
  $("#modal").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.tagName === "INPUT") $("#m-ok").click(); if (e.key === "Escape") closeModal(); });
}
function closeModal() { comboClose(); $("#modal")?.remove(); $("#mshade")?.remove(); }

function setAside(id) {
  const x = S.items[id];
  const reasons = x.side === "sheet"
    ? ["Paid in cash to an admin", "Entered twice in the sheet", "Wrong amount or date in the sheet", "Not a bank transaction"]
    : ["Not paluwagan money", "Admin's personal transfer", "Bank correction or reversal", "Interest / bank adjustment"];
  modal({
    title: "Set aside – why?",
    body: `${miniHtml(x)}<label class="f">Reason (everyone will see this)</label>
      <input class="f" id="reason" placeholder="e.g. paid cash to Maria">
      <div class="chips">${reasons.map(r => `<button class="chip" data-r="${esc(r)}">${esc(r)}</button>`).join("")}</div>`,
    ok: "Set aside",
    onOk: async () => {
      await call("dismiss", id, $("#reason").value);
      toast("Set aside. You'll find it under Matched & set aside.", "good");
      afterChange();
    },
  });
  document.querySelectorAll("#modal .chip").forEach(c => c.addEventListener("click", () => { $("#reason").value = c.dataset.r; $("#reason").focus(); }));
}

function markPersonal(id) {
  const x = S.items[id];
  const reasons = x.dir === "in"
    ? ["Holder's own deposit", "Holder's salary or personal income", "Transfer from the holder's own account"]
    : ["Holder's personal spending", "Transfer to the holder's own account", "Holder's personal bill or purchase"];
  modal({
    title: "The account holder's own money?",
    body: `${miniHtml(x)}<p class="small muted" style="margin:8px 0">It won't be matched to the sheet. It's counted under
        "Account holder's own money" instead. Undo puts it back.</p>
      <label class="f">Note (optional, everyone will see this)</label>
      <input class="f" id="reason" placeholder="e.g. holder's salary">
      <div class="chips">${reasons.map(r => `<button class="chip" data-r="${esc(r)}">${esc(r)}</button>`).join("")}</div>`,
    ok: "Mark as holder's own",
    onOk: async () => {
      const r = await call("mark_personal", id, $("#reason").value);
      if (r && r.error) return false;
      toast("Marked as the account holder's own money.", "good");
      afterChange();
    },
  });
  document.querySelectorAll("#modal .chip").forEach(c => c.addEventListener("click", () => { $("#reason").value = c.dataset.r; $("#reason").focus(); }));
}

function editNote(id) {
  const x = S.items[id];
  modal({
    title: "Note",
    body: `${miniHtml(x)}<label class="f">Your note (included in the Excel export)</label><input class="f" id="note" value="${esc(x.note)}">`,
    onOk: async () => { await call("set_note", id, $("#note").value); toast("Note saved.", "good"); afterChange(); },
  });
}

function markUnavailable(start, end) {
  const s = start ? start.slice(0, 8) + "01" : "";
  const month = start ? `${MONTHS_LONG[Number(start.slice(5, 7)) - 1]} ${start.slice(0, 4)}` : "";
  modal({
    title: "BPI can't provide a statement for these dates",
    body: `<p style="margin:0 0 6px">Sheet entries on these dates will show as <i>No statement from BPI</i> and won't be counted as problems. You can remove this later.</p>
      <div class="row"><div><label class="f">From</label><input class="f" type="date" id="u-start" value="${s}"></div>
      <div><label class="f">To</label><input class="f" type="date" id="u-end" value="${end || ""}"></div></div>
      <label class="f">Reason</label><input class="f" id="u-reason" value="${month ? `BPI could not generate the ${month} statement` : ""}" placeholder="e.g. BPI could not generate the January 2026 statement">`,
    onOk: async () => {
      const a = $("#u-start").value, b = $("#u-end").value;
      if (!a || !b) { toast("Please choose both dates.", "bad"); return false; }
      await call("mark_unavailable", a, b, $("#u-reason").value);
      toast("Saved. These dates are recorded as not available from BPI.", "good");
      afterChange();
    },
  });
}

// ------------------------------------------------------------------ actions (event delegation)
const ACTS = {
  pickStmts: async () => { const r = await call("pick_statements"); showMsgs(r); afterChange(); },
  pickWb: async () => { const r = await call("pick_workbook"); showMsgs(r); afterChange(); },
  rmStmt: el => modal({
    title: "Remove this statement?", ok: "Remove",
    body: `<b>${esc(el.dataset.name)}</b> will no longer be used. A copy is kept in the workspace's <code>old/</code> folder, and your original file isn't touched.`,
    onOk: async () => { showMsgs(await call("remove_statement", el.dataset.name)); afterChange(); },
  }),
  markUnav: el => markUnavailable(el.dataset.start, el.dataset.end),
  unmarkUnav: async el => { await call("unmark_unavailable", el.dataset.start, el.dataset.end); toast("Removed."); afterChange(); },
  startOver: el => {
    const all = el.dataset.files === "1";
    modal({
      title: all ? "Start over completely?" : "Clear my decisions?",
      ok: all ? "Start over" : "Clear decisions",
      body: all
        ? `<p style="margin:0 0 8px">This empties the app so you can add the statements and workbook again from the beginning. It removes:</p>
           <ul class="help-list"><li>the statements and the workbook from the app (your original files aren't touched)</li>
           <li>your matches, set-asides, notes, bank names and the dates BPI can't provide</li></ul>
           <p style="margin:8px 0 0">Everything is kept in a backup first, so you can restore it from this page.</p>`
        : `<p style="margin:0 0 8px">This keeps the statements and the workbook, and clears what you've decided:</p>
           <ul class="help-list"><li>matches you made, items you set aside, and notes</li>
           <li>bank names you assigned, and the dates BPI can't provide</li></ul>
           <p style="margin:8px 0 0">The app's own automatic matches come back straight away. A backup is kept, so you can restore it from this page.</p>`,
      onOk: async () => {
        const r = await call("start_over", all);
        toast(r.backup ? `Done. The previous state was saved as a backup (${r.backup}).` : "Done. There was nothing to back up.", "good");
        afterChange();
      },
    });
  },
  restore: el => modal({
    title: "Restore this backup?", ok: "Restore",
    body: `<p style="margin:0">The app goes back to how it was at <b>${esc(el.dataset.name)}</b>.
      What's here now is saved as a new backup first, so you can undo this too.</p>`,
    onOk: async () => { await call("restore_backup", el.dataset.name); toast("Restored.", "good"); afterChange(); },
  }),
  toSummary: () => go(home()),
  toReview: () => go("matching", { matchTab: S.lastReview || "suggestions" }),
  goFiles: () => go("files"),
  goMatching: () => go("matching", { matchTab: "overview" }),
  openList: el => {
    const t = el.dataset.target;
    if (!t) return;
    if (t === "files") return go("files");
    return go("matching", { matchTab: t });
  },
  tab: el => go("matching", { matchTab: el.dataset.tab }),
  matchGroup: el => go("matching", { matchTab: { overview: "overview", review: S.lastReview || "suggestions", done: S.lastDone || "matched" }[el.dataset.g] }),
  goLoans: el => go("loans", { loanTab: el.dataset.tab || "open" }),
  loanTab: el => go("loans", { loanTab: el.dataset.tab }),
  openLoan: el => openLoan(el.dataset.id),
  memTab: el => go("members", { memTab: el.dataset.tab }),
  memberId: el => {
    S.memberId = Number(el.dataset.id);
    document.querySelectorAll("tr[data-act=memberId]").forEach(r => r.classList.toggle("sel", r === el));
    renderCoopMember(S.memberId);
  },
  goMemberId: el => { closeDrawer(); go("members", { memTab: "list", memberId: Number(el.dataset.id) }); },
  importWb: () => importFlow(),
  match: el => openMatch(el.dataset.id),
  setAside: el => setAside(el.dataset.id),
  personal: el => markPersonal(el.dataset.id),
  goNames: () => go("members", { memTab: "names" }),
  merchantToggle: async el => {
    const on = el.checked;
    await call("set_merchant_personal", on);
    toast(on ? "Card and shop payments now count as the holder's own spending." : "Card and shop payments are no longer counted as the holder's.", "good");
    afterChange();
  },
  holderToggle: async el => {
    const on = el.checked;
    await call("set_holder", el.dataset.name, on);
    toast(on ? `${el.dataset.name} is now treated as the account holder.` : `${el.dataset.name} is no longer treated as the account holder.`, "good");
    afterChange();
  },
  findRow: el => { $("#q").value = el.dataset.q; go("search", { q: el.dataset.q, pinned: true }); },
  note: el => editNote(el.dataset.id),
  undo: async el => { const r = await call("undo", el.dataset.id); if (r && r.error) return; toast("Undone."); afterChange(); },
  accept: async el => {
    await call("link", el.dataset.bank.split(","), el.dataset.sheet.split(","), "confirmed: " + el.dataset.why);
    toast("Matched.", "good"); afterChange();
  },
  passOk: async el => {
    await call("dismiss_pair", el.dataset.bank.split(","), "In and straight back out – not paluwagan money");
    toast("Set aside.", "good"); afterChange();
  },
  member: el => {
    S.member = el.dataset.member;
    document.querySelectorAll("tr[data-act=member]").forEach(r => r.classList.toggle("sel", r === el));
    renderMember(S.member);
  },
  saveAlias: async el => {
    const inp = $("#alias-" + el.dataset.i);
    await call("set_alias", inp.dataset.name, inp.value);
    toast(inp.value ? `${inp.dataset.name} is now ${inp.value}. Matching updated.` : "Cleared.", "good");
    afterChange();
  },
  closeDrawer: () => closeDrawer(),
  fset: el => setFilter(el.dataset.k, S.f[el.dataset.k] === el.dataset.v ? "" : el.dataset.v),
  ftoggle: el => {
    const k = el.dataset.k, v = el.dataset.v, cur = new Set(S.f[k] || []);
    cur.has(v) ? cur.delete(v) : cur.add(v);
    setFilter(k, cur.size ? [...cur] : "");
  },
  fclear: el => {
    const [k, v] = el.dataset.k.split(/:(.*)/s);
    if (k === "dates") { delete S.f.from; delete S.f.to; }
    else if (k === "amount") { delete S.f.min; delete S.f.max; }
    else if (v !== undefined) { S.f[k] = (S.f[k] || []).filter(x => x !== v); if (!S.f[k].length) delete S.f[k]; }
    else delete S.f[k];
    go(S.page);
  },
  fclearall: () => { S.f = S.f.sort ? { sort: S.f.sort } : {}; go(S.page); },
  fmore: () => { S.moreFilters = !S.moreFilters; S.pop = null; go(S.page); },
  fpop: el => { S.pop = S.pop === el.dataset.v ? null : el.dataset.v; go(S.page).then(() => $("#pf-mem")?.focus()); },
  fdates: el => { const [a, b] = el.dataset.v.split("|"); if (a) S.f.from = a; else delete S.f.from;
    if (b) S.f.to = b; else delete S.f.to; S.pop = null; go(S.page); },
  fdatesapply: () => {
    let a = $("#pf-from").value, b = $("#pf-to").value;
    if (!a || !b) return toast("Pick both dates.", "bad");
    if (a > b) [a, b] = [b, a];
    S.f.from = a; S.f.to = b; S.pop = null; go(S.page);
  },
  famt: el => { const a = el.dataset.min, b = el.dataset.max; if (a) S.f.min = a; else delete S.f.min;
    if (b) S.f.max = b; else delete S.f.max; S.pop = null; go(S.page); },
  famtapply: () => {
    let a = cleanAmt($("#pf-min").value), b = cleanAmt($("#pf-max").value);
    if ((a && isNaN(Number(a))) || (b && isNaN(Number(b)))) return toast("Amounts must be numbers, e.g. 5000", "bad");
    if (a && b && Number(a) > Number(b)) [a, b] = [b, a];
    if (a) S.f.min = a; else delete S.f.min; if (b) S.f.max = b; else delete S.f.max;
    S.pop = null; go(S.page);
  },
  fmember: el => setFilter("member", el.dataset.v),
  fsort: el => setFilter("sort", el.dataset.v === "date" ? "" : el.dataset.v),
  howfound: () => { S.howOpen = !S.howOpen; document.querySelector(".howfound")?.classList.toggle("hidden", !S.howOpen); },
  exportSearch: async el => {
    el.disabled = true;
    try {
      const label = activeFilters().map(x => x[1]).join(" · ");
      const r = await call("export_search", S.q || "", S.f, el.dataset.fmt, label);
      if (r && r.ok) toast(`Saved ${plural(r.rows, "row")} to ${r.name}`, "good");
    } finally { el.disabled = false; }
  },
  fsearch: () => go("search", { q: "", pinned: true }),
  reject: async el => {
    await call("reject", el.dataset.bank.split(",").filter(Boolean), el.dataset.sheet.split(",").filter(Boolean));
    toast("Noted – the app won't pair these again. They're back in the review lists.", "good"); afterChange();
  },
  confirm: async el => {
    await call("confirm", el.dataset.bank.split(","), el.dataset.sheet.split(","));
    toast("Confirmed.", "good"); afterChange();
  },
  unreject: async el => { await call("unreject", Number(el.dataset.i)); toast("Undone."); afterChange(); },
  why: async el => {
    const panel = $("#why-" + el.dataset.id);
    if (!panel.classList.contains("hidden")) { panel.classList.add("hidden"); el.textContent = "Why no match? ▾"; return; }
    panel.innerHTML = '<div class="muted small">Looking…</div>';
    panel.classList.remove("hidden");
    el.textContent = "Why no match? ▴";
    const r = await call("why", el.dataset.id);
    panel.innerHTML = checksHtml(r.checks);
  },
  copyRef: async el => { await call("copy_text", S.items[el.dataset.id].ref.text); toast("Reference copied."); },
  copyCard: async el => { await call("copy_text", S.cards[el.dataset.key]); toast("References copied – paste them into a message or note."); },
  openPdf: async el => {
    const r = await call("open_statement", el.dataset.file);
    if (!r.ok) toast("That statement isn't in the workspace any more.", "bad");
  },
  openWb: () => call("open_workbook"),
  // records & audit
  who: () => whoGate(),
  openEntry: el => openEntry(el.dataset.id),
  editEntry: () => entryForm({ entry: S.entry }),
  voidEntry: () => voidForm({ what: "entry", detail: `${esc(S.entry.type)} · ${peso(S.entry.amount)} · ${esc(S.entry.member || "")} on ${d(S.entry.date)}${S.entry.type.toLowerCase() === "savings" ? ". The member's savings credit is voided with it." : S.entry.type.toLowerCase() === "loan payments" ? ". The payment is taken off the loan." : "."}`,
    onVoid: async r => { await call("void_entry", S.entry.id, r); const id = S.entry.id; closeDrawer(); openEntry(id); } }),
  editLoan: () => loanForm(S.loan),
  voidLoan: () => voidForm({ what: "loan", detail: `${esc(S.loan.borrower)} · ${peso(S.loan.principal)} released ${d(S.loan.released)}. Its release entry is voided with it. A loan with payments can't be voided: void the wrong payments first.`,
    onVoid: async r => { await call("void_loan", S.loan.id, r); closeDrawer(); } }),
  payLoan: el => { closeDrawer(); entryForm({ type: "Loan Payments", loanId: Number(el.dataset.id) }); },
  editMember: () => memberForm(S.mem),
  adjustSav: () => adjustForm(S.mem),
  memSavings: () => entryForm({ type: "Savings", memberId: S.mem.id }),
  memLoan: () => loanForm(null, S.mem.id),
  eshow: el => { S.ef.show = el.dataset.v; PAGES.entries(); },
  apage: el => { S.af.offset = Number(el.dataset.o); PAGES.audit().then(() => content().scrollTo(0, 0)); },
  copyFp: async el => { await call("copy_text", `Tugma audit log fingerprint ${el.dataset.fp} (${new Date().toLocaleString()})`); toast("Fingerprint copied."); },
  goAudit: () => go("audit"),
  backupExport: () => backupExportForm(),
  userAdd: () => userAddForm(),
  userRole: el => userRoleForm(Number(el.dataset.id)),
  userClearPin: el => userClearPinForm(Number(el.dataset.id)),
  myPin: () => myPinForm(),
  backupImport: () => backupImportFlow(),
  // shared toolbar
  tpop: el => { S.pop = S.pop === el.dataset.v ? null : el.dataset.v; go(S.page); },
  tset: el => { const o = S[el.dataset.st]; if (el.dataset.v) o[el.dataset.k] = el.dataset.v; else delete o[el.dataset.k]; o.offset = 0; S.pop = null; go(S.page); },
  tdates: el => { const o = S[el.dataset.st]; o.from = el.dataset.from; o.to = el.dataset.to; o.offset = 0; S.pop = null; go(S.page); },
  tdatesapply: el => { const o = S[el.dataset.st]; o.from = $("#tp-from").value; o.to = $("#tp-to").value; o.offset = 0; S.pop = null; go(S.page); },
  // release
  relTab: el => go("release", { relTab: el.dataset.tab }),
  qmove: async el => { await call("queue_move", el.dataset.k, Number(el.dataset.id), Number(el.dataset.dir)); go("release"); },
  reqEdit: el => requestForm(S.rel.loans.find(x => x.id === Number(el.dataset.id))),
  reqRelease: el => releaseRequestForm(S.rel.loans.find(x => x.id === Number(el.dataset.id))),
  reqCancel: el => { const x = S.rel.loans.find(y => y.id === Number(el.dataset.id));
    modal({ title: `Cancel ${esc(x.name)}'s request?`, ok: "Cancel request", cancel: "Keep it", danger: true,
      body: `<p style="margin:0 0 6px">${peso(x.amount)} for ${x.term} month${x.term === 1 ? "" : "s"}, asked ${d(x.requested)}. It leaves the queue but stays in the history.</p>${reasonField("Why?")}`,
      onOk: async () => { await call("request_cancel", x.id, $("#f-reason").value); toast("Cancelled.", "good"); await afterChange(); } }); },
  payStart: async () => { if (!await needUser()) return; const r = await call("payouts_start", S.rel.year); toast(`${plural(r.result, "member")} added to the payout list.`, "good"); afterChange(); },
  payRelease: el => payoutForm(S.rel.payouts.find(x => x.id === Number(el.dataset.id))),
  holdAdd: () => holdForm(),
  holdMember: async () => { if (!await needUser()) return;
    modal({ title: `Hold ${esc(S.mem.name)} back?`, ok: "Put on hold",
      body: `<p class="small muted" style="margin:0 0 4px">They stay in the release queues but are skipped until the hold is lifted.</p>${reasonField("Why?")}`,
      onOk: async () => { await call("hold_add", S.mem.id, $("#f-reason").value); toast("On hold.", "good"); await afterChange(); } }); },
  holdLift: async el => { if (!await needUser()) return;
    modal({ title: `Lift ${esc(el.dataset.name)}'s hold?`, ok: "Lift hold", body: reasonField("Why can they be released now?"),
      onOk: async () => { await call("hold_lift", Number(el.dataset.id), $("#f-reason").value); toast("Hold lifted.", "good"); await afterChange(); } }); },
  relMode: async el => { if (!await needUser()) return; await call("release_setting", el.dataset.k, el.dataset.v, ""); toast("Order changed. It's in the audit log.", "good"); go("release"); },
  relToggle: async el => { if (!await needUser()) { el.checked = !el.checked; return; } await call("release_setting", el.dataset.k, el.checked ? "1" : "0", ""); go("release"); },
  rotAdd: async () => { const v = $("#rot-add").value; if (!v) return; if (!await needUser()) return;
    await call("rotation_set", [...S.rel.rotation.map(x => x.id), Number(v)], ""); go("release"); },
  rotMove: async el => { if (!await needUser()) return; const ids = S.rel.rotation.map(x => x.id), i = Number(el.dataset.i), j = i + Number(el.dataset.dir);
    [ids[i], ids[j]] = [ids[j], ids[i]]; await call("rotation_set", ids, ""); go("release"); },
  rotRemove: async el => { if (!await needUser()) return; const ids = S.rel.rotation.map(x => x.id); ids.splice(Number(el.dataset.i), 1);
    await call("rotation_set", ids, ""); go("release"); },
};
document.addEventListener("change", async e => {
  if (e.target.id !== "bank-days") return;
  if (!await needUser()) return;
  try { await call("release_setting", "hold_bank_days", e.target.value.trim(), ""); toast("Saved.", "good"); } catch (err) { /* shown */ }
  go("release");
});
document.addEventListener("click", e => {
  const el = e.target.closest("[data-act]");
  if (!el || !el.dataset.act || !ACTS[el.dataset.act]) return;
  e.preventDefault();
  ACTS[el.dataset.act](el);
});
$("#btn-export").innerHTML = ic("down") + "<span>Export to Excel</span>";
$("#btn-folder").innerHTML = ic("folder") + "<span>Open workspace folder</span>";
$("#btn-export").addEventListener("click", async () => {
  const r = await call("export");
  toast(`Saved ${r.name} in the workspace folder.`, "good");
});
$("#btn-folder").addEventListener("click", () => call("reveal_folder"));
$("#btn-who").addEventListener("click", () => whoGate());
$("#btn-new").addEventListener("click", () => newMenu());

function showMsgs(r) { (r?.messages || []).forEach(m => toast(m.text, m.ok ? "good" : "bad")); }
async function afterChange() {
  const y = content().scrollTop;
  await refreshBadges();
  await loadWho();
  await go(S.page);
  content().scrollTop = y;
}

// ------------------------------------------------------------------ drag & drop (paths arrive via Python)
let dragDepth = 0;
window.addEventListener("dragenter", e => { e.preventDefault(); dragDepth++; document.body.classList.add("dragging"); });
window.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; document.body.classList.remove("dragging"); } });
window.addEventListener("dragover", e => e.preventDefault());
window.addEventListener("drop", e => { e.preventDefault(); dragDepth = 0; document.body.classList.remove("dragging"); });
window.app = {
  dropped: async res => { showMsgs(res); await afterChange(); if (S.page !== "files") go("files"); },
};

// ------------------------------------------------------------------ start
async function start() {
  await refreshBadges();
  const w = await loadWho();
  if (w.db && !w.user) whoGate();
  const f = S.files;
  go(f && f.coop && f.coop.db ? "coop" : f && f.ready && !f.periods.some(p => p.status === "missing") ? "matching" : "files");
}
if (window.pywebview && window.pywebview.api) start();
else window.addEventListener("pywebviewready", start);
