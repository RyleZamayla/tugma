# Tugma – the Paluwagan reconciler

*Tugma* is Filipino for “matches” or “fits together”: it matches the Paluwagan sheet to the bank.

A desktop app (Mac and Windows) that checks the **Trans** sheet of the Paluwagan workbook against **BPI statement PDFs**. It matches every bank transaction to the sheet entry or entries it belongs to. Then it shows, in plain words, what's left over on each side and explains the difference in totals down to the centavo.

## Setup (once)

1. Unzip the folder anywhere, for example `~/Documents/paluwagan-reconciler`.
2. Double-click **`Tugma.command`** the first time. It installs what the app needs, which takes about a minute and needs internet, then opens the app window.
   - If macOS says the file "can't be opened", right-click it → **Open** → **Open**.
   - If it says Python 3.10 or newer is needed, run `brew install python@3.12` in Terminal (or install Python from python.org), then try again.
3. After that, double-click **`Tugma.app`** to open the window directly, with no Terminal. You can drag it to the Dock. Leave it inside this folder.

## Portable app (Mac and Windows, e.g. on a USB stick)

One folder can hold the Mac app, the Windows app and **one shared `workspace`** with your data. Work on a Mac, plug the stick into a Windows PC, and carry on. Nothing needs installing on either computer.

```
Tugma/
  Tugma.app               Mac (Apple Silicon)
  Tugma (Intel Mac).app   older Intel Macs (optional)
  Tugma.exe + _internal   Windows 10/11
  workspace/                             your data, shared by all of them
  READ ME FIRST.txt
```

**Building it.** Each app has to be built on its own system:
- **Mac:** double-click **`build_mac.command`** (add `intel` in Terminal to also build the Intel version). Output: `dist/Tugma/`.
- **Windows:** double-click **`build_windows.bat`**. It outputs into a folder with the same name.
- Then copy the contents of one into the other, and copy that folder to an exFAT-formatted USB stick.

Both build scripts get their own private Python 3.12 if needed (`.python-mac` / `.python`). It's checksum-checked, needs no installer or admin rights, and doesn't change the computer. On the Mac this matters: an app built with Homebrew's Python only opens on that macOS version or newer.

**No Windows PC, or no Mac?** `.github/workflows/build-portable.yml` builds all three on GitHub's machines and combines them into one *Tugma (USB)* zip. It needs a **private** GitHub repository (Actions tab → *Build portable app* → *Run workflow*). `workspace/` is git-ignored, so no data goes up.

The data in `workspace` travels with the stick: a lost stick exposes members' financial data. `READ ME FIRST.txt` covers this, exFAT, and the first-run warnings on each system (macOS Gatekeeper, Windows SmartScreen).

**From source** (no build): `Tugma.command` on a Mac, **`Tugma.bat`** on Windows. Both download Python first if it's missing.

## Using it

The window has a sidebar with these pages:

| Page | What it's for |
|---|---|
| **Files** | Add **every** BPI statement PDF and the workbook with the **Trans** sheet. Use the buttons, or drag the files from Finder onto the window. Each file is checked as it's added. A timeline shows which dates have a statement, which are **missing**, and which **BPI can't provide**. |
| **Summary** | Do the sheet and the bank agree? If not, by how much, and *why*, line by line. How many sheet entries were found in the bank, how many are left to review, and a month-by-month comparison. |
| **To review** | The work list: *Possible matches* to confirm, *Bank money not in the sheet*, *Sheet entries not in the bank*, and *In and straight out*. Each item has **Find match**, **Set aside** (with a reason) and **Note**. |
| **Matched & set aside** | Everything already matched, everything you set aside (with **Undo**), and bank charges such as fees, interest, tax and shop payments. |
| **Members** | Each member's sheet entries and whether the bank shows them. |
| **Bank names** | The names BPI shows on transfers (e.g. *FROM: JUAN D DELA CRUZ*). Tell the app which member each one is, so it matches more on its own. |
| **How it works** | A plain-language explanation of the matching. |

The search box at the top searches both the bank and the sheet. **Search & filter** in the sidebar adds filters: money in/out, bank or sheet, dates (any statement, any month, or your own range), amount range, member, status, sheet type (Savings, Loans…), bank type (transfer from another bank, BPI transfer, fees…) and sort order. The same filter bar appears on *To review* and *Matched & set aside*, where it also filters by match strength. Each tab then shows how many items match (e.g. *10 of 160*). Filters and typed search work together, and the filters stay set as you move between pages. Click a chip to remove one filter, or *Clear all*. On Search & filter, **Export … to Excel** saves every result of the current search and filters (not just the 500 shown) as a workbook built for admins: *Summary* (totals by bank/sheet, status, month, type and member, plus an admin-check tally), *Results* (one row per line with statement file/page or sheet row, a filterable table whose totals band counts only the visible rows, Money in/out, signed amount and running total columns, and yellow *Admin check* / *Admin comment* columns) and *How to use*. All totals are formulas, so they update when admins filter, edit or add rows. **CSV** gives the same rows without formulas. Files are saved where you choose (Downloads by default) and contain member names and amounts, so treat them as private. **Export to Excel** saves a full report in the workspace folder.

When a new statement arrives, or the workbook has been updated, go to **Files** and add the new PDF or choose the newer workbook. Everything re-matches straight away.

### Statements BPI can't provide

If BPI can't generate a statement (for example January 2026), go to **Files**. The missing dates are shown in red with a **BPI can't provide it** button. Confirm the dates and a reason, and it's saved. Those sheet entries then show as *No statement from BPI* and are no longer counted as problems. The list of these periods is on the Files page, and you can remove one at any time. It's stored in `workspace/recon_state.json` under `"unavailable"`.

### Starting over

At the bottom of the **Files** page:
- **Clear my decisions…** keeps the statements and workbook. It clears your matches, set-asides, notes, bank names and BPI-unavailable dates.
- **Start over completely…** also removes the statements and workbook from the app, so you can add them again from the beginning.

Either way, what was there is first saved under `workspace/backups/<date time>/`, and it's listed under **Backups** with a **Restore** button. Restoring saves the current state as a backup too, so you can repeat this as often as you like without losing anything.

### Your files and decisions

The app keeps its own copies in `workspace/` (statements in `workspace/statements/`) and never changes your originals. Anything you remove or replace is moved to `workspace/old/`, never deleted. Your matches, set-asides, notes, bank names and BPI-unavailable dates are saved in `workspace/recon_state.json`. Keep this file if you move the folder.

### Terminal (optional)
```bash
cd ~/Documents/paluwagan-reconciler
.venv/bin/paluwagan workspace                # the window
.venv/bin/paluwagan check workspace          # print the summary only
.venv/bin/paluwagan export workspace -o report.xlsx
.venv/bin/paluwagan tui workspace            # the older terminal version
```

### Search tips
- `juan` matches names, types, notes and IDs. Several words must all match.
- `5000` matches an exact amount · `4000..6000` a range · `>20000` / `<1000` above or below
- `2026-03` a month · `2026-03-02` a day
- `in` / `out` · `bank` / `sheet`
- `unmatched`, `matched`, `suggested`, `linked`, `dismissed`, `pass-through`, `charge`

Example: `maria out 2026-09` shows every outgoing peso involving Maria in September, on both sides. The total is in the last row.

## How matching works

1. **Your links** always come first.
2. **One-to-one.** Same direction and same amount, with the bank date between 5 days before and 10 days after the sheet date. An outgoing transfer also matches when the bank amount is ₱10 less than the sheet amount (the InstaPay fee taken out of the transfer). A name on the bank line, like *FROM: JUAN D DELA CRUZ*, makes the match stronger.
3. **Several sheet rows → one bank line.** For example, Savings and a Loan Payment sent in one transfer, or two members' 20,000 each arriving as one 40,000 from a relative who pays for both (e.g. *ANA M REYES SANTOS*). The app matches these on its own only when the rows are for the same member, or were logged on the same day and either no other combination adds up to that amount or the sender is linked to every member. A sender is linked by name, or by having paid for that member at least twice before. Weaker combinations go to **Possible matches**. If more than 3 combinations add up to the same amount, it's a coincidence and isn't suggested at all.
4. **One sheet row → several bank lines.** For example, a 100,000 loan released as 2 × 50,000 on the same day.
5. **Pass-through.** Money that came in and went straight back out (same amount, or ₱10 less, within 2 days) and isn't in the sheet. It nets to about zero, so it's kept separate from the real gaps.
6. **Bank charges & other** never belong in the sheet's member rows: InstaPay fees, interest, tax, *Payment to Merchant* and phone reloads.

Names are learned as the app runs. When a bank name matches the same member twice, it's remembered as *learned* on the Bank names page, and you can set or correct any name there.

**Every match shows its evidence** as a checklist: ✓ what lines up, ! what's worth checking, ✕ what doesn't. Each match gets an overall *Strong / Likely / Weak* rating. Automatic matches that come out weak, usually because a different name is on the transfer, are listed under **To review → Matches to check**. Each bank transaction shows its statement file, page and balance after (click it to open the PDF). Each sheet entry shows its row on the Trans sheet (click it to open the workbook). **Copy references** puts all of it on the clipboard for a message to the admins. For anything unmatched, **Why no match?** lists the near misses and what stopped each one. **No, not these** / **Not a match** tells the app a pairing is wrong. It never suggests that pairing again and looks for a better one. You can undo this under *Matched & set aside → Not a match (by you)*.

Every statement is checked on load. The lines must add up to BPI's printed TOTAL CREDIT and TOTAL DEBIT, and each statement's opening balance must equal the previous one's closing balance. If a PDF is misread, the dashboard shows it.

## Limits to know
- Only sheet entries **on dates a statement covers** are checked. The rest are listed as *Not checked* on the Summary page, with the reason: a statement is missing, BPI can't provide it, or it comes after your latest statement.
- Most incoming transfers are *ELINK PAYMENT – INTER-BANK FUND TRANSFER* with **no sender name**. These are matched on amount and date only. When many members pay the same round amount (2,000, 5,000) in the same week, which pairs get matched can be arbitrary, but the totals are still right.
- Cash given directly to an admin never shows in the bank. Use **Set aside** with a reason like "paid cash to Maria" so the entry stops showing as missing.
- The app only **reads** the workbook and PDFs. It never changes them.
