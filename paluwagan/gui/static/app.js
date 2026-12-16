/* Tugma (Paluwagan reconciler) – window UI. Talks to Python through window.pywebview.api. */
"use strict";

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
const content = () => $("#content");
const S = {
  page: "files", reviewTab: "suggestions", doneTab: "matched", member: null, q: "",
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
async function go(page, opts = {}) {
  if (page === "search" && S.page !== "search") {
    S.beforeSearch = { page: S.page, reviewTab: S.reviewTab, doneTab: S.doneTab };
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
      const rb = $("#b-review");
      rb.textContent = n.toLocaleString();
      rb.classList.toggle("hidden", !n);
      rb.classList.toggle("hot", n > 0);
      $("#subtitle").dataset.period = range(s.start, s.end);
    }
  } catch (e) { /* toast already shown */ }
}

// ------------------------------------------------------------------ files page
PAGES.files = async function () {
  setTitle("Your files", "Add every BPI statement and the Paluwagan workbook");
  const f = S.files = await call("files");
  const bk = (await call("backups")).backups;
  const st = f.statements, wb = f.workbook;
  const stOk = st.some(s => !s.error);
  const wbOk = wb && !wb.error;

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
    <div class="card"><div class="hd"><span class="step ${stOk ? "done" : ""}">1</span><h2>BPI bank statements</h2>
      <div class="right"><button class="btn primary" data-act="pickStmts">Add statements…</button></div></div>
      <div class="bd"><p class="lead">Add <b>every</b> statement PDF for the account, so every date in the sheet can be checked.
        You can pick several at once. Each one is checked against the totals BPI prints on it.</p>
        <table class="t"><thead><tr><th>Period</th><th>Size</th><th>Check</th><th></th></tr></thead><tbody>${stRows}</tbody></table>
        ${accWarn}
      </div></div>

    <div class="card"><div class="hd"><span class="step ${wbOk ? "done" : ""}">2</span><h2>Paluwagan workbook</h2>
      <div class="right"><button class="btn ${wbOk ? "" : "primary"}" data-act="pickWb">${wbOk ? "Choose a newer copy…" : "Choose workbook…"}</button></div></div>
      <div class="bd"><p class="lead">The Excel file with the <b>${esc(f.sheet)}</b> sheet, where the admins log every deposit and withdrawal.
        Choose it again whenever it has been updated.</p>
        ${wb ? (wb.error ? `<div class="gap missing"><div class="txt"><b>${esc(wb.name)}</b>: ${esc(wb.error)}</div></div>`
          : `<div class="target"><div class="grow"><b>${esc(wb.name)}</b><div class="small muted">${plural(wb.rows, "entry", "entries")} on the ${esc(f.sheet)} sheet · ${range(wb.first, wb.last)}</div></div><span class="pill good">✓ Ready</span></div>`)
        : `<div class="muted">No workbook yet.</div>`}
        <div class="drop">Or drag statement PDFs and the workbook from Finder or File Explorer and drop them anywhere in this window.</div>
      </div></div>

    <div class="card"><div class="hd"><span class="step ${f.periods.some(p => p.status === "missing") ? "" : "done"}">3</span><h2>Which dates have a statement</h2></div>
      <div class="bd">${coverageHtml(f)}</div></div>

    <div class="btns" style="justify-content:flex-end;margin-bottom:18px">
      <button class="btn good" data-act="toSummary" ${f.ready ? "" : "disabled"}>Go to the summary →</button>
    </div>

    ${startOverHtml(bk)}
  </div>`;
};

function startOverHtml(bk) {
  const rows = bk.length ? bk.map(b => {
    const [day, time] = b.name.split(" ");
    const label = b.name.includes(" – ") ? b.name.split(" – ").slice(1).join(" – ") : "";
    const what = [b.statements ? plural(b.statements, "statement") : "", b.workbooks.length ? b.workbooks.map(esc).join(", ") : "",
      plural(b.decisions, "decision")].filter(Boolean).join(" · ");
    return `<tr><td><b>${d(day)}</b> <span class="muted">${time ? time.slice(0, 2) + ":" + time.slice(2, 4) + ":" + time.slice(4, 6) : ""}</span>
        ${label ? `<div class="small muted">${esc(label)}</div>` : ""}</td><td class="small">${what}</td>
      <td class="r"><button class="btn sm" data-act="restore" data-name="${esc(b.name)}">Restore</button></td></tr>`;
  }).join("") : `<tr><td colspan="3" class="muted">No backups yet. One is made every time you start over.</td></tr>`;
  return `<div class="card"><div class="hd"><h2>Start over</h2></div><div class="bd">
    <p class="lead">Begin again whenever you like. Nothing is deleted: what's here now is saved as a backup first, and you can restore it below.</p>
    <div class="btns">
      <button class="btn" data-act="startOver" data-files="0">Clear my decisions…</button>
      <button class="btn danger" data-act="startOver" data-files="1">Start over completely…</button>
    </div>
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
PAGES.summary = async function () {
  const s = await call("summary");
  if (s.notReady) return notReady();
  S.counts = s.counts;
  setTitle("Summary", `${range(s.start, s.end)} · ${plural(s.statements, "statement")} · ${s.workbook}`);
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

  content().innerHTML = `<div class="page">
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
};

function holderHtml(h, f) {
  const net = cents(h.net);
  const none = !h.lines && !h.merchantLines;
  const netText = net > 0 ? "The holder put in more of their own money than they took out, so this much of the bank balance is theirs."
    : net < 0 ? "The holder took out more of their own money than they put in. Unless there's another explanation, the difference came out of paluwagan money."
    : none ? "Nothing is marked yet." : "What the holder put in and took out cancels out.";
  const holder = `<div class="card"><div class="hd"><h2>Account holder's own money</h2></div><div class="bd">
    <p class="small muted" style="margin:0 0 10px">This account also carries the account holder's personal money. Mark bank lines as
      <span class="pill holder">Account holder's own</span> with the <b>Holder's own</b> button, or say which bank names are the holder on the
      <a href="#" data-act="goNames">Bank names</a> page. Those lines are kept out of the matching.</p>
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
    Add the BPI statements and the Paluwagan workbook first.<div style="margin-top:14px">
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
      : `sheet row ${p.row}, ${esc(p.name)} ${esc(p.what)} ${peso(p.amount)}`).join("; ")}</div>`;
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

async function listPage(tabs, key, title) {
  const tab = S[key];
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
  content().innerHTML = `<div class="page">
    <nav class="tabbar">${tabs.map(t => `<button class="tb ${t[0] === tab ? "on" : ""}" data-act="tab" data-key="${key}" data-tab="${t[0]}">${t[1]}${showCount(t[0])}</button>`).join("")}</nav>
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
PAGES.review = () => listPage(REVIEW_TABS, "reviewTab", "To review");
PAGES.done = () => listPage(DONE_TABS, "doneTab", "Matched & set aside");

// ------------------------------------------------------------------ members
PAGES.members = async function () {
  const res = await call("members");
  if (res.notReady) return notReady();
  setTitle("Members", "Each member's sheet entries and whether the bank shows them");
  const ms = res.members;
  if (!S.member && ms.length) S.member = ms[0].member;
  const rows = ms.map(m => `<tr class="click ${m.member === S.member ? "sel" : ""}" data-act="member" data-member="${esc(m.member)}">
      <td><b>${esc(m.member)}</b>${m.bankNames ? `<div class="small muted">${esc(m.bankNames)}</div>` : ""}</td>
      <td class="r num">${m.found}/${m.rows}</td>
      <td class="r">${m.open ? `<span class="pill warn">${m.open} · ${peso(m.openAmount)}</span>` : `<span class="pill good">✓</span>`}</td></tr>`).join("");
  content().innerHTML = `<div class="page"><div class="split">
    <div class="card"><div class="scroll"><table class="t"><thead><tr><th>Member</th><th class="r">Found</th><th class="r">Not in bank</th></tr></thead>
      <tbody>${rows}</tbody></table></div></div>
    <div class="card" id="member-detail"><div class="loading">Loading…</div></div></div></div>`;
  if (S.member) renderMember(S.member);
};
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

// ------------------------------------------------------------------ cross-checks (Savings & Loans sheets)
const BANK_PILL = { "in bank": ["good", "In bank"], "not in bank": ["warn", "Not in bank"], "partly in bank": ["warn", "Partly in bank"],
  "no statement": ["", "No statement"], "set aside": ["", "Set aside"] };
const bankPill = st => st ? `<span class="pill ${BANK_PILL[st]?.[0] || ""}">${esc(BANK_PILL[st]?.[1] || st)}</span>` : "";
const money0 = v => cents(v) ? peso(v) : '<span class="muted">–</span>';
const diffCell = v => cents(v) ? `<b style="color:var(--warn)">${peso(v, true)}</b>` : '<span class="pill good">✓</span>';

PAGES.checks = async function () {
  const res = await call("crosschecks");
  if (res.notReady) return notReady();
  setTitle("Cross-checks", "Trans compared with the workbook's own Savings and Loans sheets");
  const tab = S.checksTab || "savings";
  const tabs = [["savings", "Savings sheet"], ["loans", "Loans sheet"], ["payments", "Loan payments"]];
  let body = "";
  if (tab === "savings") body = savingsHtml(res.savings);
  else if (tab === "loans") body = loansHtml(res.loans);
  else body = paymentsHtml(res.loans);
  content().innerHTML = `<div class="page">
    <p class="explain">Because the account also holds the account holder's personal money, the bank alone can't show what the paluwagan
      <i>should</i> have. The workbook keeps two more records: the <b>Savings</b> sheet (what each member is credited with) and the
      <b>Loans</b> sheet (every loan released and what's been paid back). Here each is compared with the Trans log, and each Trans entry
      is followed through to the bank. The workbook is only read, never changed.</p>
    <nav class="tabbar">${tabs.map(t => `<button class="tb ${t[0] === tab ? "on" : ""}" data-act="checksTab" data-tab="${t[0]}">${t[1]}</button>`).join("")}</nav>
    ${body}</div>`;
};

function savingsHtml(sv) {
  if (!sv) return `<div class="card"><div class="empty">The workbook has no Savings sheet.</div></div>`;
  const t = sv.totals;
  const rows = sv.members.map(x => `<tr>
      <td><b>${esc(x.member)}</b><div class="small muted">Savings row ${x.row} · ${x.months_credited} month(s) credited${x.credited_to ? ", up to " + esc(x.credited_to) : ""}${x.trans_names.length && x.trans_names.join() !== x.member ? " · in Trans as " + x.trans_names.map(esc).join(", ") : ""}</div></td>
      <td class="r num">${peso(x.credited)}</td><td class="r num">${peso(x.logged)}</td><td class="r num">${diffCell(x.diff)}</td>
      <td class="r num">${money0(x.in_bank)}</td><td class="r num">${cents(x.not_in_bank) ? `<span style="color:var(--warn)">${peso(x.not_in_bank)}</span>` : '<span class="muted">–</span>'}</td>
      <td class="r num">${money0(x.no_statement)}</td>
      <td class="r">${x.trans_names.length ? `<button class="btn sm" data-act="goMember" data-member="${esc(x.trans_names[0])}">Entries</button>` : ""}</td></tr>`).join("");
  const extra = sv.not_on_savings_sheet.map(x => `<tr><td><b>${esc(x.member)}</b><div class="small muted">no clear match on the Savings sheet</div></td>
      <td class="r muted">–</td><td class="r num">${peso(x.logged)}</td><td></td><td class="r num">${money0(x.in_bank)}</td>
      <td class="r num">${money0(x.not_in_bank)}</td><td class="r num">${money0(x.no_statement)}</td>
      <td class="r"><button class="btn sm" data-act="goMember" data-member="${esc(x.member)}">Entries</button></td></tr>`).join("");
  return `<div class="tiles">
      <div class="card tile"><div class="k">Credited on the Savings sheet</div><div class="v num">${peso(t.credited)}</div>
        <div class="d">Logged as Savings in Trans: ${peso(t.logged)}. ${cents(t.credited) !== cents(t.logged) ? `<b>${pesoC(Math.abs(cents(t.credited) - cents(t.logged)))} ${cents(t.credited) > cents(t.logged) ? "more credited than logged" : "more logged than credited"}</b>.` : "They agree."}</div></div>
      <div class="card tile"><div class="k">Logged savings found in the bank</div><div class="v num">${peso(t.in_bank)}</div>
        <div class="d">${peso(t.not_in_bank)} not in the bank · ${peso(t.no_statement)} on dates with no statement${cents(t.set_aside) ? ` · ${peso(t.set_aside)} set aside` : ""}</div></div>
    </div>
    <div class="card"><div class="bd" style="padding-top:8px"><table class="t"><thead><tr><th>Member</th><th class="r">Credited (Savings)</th>
      <th class="r">Logged (Trans)</th><th class="r">Credited − logged</th><th class="r">In bank</th><th class="r">Not in bank</th><th class="r">No statement</th><th></th></tr></thead>
      <tbody>${rows}${extra}</tbody></table>
      <p class="small muted" style="margin:10px 0 0"><b>Credited − logged</b> above zero means the member is credited with savings that no Trans entry shows
        being paid. Below zero means more was logged than credited, which can be an advance or a payment logged as Savings by mistake.
        <b>Not in bank</b> is logged savings the bank statements don't show, which may be cash an admin kept or never deposited.</p></div></div>`;
}

function loansHtml(lo) {
  if (!lo) return `<div class="card"><div class="empty">The workbook has no Loans sheet.</div></div>`;
  const t = lo.totals;
  const odd = lo.loans.filter(x => !x.trans || x.note || x.bank !== "in bank");
  const S2 = S.loansAll ? lo.loans : odd;
  const rows = S2.map(x => `<tr>
      <td>${x.released ? d(x.released) : "?"}</td>
      <td><b>${esc(x.name)}</b><div class="small muted">Loans row ${x.row}${x.membership ? " · " + esc(x.membership) : ""}${x.status ? " · " + esc(x.status) : ""}</div></td>
      <td class="r num">${peso(x.principal)}</td>
      <td>${x.trans ? `<button class="lnk" data-act="findRow" data-q="R${x.trans_rows[0]}">Trans row ${x.trans_rows.join(" + ")}</button>` : '<span class="pill warn">Not in Trans</span>'}</td>
      <td>${x.trans ? bankPill(x.bank) : ""}</td>
      <td class="wrap small">${esc(x.note)}</td></tr>`).join("");
  const unl = lo.releases_not_on_loans_sheet.map(x => `<tr><td>${d(x.date)}</td><td><b>${esc(x.member)}</b></td>
      <td class="r num">${peso(x.amount)}</td><td><button class="lnk" data-act="findRow" data-q="R${x.row}">Trans row ${x.row}</button></td><td>${bankPill(x.bank)}</td><td></td></tr>`).join("");
  return `<div class="tiles">
      <div class="card tile"><div class="k">Loans on the Loans sheet</div><div class="v num">${t.loans}</div>
        <div class="d">${peso(t.principal)} released. ${t.found} found in Trans, ${t.found_in_bank} of them in the bank.</div></div>
      <div class="card tile"><div class="k">Loans not found in Trans</div><div class="v num">${t.not_logged}</div>
        <div class="d">${peso(t.not_logged_amount)}. Many have a likely explanation in the notes below (different name or amount).</div></div>
      <div class="card tile"><div class="k">Trans releases with no loan</div><div class="v num">${lo.releases_not_on_loans_sheet.length}</div>
        <div class="d">${peso(t.unlinked_amount)} paid out in Trans with no matching loan on the Loans sheet.</div></div>
    </div>
    <div class="card"><div class="lhd"><div class="lt"><h2>${S.loansAll ? "All loans" : "Loans that need a look"}</h2>
      <span class="lcount">${plural(S2.length, "loan")}</span></div>
      <label class="toggle" style="margin:0"><input type="checkbox" data-act="loansAll" ${S.loansAll ? "checked" : ""}>Show all loans</label></div>
      <div class="bd" style="padding-top:8px"><table class="t"><thead><tr><th>Released</th><th>Borrower</th><th class="r">Principal</th><th>In Trans</th><th>Bank</th><th>Note</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6" class="muted">Every loan lines up.</td></tr>'}</tbody></table></div></div>
    <div class="card"><div class="lhd"><div class="lt"><h2>Releases in Trans with no loan on the Loans sheet</h2></div></div>
      <div class="bd" style="padding-top:8px"><table class="t"><thead><tr><th>Date</th><th>Member</th><th class="r">Amount</th><th>Trans</th><th>Bank</th><th></th></tr></thead>
      <tbody>${unl || '<tr><td colspan="6" class="muted">None.</td></tr>'}</tbody></table></div></div>`;
}

function paymentsHtml(lo) {
  if (!lo) return `<div class="card"><div class="empty">The workbook has no Loans sheet.</div></div>`;
  const t = lo.totals;
  const rows = lo.payments.map(x => `<tr>
      <td><b>${esc(x.borrower)}</b><div class="small muted">${plural(x.loans, "loan")} · ${peso(x.released)} released · balance ${peso(x.balance)}</div></td>
      <td class="r num">${peso(x.paid_per_loans)}</td><td class="r num">${money0(x.logged)}</td><td class="r num">${diffCell(x.diff)}</td>
      <td class="r num">${money0(x.in_bank)}</td><td class="r num">${money0(x.not_in_bank)}</td><td class="r num">${money0(x.no_statement)}</td>
      <td class="r">${x.trans_names.length ? `<button class="btn sm" data-act="goMember" data-member="${esc(x.trans_names[0])}">Entries</button>` : ""}</td></tr>`).join("");
  const extra = lo.payments_not_on_loans_sheet.map(x => `<tr><td><b>${esc(x.member)}</b><div class="small muted">no clear borrower on the Loans sheet</div></td>
      <td class="r muted">–</td><td class="r num">${peso(x.logged)}</td><td></td><td class="r num">${money0(x.in_bank)}</td>
      <td class="r num">${money0(x.not_in_bank)}</td><td class="r num">${money0(x.no_statement)}</td>
      <td class="r"><button class="btn sm" data-act="goMember" data-member="${esc(x.member)}">Entries</button></td></tr>`).join("");
  return `<div class="tiles">
      <div class="card tile"><div class="k">Paid back, per the Loans sheet</div><div class="v num">${peso(t.paid_per_loans)}</div>
        <div class="d">Logged as Loan Payments in Trans: ${peso(t.payments_logged)}, of which ${peso(t.payments_in_bank)} is found in the bank.</div></div>
      <div class="card tile"><div class="k">Still owed, per the Loans sheet</div><div class="v num">${peso(t.balance)}</div>
        <div class="d">The total of the Balance column.</div></div>
    </div>
    <div class="card"><div class="bd" style="padding-top:8px"><table class="t"><thead><tr><th>Borrower (Loans sheet)</th><th class="r">Paid (Loans)</th>
      <th class="r">Logged (Trans)</th><th class="r">Loans − Trans</th><th class="r">In bank</th><th class="r">Not in bank</th><th class="r">No statement</th><th></th></tr></thead>
      <tbody>${rows}${extra}</tbody></table>
      <p class="small muted" style="margin:10px 0 0">Names are matched between the sheets as they're written. "Liza friend" is not "Liza", but
        "Ate Nena" is "Nena". When a Trans name could be more than one borrower, it's listed at the bottom instead of being guessed.
        A large <b>Loans − Trans</b> often just means the payments were logged under a different spelling.</p></div></div>`;
}

// ------------------------------------------------------------------ bank names
PAGES.names = async function () {
  const res = await call("names");
  if (res.notReady) return notReady();
  setTitle("Bank names", "Who is behind each name on a bank transfer");
  const opts = res.members.map(m => `<option value="${esc(m)}">`).join("");
  const rows = res.names.map((n, i) => `<tr>
      <td><b>${esc(n.name)}</b><div class="small muted">${n.in ? plural(n.in, "transfer") + " in" : ""}${n.in && n.out ? " · " : ""}${n.out ? plural(n.out, "transfer") + " out" : ""} · last ${d(n.last)}</div></td>
      <td class="r num">${peso(n.total)}</td>
      <td style="width:300px"><input class="f" list="member-list" id="alias-${i}" data-name="${esc(n.name)}" value="${esc(n.member)}" placeholder="Which member is this?"></td>
      <td>${n.source === "you" ? '<span class="pill good">set by you</span>' : n.source === "learned" ? '<span class="pill info">guessed by the app</span>' : ""}</td>
      <td class="r"><button class="btn sm" data-act="saveAlias" data-i="${i}">Save</button></td>
      <td><label class="toggle" style="margin:0"><input type="checkbox" data-act="holderToggle" data-name="${esc(n.name)}" ${n.holder ? "checked" : ""}>Account holder</label></td></tr>`).join("");
  content().innerHTML = `<div class="page">
    <p class="explain">BPI shows the sender's or receiver's name on some transfers, for example <i>FROM: JUAN D DELA CRUZ</i>.
      Telling the app which member each name belongs to helps it match more payments on its own.
      Names marked <span class="pill info">guessed by the app</span> were learned from earlier matches. You can correct them.</p>
    <p class="explain">Tick <b>Account holder</b> for the names that are the account holder themself (their own other accounts).
      Transfers under those names that don't match a sheet entry count as the holder's own money, not paluwagan money.
      Transfers that do match a sheet entry stay matched, because the holder may also be depositing members' cash.</p>
    <datalist id="member-list">${opts}</datalist>
    <div class="card"><table class="t"><thead><tr><th>Name on the bank transfer</th><th class="r">Total</th><th>Member</th><th></th><th></th><th></th></tr></thead>
      <tbody>${rows || `<tr><td colspan="6" class="muted">No names found on the statements.</td></tr>`}</tbody></table></div></div>`;
};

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
  const back = S.beforeSearch || { page: "summary" };
  go(back.page, { reviewTab: back.reviewTab || S.reviewTab, doneTab: back.doneTab || S.doneTab });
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
    <p>The admins log every paluwagan payment in the <b>Trans</b> sheet. BPI's statements show what really went through the account.
      The app lines the two up and shows you whatever doesn't match.</p>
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
    <p>The app works on copies kept in its workspace folder and never changes your workbook or PDFs. Your matches, notes and settings are saved in
      <code>recon_state.json</code> in the same folder.</p>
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
          : `<b>${esc(y.name || "(no member)")}</b> · ${esc(y.what)}<div class="small muted">sheet row ${y.row}${y.admin ? " · " + esc(y.admin) : ""}</div>`}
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
function modal({ title, body, ok = "Save", onOk }) {
  closeModal();
  document.body.insertAdjacentHTML("beforeend", `<div id="mshade"></div><div id="modal">
    <div class="mh"><h3>${title}</h3></div><div class="mb">${body}</div>
    <div class="mf"><button class="btn" id="m-cancel">Cancel</button><button class="btn primary" id="m-ok">${ok}</button></div></div>`);
  $("#mshade").addEventListener("click", closeModal);
  $("#m-cancel").addEventListener("click", closeModal);
  $("#m-ok").addEventListener("click", async () => { try { if (await onOk() !== false) closeModal(); } catch (e) { /* shown */ } });
  const first = $("#modal input, #modal textarea");
  if (first) first.focus();
  $("#modal").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.tagName === "INPUT") $("#m-ok").click(); if (e.key === "Escape") closeModal(); });
}
function closeModal() { $("#modal")?.remove(); $("#mshade")?.remove(); }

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
  toSummary: () => go("summary"),
  toReview: () => go("review"),
  goFiles: () => go("files"),
  openList: el => {
    const t = el.dataset.target;
    if (!t) return;
    if (t === "files") return go("files");
    if (["suggestions", "check", "bank", "sheet", "passthrough"].includes(t)) return go("review", { reviewTab: t });
    return go("done", { doneTab: t });
  },
  tab: el => go(el.dataset.key === "reviewTab" ? "review" : "done", { [el.dataset.key]: el.dataset.tab }),
  match: el => openMatch(el.dataset.id),
  setAside: el => setAside(el.dataset.id),
  personal: el => markPersonal(el.dataset.id),
  goNames: () => go("names"),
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
  checksTab: el => go("checks", { checksTab: el.dataset.tab }),
  loansAll: el => { S.loansAll = el.checked; go("checks"); },
  goMember: el => go("members", { member: el.dataset.member }),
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
};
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

function showMsgs(r) { (r?.messages || []).forEach(m => toast(m.text, m.ok ? "good" : "bad")); }
async function afterChange() {
  const y = content().scrollTop;
  await refreshBadges();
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
  go(S.files && S.files.ready && !S.files.periods.some(p => p.status === "missing") ? "summary" : "files");
}
if (window.pywebview && window.pywebview.api) start();
else window.addEventListener("pywebviewready", start);
