# Tugma – coop records, checked against the bank

*Tugma* is Filipino for “matches” or “fits together”: it matches the Paluwagan sheet to the bank.

A desktop app (Mac and Windows) for the coop: members, shares, savings, loans and profit share, checked against **BPI statement PDFs**. It started as a reconciler for the Paluwagan workbook and is replacing it: the workbook is imported once, and the app keeps the records from then on. Every entry is matched to the bank transaction it belongs to, and whatever doesn't match is explained in plain words, down to the centavo.

### Moving off the spreadsheet

On the **Files** page, **Import the workbook** copies the **Trans**, **Savings** and **Loans** sheets (and the shares and officers on **Summary**) into `workspace/tugma.db`. Before anything is saved, a report shows whether the coop savings, loan profit and unpaid loans agree with the Summary sheet, and lists anything odd (loans that don't follow principal × 5% × term, names that aren't clearly one member, and so on). The **Bank Accounts** and **Final** sheets hold account and phone numbers and are never read. Importing again replaces the records, and the previous ones are kept as a backup.

Share per head is worked out from the members' shares and the members marked as officers, not from typed-in numbers, so it can differ from the sheet's. The import report says by how much. After the import, record everything in the app. Once anything has been changed in the app, importing again is locked, so the workbook can't overwrite it.

### Releasing money: queue and holds

The **Release** page decides who is paid next. Someone is **held back** automatically while they have an overdue loan, a month of missing savings this year, or a recent payment that isn't on the BPI statements (each of these can be turned off), or when an officer puts them on hold with a reason. People on hold keep their place but are skipped. An officer can still release someone on hold, but must say why, and that goes in the audit log. Every change of order, hold and rule is logged too.

### Recording, correcting and the audit log

- When the app opens, **choose who you are** (a 4-digit PIN is optional). Every change is saved with your name.
- **System Administrator:** one person (or more) signs in with a password and has full access. Only they can add people,
  change roles and reset PINs, export or import a shared backup, import the workbook again, start over or restore a backup,
  change the release order, rotation and hold rules, void entries and loans, and release someone who is on hold.
  Until someone is made System Administrator, everyone can do everything. Set one up, or reset a forgotten password, with
  `paluwagan admin <workspace folder>` (it asks for the name and password; only a salted hash is stored, in the records).
- **+ New** (top right) records a savings deposit, a loan payment, a new loan, other money in or out, or a new member. Linked records move together: a savings deposit also credits the member's month, a payment goes on its loan, and a new loan also records the money going out.
- Open any entry, loan or member to **Edit** it (you must say why) or **Void** it. Nothing is deleted: a voided record stops counting but stays visible with the reason.
- **+ New → Loan request** puts someone in the loan queue on the **Release** page; the money only goes out when an officer releases it.
- The **Audit log** lists every change: who, when, what (old → new) and why. Each change is chained to the one before it, so editing `tugma.db` outside the app is flagged on the Audit log and the Coop summary. Note the log's **fingerprint** now and then (or share it in the group chat): even a log rebuilt from scratch wouldn't match it.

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
| **Coop summary** | Coop savings, loan profit, the officer incentive, share per head, expected vs logged cash on hand, loans that are overdue, a bank check, and each member's payout if the coop year closed today. |
| **Loans** | Every loan: principal, 5% a month interest, term (months, paid monthly), total, paid, balance and status (*paid*, *active* or *overdue* with how many months behind). Open a loan for its schedule, payments and whether the bank shows the release and each payment. Also lists money released with no loan. |
| **Release** | Who gets money first, and who is held back. *Loan requests*: the queue of people waiting for a loan, released one by one. *Year-end payout*: each member's final amount, paid out in order. *On hold*: everyone held back, and why. *Order & rules*: choose first come first served, officers set the order, or a fixed rotation (separately for loans and the payout), and which automatic holds apply. |
| **Entries** | Every peso in and out, imported or entered in the app. Filter, open, edit or void, with each entry's history. |
| **Audit log** | Every change to the records, with who made it, when and why, and whether the log is intact. |
| **Members** | Each member's shares, savings by month (credited vs logged), loans, profit share and final, with their entries. Non-member borrowers are listed too. The **Bank names** tab says which member is behind each name BPI shows on transfers (e.g. *FROM: JUAN D DELA CRUZ*), so more payments match on their own. |
| **Bank matching** | *Overview*: do the records and the bank agree, and if not, why, line by line. *To review*: possible matches, matches to check, bank money not in the records, entries not in the bank, money in and straight out. *Matched & set aside*: everything already matched or set aside (with **Undo**), the account holder's own money and bank charges. |
| **Search & filter** | Search the bank and the records together, filter, and export what you find. |
| **Files** | The BPI statement PDFs, the Paluwagan workbook, and **importing the workbook into the coop records**. A timeline shows which dates have a statement, which are **missing**, and which **BPI can't provide**. |
| **How it works** | A plain-language explanation of the matching. |

The search box at the top searches both the bank and the sheet. **Search & filter** in the sidebar adds filters: money in/out, bank or sheet, dates (any statement, any month, or your own range), amount range, member, status, sheet type (Savings, Loans…), bank type (transfer from another bank, BPI transfer, fees…) and sort order. The same filter bar appears on *To review* and *Matched & set aside*, where it also filters by match strength. Each tab then shows how many items match (e.g. *10 of 160*). Filters and typed search work together, and the filters stay set as you move between pages. Click a chip to remove one filter, or *Clear all*. On Search & filter, **Export … to Excel** saves every result of the current search and filters (not just the 500 shown) as a workbook built for admins: *Summary* (totals by bank/sheet, status, month, type and member, plus an admin-check tally), *Results* (one row per line with statement file/page or sheet row, a filterable table whose totals band counts only the visible rows, Money in/out, signed amount and running total columns, and yellow *Admin check* / *Admin comment* columns) and *How to use*. All totals are formulas, so they update when admins filter, edit or add rows. **CSV** gives the same rows without formulas. Files are saved where you choose (Downloads by default) and contain member names and amounts, so treat them as private. **Export to Excel** saves a full report in the workspace folder.

When a new statement arrives, or the workbook has been updated, go to **Files** and add the new PDF or choose the newer workbook. Everything re-matches straight away.

### Statements BPI can't provide

If BPI can't generate a statement (for example January 2026), go to **Files**. The missing dates are shown in red with a **BPI can't provide it** button. Confirm the dates and a reason, and it's saved. Those sheet entries then show as *No statement from BPI* and are no longer counted as problems. The list of these periods is on the Files page, and you can remove one at any time. It's stored in `workspace/recon_state.json` under `"unavailable"`.

### Sharing with other officers (no USB needed)

On the **Files** page, **Export a backup…** saves one file (`Tugma backup <date>.tugma`) with everything: the coop records, the matching decisions, the statements and the workbook. It's encrypted with a password you choose (AES-256), so it can be sent by chat or email or kept in the cloud. Send the password separately. If it's lost, the file can't be opened by anyone.

The other officer uses **Import a backup…**. On a computer with no records yet, Tugma sets itself up from the file. Otherwise it **merges**:
- Each of you can keep working on your own copy. Records made on different computers never clash, because each copy gets its own short code (entries made in the app look like `T5-K7Q`).
- For every record, Tugma uses the audit log to see which side changed it. If only one did, that change is kept. If **both** changed the same record, you see both versions, with who changed each and why, and you choose.
- The other copy's audit log entries are added (who, when, why), plus an entry for each choice. The log stays intact.
- Matching decisions are combined (yours win where both differ), and statements you don't have are added.
- Your data is backed up first (Files → Backups), so an import can be undone.

Two limits: a person added as a new member on both computers shows up twice (edit or void one), and undoing a matching decision on one computer doesn't undo it on the other.

### Starting over

At the bottom of the **Files** page:
- **Clear my decisions…** keeps the statements, the workbook and the coop records. It clears your matches, set-asides, notes, bank names and BPI-unavailable dates.
- **Start over completely…** also removes the statements, the workbook and the coop records from the app, so you can add them again from the beginning.

Either way, what was there is first saved under `workspace/backups/<date time>/`, and it's listed under **Backups** with a **Restore** button. Restoring saves the current state as a backup too, so you can repeat this as often as you like without losing anything.

### Your files and decisions

The app keeps its own copies in `workspace/` (statements in `workspace/statements/`) and never changes your originals. Anything you remove or replace is moved to `workspace/old/`, never deleted. The coop records are in `workspace/tugma.db`, and your matches, set-asides, notes, bank names and BPI-unavailable dates in `workspace/recon_state.json`. Keep both if you move the folder.

### Terminal (optional)
```bash
cd ~/Documents/paluwagan-reconciler
.venv/bin/paluwagan workspace                # the window
.venv/bin/paluwagan check workspace          # print the bank matching summary
.venv/bin/paluwagan coop workspace           # print the Coop Summary and overdue loans
.venv/bin/paluwagan import workspace         # import the workbook into the coop records
.venv/bin/paluwagan audit workspace          # check the audit log is intact
.venv/bin/paluwagan admin workspace          # set up the System Administrator / reset their password
.venv/bin/paluwagan export workspace -o report.xlsx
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
- Only sheet entries **on dates a statement covers** are checked. The rest are listed as *Not checked* on the Bank matching overview, with the reason: a statement is missing, BPI can't provide it, or it comes after your latest statement.
- Most incoming transfers are *ELINK PAYMENT – INTER-BANK FUND TRANSFER* with **no sender name**. These are matched on amount and date only. When many members pay the same round amount (2,000, 5,000) in the same week, which pairs get matched can be arbitrary, but the totals are still right.
- Cash given directly to an admin never shows in the bank. Use **Set aside** with a reason like "paid cash to Maria" so the entry stops showing as missing.
- The app only **reads** the workbook and PDFs. It never changes them.
