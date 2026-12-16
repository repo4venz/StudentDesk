# Student Desk 37.1: student evaluation portal

**Installing or upgrading?** See **INSTALL_GUIDE.md**: every installation and configuration script runs as administrator (PowerShell or CMD). **First sign-in:** see FIRST_SIGN_IN.md. **Who can do what:** see **ACCESS_GUIDE.md**.

## What's new in version 37.1

A bug-fix release: the fixes for everything found while testing 37.0 (SD-001 to SD-024, with SD-021a and SD-021b). Nothing new to learn, no database change.

* **Upgrades and stopping the portal:**
  * `upgrade_portal` and `rollback_portal` now stop the portal however it was started (the background task or `start_portal.bat`). They change nothing if it is still running. Before, a portal left running kept the old program in memory, and some pages failed until it was restarted by hand (SD-001).
  * `start_portal` and `server-status` warn when an older program is still running.
  * `stop_portal.bat` says so when Windows refuses to stop the portal (run it as administrator) instead of losing track of it (SD-002).
* **Security:**
  * Choosing "this laptop only" keeps the portal on this laptop (SD-003).
  * A parent can no longer delete a test, question or subject that another family's child has work in (SD-007).
  * Another family's child's name and schedule are no longer shown to a parent who isn't linked to them (SD-008).
* **Fewer error pages:**
  * Setting work no longer fails with "database is locked" when someone else saves at the same moment (SD-009).
  * Typed numbers are checked strictly everywhere (SD-004).
  * Make a test without a subject says "Choose a subject." (SD-005).
* **Pages only offer what each person can do:**
  * A view-only relative sees a child's details as text, with no set, upload or download-for-Claude tools, and can save their own display and calendar settings (SD-006, SD-012).
  * The auditor sees Security as read-only values (SD-013).
  * Fix it shows what happened to a correction instead of the form again (SD-010).
* **Adding an account** keeps what was typed when something is refused, and the account type list follows the role (SD-011).
* **Easier to read and use, on a phone too:**
  * UK dates on every page (SD-015).
  * Links in sentences are underlined (SD-016).
  * Every control is at least 44 px on a phone (SD-017).
  * Section tabs no longer overlap on a phone (SD-018).
  * The account type in the header is readable (SD-014), and so is the "not set" badge (SD-022).
  * Screen readers and voice control get the words shown on buttons, chart links and the Time spent rows (SD-019, SD-021).
  * Wide tables can be scrolled with the keyboard (SD-020).
  * Text stays readable in the dark colour schemes (SD-023).
  * Bar charts show long subject names whole, and a 100% value is no longer cut off (SD-021a, SD-024).
  * A pie slice no longer shows a square box around the chart when it is focused (SD-021b).

**Known issues in 37.1, fixed in 38.0** (found by the 38.0 review; 37.x won't get further fixes):

* **Don't put 37.x on the internet through Cloudflare Tunnel, or turn on "trust proxy".** With either on, the portal believes the address a request claims to come from. A device on the home network could then pose as this laptop, and with port forwarding so could one on the internet. Keep the portal on the home network.
* Sign-in codes sent by message are kept in the browser's session cookie as an unsalted hash, and 2-step sign-in lets someone in if a message code can't be sent.
* The suggested ntfy topic name can be guessed. Choose your own.
* The restore-on-first-run page (`/setup/restore`) doesn't check that it's opened from the home network.
* "Evaluation uploaded" notices and security alerts reach every family's parents.
* In the marks Excel file, the Summary sheet's "Marks Obtained" formula is saved as text.
* The marks importer's refusal shows that another family's attempt ID exists.
* SFTP off-site backups accept any NAS host key.
* The email subject prefix setting is saved under one name and read under another.
* Backups kept on this laptop aren't encrypted: each holds the database and its keys. Admin > Off-site backups says the laptop's data folder protects them, which is only true for the default backup folder. If you change "Folder for backups on this laptop", choose a folder only you can open, not a USB stick or a shared or synced folder.

## What's new in version 37.0

* **Setting someone's password: a password you type, or a random one nobody sees.** On Admin > Users (admins, for parents and students; the super admin for admins too) and My children (parents, for their own linked children):
  * **Set this password** sets the one you type. Tell the person it in a safe way.
  * **Set a random password** sets a strong one made by the computer. It is never shown, emailed, logged or stored except as a one-way hash, so nobody can see or recover it, including you and god mode. It needs the person's email address and the portal's email, and nothing changes without them.
  * Either way, if the person has an email address, they get an email with a **link and a one-time code**, never a password. With them they choose their own password without knowing the current one. The link and code work once, for 24 hours, stop after 5 wrong codes, and stop working as soon as a new password is saved or someone sets another one. Only their hashes are stored.
  * Without an email address (or the portal's email), a typed password still works and the page says to share it another secure way.
  * **Ask them to choose their own at the next sign-in:** when ticked, signing in with the given password goes straight to choosing a new one, without typing the given one again. The flag is cleared once they do. When not ticked, they can keep using it. On Add an account, the box is now respected when there's no activation email (before, it was always forced).
  * The old "temporary password shown once" is gone: no password is ever shown on a page.
  * Changing your own password at any other time still needs the current one.
* **Tidier pages:**
  * Student desk: "Other work set by your parent" is a full-width list whose titles, due dates, "to do" / "done" badges and Start buttons line up, and long titles wrap. "Review today" and "Revision for exams" have compact empty states. The "Flashcards from my mistakes" link is never cut off at the bottom of the screen.
  * Admin, Parent and Student overviews have tighter spacing.
  * Admin > Users no longer scrolls sideways; on a phone each person is a card. Account types are in plain words ("Parent or guardian", "Auditor (read only)", "Relative (view only)"), and statuses are in sentence case. The header shows a short account type, and god mode no longer shows "God mode" twice.
  * Parent overview, "Waiting for evaluation": the title, the child and attempt, the time, the status and Download Excel no longer run into each other.
  * Question bank: Open · Excel · Hide · Delete sit on one line, and the Claude prompt box is easier to read.
  * Resizable tables no longer scroll sideways by a few pixels.
* **UK dates on pages,** for example "17 Dec 2026" or "17 Dec 2026, 16:00". Exports, file names and stored data keep their existing formats.
* **Security:** single-use links (activation, password reset, set your password) are now removed from every log entry, including the address of pages refused or not found.

## What's new in version 36.0

* **One mailbox sends every automatic email.** Activation, sign-in codes, password resets, children's email-change alerts, notices, results and security alerts all come from the portal's own mailbox (Admin > Shared email and Claude), never from anyone's personal mailbox.
  * Any admin can set it up, test it and replace its app password; the app password is write-only, and each change is in the audit log with the field names only.
  * It counts as set up only with a mail server, port, SSL/TLS or STARTTLS, a sender address and the app password. There's a new sender name too.
  * Until then, asking for a sign-in code, a password reset or a new activation email shows: "Please contact the administrator." Nothing is sent through anyone else's mailbox.
* **Who can change whose email settings, enforced on the server** (refusals answer 403 and are audited):
  * everyone: their own settings and app password;
  * parents: also their linked children's;
  * admins: parents' and students' address, server, port, security and sender name, never their app password (saving keeps it);
  * each admin's own settings are private to that admin, and other admins aren't listed.
  * When a child changes their own email settings, their parents get an email naming what changed, never the values.
* **New accounts are activated by email.** When the portal's email works, an account made on Admin > Users waits for activation:
  * the person opens the emailed link, types the one-time code and chooses their own password, without the password the admin typed;
  * links and codes are stored only as peppered hashes, work once, expire, stop after 5 wrong codes, and a new email cancels the old one;
  * admins see "waiting for activation" and can send a new email.

  Without the portal's email, the account must change its password at the first sign-in, typing the given one first.
* **Forgotten passwords: reset by email.** A link and a 6-digit code let anyone choose a new password without the old one.
  * The page answers the same way whether or not the account exists, and requests are rate-limited.
  * Every other session is signed out.
* **Changing a password while signed in always needs the current one.** Before, signing in with an email code skipped it. The single exception is the one-time password step straight after activation.
* **2-step sign-in at home.** Away from home the code is always needed (as before). At home it's now skipped by default.
  * Admins choose per person (portal default, don't ask, ask at home too) or for everyone, on Admin > Users.
  * A request reaching the laptop through a proxy the portal wasn't told to trust counts as the internet.
* **Off-site backups:**
  * **One answer to "can this destination be used?"**: switched on and fully set up. Badges, Copies off-site, tests and deletions all use it. A destination that isn't ready is refused with a clear message, even when a form is sent directly.
  * **Unticking a destination, or the new Remove button, deletes everything it stored**: IDs, encrypted secrets, sign-ins and tokens, folder, passphrase and messages. Its status becomes Not set up at once.
  * **OneDrive and Google Drive sign-in problems stay in their own section** in a red box until a sign-in or test works, or an admin dismisses it. The reason and the provider's error code (such as AADSTS700016) are kept; secrets, tokens and Authorization headers are removed.
* **Error log review:**
  * Mark resolved on each entry: the review queue (serious problems this week) drops by one.
  * Resolve all for every open entry matching the filters, or the queue: you see the exact number first, and one summary line goes to the audit log.
  * Each entry records who resolved it and when. The Dashboard, Health and to-do list use the same count; before, two different counts were shown.
* **Searching the audit and error logs.**
  * The search uses escaped, parameterised SQL, so %, _, quotes and backslashes match literally and can't widen the search.
  * It works with dates, account, type and review status, has a Clear filters link, and pages and downloads keep your filters.
  * Before, searching for a word such as "user" matched every entry.
* **Question bank:** Search question bank is now a tab of Question bank (the separate button has gone), with a breadcrumb: Parent portal > Question bank > Search question bank.
* **Passwords can't be retrieved by anyone, god mode included:**
  * no page, export or log shows a password or its hash;
  * values typed into password fields are removed from the audit log, the error log and the server log;
  * temporary passwords are shown once on the page and no longer kept in the browser's session cookie;
  * downloading a backup always encrypts it with a passphrase you choose (.sdbk), because a backup holds the hashes and the keys that guard them.
* **Questions fixed after sitting every test as a student** (118 pieces of work, 1,129 questions):
  * Biology Activity 1B Q2 and Q10 now show the cell picture they refer to;
  * Activity 3A Q5, Q6 and Homework 4B Q7 now say which lens colour is which magnification.

  New portals start corrected; existing ones are corrected once at start-up, safely.
* **Fixed:**
  * an admin could see and overwrite any other admin's mailbox and app password;
  * setting a child's password on the old shared settings form didn't sign out their sessions;
  * the "current page" mark on sub-tabs.
* **Help:** 9 new and 6 rewritten articles (142 in all), and "Help for this page" on the new pages.
* **Database:** version 22, additions only: 2 tables (one-time tokens, error reviews) and new columns. A backup is taken before the upgrade, as always.
* **Checks:**
  * 1124 of 1124 original checks;
  * 266 pytest tests (51 new): every test the specification asks for, penetration tests on the new pages, and the student walk-through;
  * a Chromium render of every page for every kind of user at 1440×900 and 390×844;
  * the 12 colour-scheme combinations.

  Firefox wasn't available in the test environment.

## Version 35.0 features

* **Every question makes sense on its own.**
  * I checked all 981 built-in questions as a student would, and corrected the 32 that depended on something the student couldn't see when the question appeared by itself (8 in Biology and 24 in Chemistry, across 13 tests and 36 fields).
  * Examples: Homework 3B's "Which student in Q1…" now gives all four students' lenses. Activity 5B's "Dependent variable" and its neighbours now include the whole nichrome-wire investigation and its results.
  * New portals start corrected. Existing portals are corrected once at start-up:
    * a test with past attempts gets a new version, so past answers keep their wording;
    * a test in use waits until it's free;
    * a question you've reworded yourself is never changed.
  * Information that several questions share (an investigation, story or data) is now shown with every one of them.
* **Checks before importing questions.** The check page explains each problem and what to do:
  * rows that will be skipped;
  * repeated question numbers (kept, marked with a *);
  * pictures that weren't accepted, with the reason;
  * pictures named but not uploaded;
  * uploaded pictures no question uses;
  * tests in use.
* **Pictures on answers.** A new Answer Images column, shown with the mark scheme. Several pictures per question or answer are separated by semicolons; img:name works in table cells.
* **The Claude prompt explains pictures.** Claude now names picture files and adds a Pictures sheet saying what each must show, so you can upload them separately. It also keeps every question self-contained.
* **Search and edit questions** (Question bank > Search and edit questions):
  * filter by year, subject, topic, section, type of work, question type, marks, pictures, test or words;
  * edit any question's wording, shared information, options, answer, marks and pictures;
  * every outcome gets a clear message: changed straight away, saved as a new version, or can't change yet because the test is in use.
* **Force update on upload.** A picture-only change now counts as a change. Force update applies every change in the file, pictures included. Pictures that weren't uploaded again stay as they were.
* **Security:** picture uploads were stored without checking what the files were, and the picture route served any file it held. A script disguised as a picture could therefore run inside the portal (stored cross-site scripting).
  * Pictures are now checked by their content: PNG, JPG, GIF or WebP, up to 5 MB.
  * The route serves only images, with headers that stop anything in them running.
* **Checks:**
  * 1118 original checks and 1124 with the live launcher;
  * 125 unit tests;
  * 39 integration tests (every route for every role);
  * 47 new tests for this version;
  * 3 browser tests, which now include the new pages.

## Version 34.0 features

* **The time bar on a test is always in view.** It used to slide under the page header when scrolling. Now:
  * it stays pinned just below the header;
  * while scrolling through the questions it turns into a slim bar (time, answered N of M, flags);
  * back at the top it's full again.
* **The buttons at the end of a paper** sit in one tidy row of equal height ("Hand in my answers" and "Save and finish later"; the reason and "End now"), stacking cleanly on a phone.
* **Practice work:** leaving the page (another tab, the home screen, closing it) saves the answers at once, and the timer stops while the page is hidden.
* **Exam conditions have more controls:**
  * the rest of the portal stays closed (as before), and menu links are hidden;
  * the browser warns before the page is closed;
  * full screen is offered where the device supports it;
  * leaving the page or full screen shows the student a warning and is recorded for the parent.

  New on Tests > Timers: **Always use exam conditions for** practice tests, surprise tests, homework, quizzes or activity sheets that a parent sets. Work a child starts alone stays relaxed.
* **Automated tests with pytest:**
  * `tests/conftest.py` gives every test its own portal in a temporary folder, seeded with every role, set work of every kind, attempts in every state, answers and timing, and replaces email, web calls (ntfy, Telegram, cloud), SFTP and Box with fakes;
  * unit tests: `tests/test_unit_*.py`;
  * integration tests, including every route for every role and the full journey from first sign-in to the charts: `tests/test_integration_*.py`;
  * Playwright browser tests: `tests/test_browser_*.py`, marked `browser`;
  * the original 1124-check script also runs as a pytest test, marked `legacy`.

  Install with `pip install -r requirements-dev.txt`, then `python -m playwright install chromium firefox`. Run with `pytest -m "not browser"`, `pytest -m browser --browser chromium --browser firefox`, or `pytest`. `tests/minipytest.py` runs the same files on a computer where pytest can't be installed.
* **Fixed (each with its own regression test):**
  * time and idle heartbeats were blocked during an exam, so time wasn't recorded for exam work;
  * port 0 was accepted by the field rules;
  * another website could sign people out through the sign-out link;
  * buttons and tabs on phones were smaller than 44px;
  * the parent's Overview scrolled sideways on a phone;
  * the time bar was hidden under the header.

## Version 33.0 features

* **Test IDs and attempt IDs.**
  * Every piece of scheduled work gets a test ID (for example TST-20261214-A7K2) and every attempt an attempt ID (ATT-20261214-M9P4). An attempt at scheduled work shares its test ID; work a child starts on their own gets its own.
  * IDs are capitals with no look-alike characters, unique (the database refuses duplicates), and can be typed in any case.
  * Database triggers give every new row its ID, whichever page creates it. Existing work and attempts get theirs the first time 33.0 starts.
  * The database changes are additions only: new columns, indexes and triggers. Nothing existing is changed or removed.
* **Open by ID.**
  * Students type an ID on My desk or My tests to open or carry on with their own work.
  * Parents type one on Evaluate work, Results or Scheduled work to go straight to evaluating it, or to rescheduling work not started yet.
  * Anyone else's ID simply isn't found, and admins can't use it.
  * The IDs show in the parent grids and on the test, results and evaluation pages.
* **Excel with Claude: named by ID and checked on the way back in.**
  * A single attempt downloads as `<test ID>_<attempt ID>_<subject>_<type>.xlsx` (TST, QUZ, HWK, ACT, SUR).
  * A new Details sheet lists the IDs, and every question row carries the test, attempt, student and question IDs. The student is identified by username.
  * On upload, every row is checked first. If any ID doesn't match the portal, a mark isn't a number or is outside 0 to Max Marks, or a question is marked twice, nothing is changed and each problem is listed with its row. Otherwise all marks are saved together.
  * Before, a file with problems was partly applied and too-high marks were silently capped. Rows with no mark are simply left unmarked. Files made by earlier versions still import.
* **Question uploads never change or remove existing questions without a tick.**
  * For tests already in the portal, the check page lists each changed question (now and in the file) and each one missing from the file, with tick boxes, plus "apply every change listed".
  * Unticked changes keep the portal's question, missing questions stay, and new ones are added.
  * A new version keeps past answers linked to the questions they answered. An upload with no real differences changes nothing.
  * The templates' Question UID column matches questions exactly.
* **Time and idle tracking.**
  * While a test is open, time counts as active while the child types, clicks or scrolls, and as idle after a quiet spell. The default is 60 seconds; change it on Tests > Timers.
  * Time with the test hidden in another tab isn't counted.
  * Totals reach the server in batched heartbeats every 15 seconds and when the page closes. They only ever grow, and are capped at the time since the attempt started.
  * The new **Progress > Time** tab shows overall, active and idle time per attempt, and the slowest sections. Opening any bar shows its sections, then each question's time, idle seconds and marks, by mouse, keyboard or touch.
* **Signing in always goes to your own home page first.**
* **Fixed while building:**
  * the 32.0 in-use protection covered only one of the question import's modes, and now covers all of them;
  * the ID backfill could give a piece of work and its attempt different test IDs;
  * saving Timers would have failed with the new idle setting;
  * a parent with no linked children asking for another child's Time page saw a page instead of a refusal.
* **Help:** four new articles (IDs and Open by ID, Excel with Claude, Time and idle, Safe question updates) and "Help for this page" on the new pages; 128 articles in all.
* **Checks:** 1124 checks pass, including the live launcher run, real-browser checks of the Time drill-down at 1440×900 and 390×844, and penetration tests on the new routes:
  * IDs belonging to other families or children;
  * heartbeats without a token, for someone else's attempt, or with inflated numbers;
  * Excel files with foreign attempts;
  * typed text in the ID box.

  The colour-scheme check (six schemes in light and dark) passes too. Browser checks ran in Chromium; Firefox wasn't available in the test environment.

## Version 32.0 features

* **Mode and colour scheme: every choice now changes the portal.** I rendered all 18 combinations. Before, three light schemes shared one dark look, and the two dark schemes ignored Light mode.
  * Every scheme now has its own light and dark look (11 in all): Warm slate has Slate night, Sage and parchment has Sage night, and Royal indigo has Royal night. Dark study and Charcoal espresso have light companions (Study light, Espresso light).
  * Light and Dark always differ. Two pairings are intentional and the settings hint says so: Classic navy and teal's dark look is Dark study (the dark look you liked), and the two dark schemes look the same in Dark and in Same as my device.
  * Every look passes WCAG AA, and message banners, buttons, links and headings all follow it.
  * The colour scheme switch has gone from the page header. Choose in Settings > My account > Display and reading; admins also set the scheme for everyone in General settings.
* **Message banners:** the stretched oval was the icon being allowed to grow; it's now a fixed small circle. Banners take the scheme's own colours.
* **Progress filters** sit on one line with the buttons. Choosing an option updates that section in place, with no reload and no jump to the top. Without JavaScript the Show button still works and returns to the same place.
* **Clearer headings, with help on every one.**
  * "By subject" is now "Performance by subject", "By kind of test" is "Score breakdown by test format", and "By topic" is "Performance by topic", each with a line on its scope.
  * Every section and card heading on every page, for every user, has a "?" explaining what it shows and what to do. A check enforces this.
  * Headings follow one order on every page. Menus and labels are in sentence case ("My desk", "Question bank"), and counters say "1 day" or "2 days" correctly.
* **Parent and student sub-tabs** (such as Progress and Activity) use the same underline tabs as the Admin pages.
* **The email settings page** is a clean two-column form, with labels on one line and explanations underneath. The error and audit logs wrap long text instead of scrolling sideways.
* **Tests keep their integrity while they're in use.** A test that's scheduled, to do, being worked on or waiting for evaluation can't be deleted, hidden, re-marked or re-timed, and the parent is told why.
  * Switching a year, subject or topic off leaves such tests visible until they're evaluated.
  * "Also use it for the tests already in the bank" on Timers skips them, and Excel import skips them.
  * Undo won't change them. Showing a test again, or cancelling work that hasn't started, is still allowed.
  * Rescheduling or cancelling unstarted work on Scheduled work is unchanged.
* **Fixed while testing:**
  * a subject switched off still appeared in the child's subject list;
  * Undo refused two harmless actions (showing a test again, and cancelling unstarted work).
* **Help:** new articles on tests in use and on the "?" beside every heading, and the colour schemes article rewritten; 124 articles in all.
* **Checks:** 1095 checks pass, including the live launcher run. The colour-scheme browser check covers each of the six schemes in both Light and Dark mode at 1440×900 and 390×844, with no overflow, clipped words, overlapping controls or contrast problems. It ran in Chromium; Firefox wasn't available in the test environment.

## Version 31.1 features

* **Help and guides use today's names everywhere.** A final consistency pass found Help still describing the parent's menu as "Marking" (now Evaluate) without Scheduled work, three articles still pointing to "Marking >", and the Progress article describing the charts replaced in 31.0. The access guide described Progress the old way and still listed the portal name on the Shared email and Claude page. All are corrected, and a new check fails if Help ever uses the old names again.

## Version 31.0 features

* **General settings for admins** (Admin > Settings > General). It holds:
  * the portal name;
  * the colour scheme for everyone;
  * notes about students;
  * the admin's own Display and reading and Calendar link (still in My account too).

  The portal name and students notes have left the Shared email and Claude page, which now points here. The old form address still works.
* **Six colour schemes.**
  * The schemes: Classic navy and teal (Student Desk, the default), Warm slate, Sage and parchment, Royal indigo, Dark study and Charcoal espresso.
  * Choose one from the list at the top of every page, or in My account > Display and reading. "Colours" is now **Mode** (Same as my device, Light, Dark).
  * In dark mode a light scheme uses its matching dark scheme. Dark study and Charcoal espresso are always dark.
  * Admins choose the scheme for everyone who hasn't chosen their own.
  * Schemes are allow-listed on the server, so an unknown or damaged value falls back to Classic navy and teal. They're drawn on the page's `<html>` element, so there's no flash of the wrong colours.
  * Choices are kept in each person's settings and in the browser session (the sign-in page follows it). The scheme for everyone is one additive upsert in the settings table, with nothing else touched.
* **One colour system.** Every colour comes from one table of semantic tokens (`--bg-canvas`, `--bg-surface`, `--text-primary`, `--accent-primary`, `--focus-ring`, and the success, warning, error, information and highlight pairs) in `studyportal/themes.py`, which also generates `static/themes.css`.
  * Every scheme is checked against WCAG AA: text, links, buttons, badges, and focus rings at 3:1.
  * Error pages follow the scheme too.
* **The parent's Progress page, clearer and actionable.** One set of filters (subject, section or topic, dates) drives everything:
  * **Strengths and gaps:** the top strength, the weakest section, and what to revise next.
  * **Marks over time:** one point per evaluated piece of work. Each point's tooltip shows the date, work, subject, section, raw marks, percentage and the change on the previous one, by mouse, keyboard or touch.
  * **Recent scores:** the last eight, with raw marks, percentage and an **On track** / **Needs practice** / **Priority focus** badge.
  * **Subject and section mastery:** weakest first.
  * **Marks breakdown:** full marks, part marks, no marks and not answered.

  Each has a plain-English line saying exactly what it shows and a "?" explanation. Empty and single-result states explain what will appear. The old duplicate charts ("Recent scores" trend, a second "Marks over time", "Topics, weakest first", and the weakest and strongest section tables) are replaced by this one block.
* **Mobile comfort:** 44px touch targets, room for notches and rounded corners (safe areas), full-height pages on phones (dynamic viewport units), and standard scrollbars in Firefox and Chrome.
* **Help:** three new articles (General settings, Colour schemes and Mode, Reading the Progress charts), 122 in all, searchable, with "Help for this page" on every page.
* **Checks:**
  * 1077 checks passed in 31.0 (1078 in 31.1), including the live launcher run, real-browser checks and the simulated parent and child.
  * Penetration tests cover the new parts: unknown schemes, scheme names containing code, the switch's security token, its return address, General settings for non-admins, and other families' progress.
  * A separate six-scheme check (`tests/theme_check.py`) found no sideways overflow, clipped words, overlapping controls or contrast problems at 1440×900 and 390×844 for any scheme. It ran in Chromium; Firefox wasn't available in the test environment.

---

## Version 30.0 features


* **No duplicate work, of any kind.** A child can't be given the same work again while the earlier one is still scheduled, to do, in progress or waiting for evaluation. Once it's evaluated, it can be set again.
  * Before, this only covered tests from the question bank. It now also covers tests the portal generates (for example "Homework test: Biology, 1. Animal and plant cells"), Set practice on the topics list, mixed practice tests and surprise tests.
  * It's checked on the server. A refused test is undone before anything is saved, and a refused topic practice doesn't quietly fall back to another kind on the same topic.
  * Duplicates made before this version are labelled "same as another open item" on Scheduled work, so you can cancel one.
* **Clearer names for parents.**
  * **Set a test** makes new work. **Scheduled work** (formerly "Set work") is where you look after it, with **Reschedule or cancel**: change when it opens, when it's due, practice or exam conditions, or your note, or cancel it. The questions never change, and work is locked once started.
  * **Mark work** is now **Evaluate work**, under an **Evaluate** menu, and "waiting for marks" reads "waiting for evaluation".
* **A tab for each child** on Overview and Progress. The child switcher on Progress had never appeared, because the page couldn't see the list of children; that's fixed too.
* **Student Desk everywhere** people see a name: pages, Help, emails, guides and installer messages. A portal still called "Study Desk" (the old default) is renamed on upgrade; a name someone chose is kept. The Windows scheduled task keeps its name ("Study Desk portal"), so existing installs upgrade normally. Release files are now called **StudentDesk_…**.
* **Signing in:** opening the sign-in page (or the email-code page) while signed in takes you straight to your home page.
* **Corrections only after evaluation.** Fix it appears only once a quiz, homework, activity or practice test has been evaluated. Surprise tests, work done in exam conditions and review sets don't offer corrections.
* **Notices clear themselves.** When what a notice is about is done (work handed in or evaluated, results opened, a correction checked, a problem acknowledged, a backup working again), it's marked read and leaves the home page and the bell. Everything stays in the full Notifications list, and work still to do stays under Action needed. This also works for notices already in your portal.
* **Help for every page.** Every page has *Help for this page* at the top right, opening its own article or Help searched for that page. There are 7 new articles (119 in all), covering Scheduled work, Evaluate work, notifications, child tabs, signing in, when corrections can be made and Student Desk itself. Help is searchable for every feature.
* **Readable in dark mode, everywhere.** A new automatic audit measures every piece of text, and every box and dropdown, against its real background in a real browser, on each role's pages in dark and light mode, to WCAG AA (4.5:1, or 3:1 for large text).
  * It found 50 problems, mostly older fixed colours: question cards, panels, notes, tabs, headings, labels, timetables, mark schemes, shared passages, badges and dropdowns. Some were as low as 1.1:1. All now take their colours from the palette.
  * Flashcards are fixed in both modes, with proper spacing under the card.
* **Fixed while testing:**
  * the student's desk crashed when a test had questions without a section;
  * a results page with lost marks on a surprise test crashed (introduced and caught during this release);
  * the first version of the duplicate rule mistook any two generated tests in a subject for the same work, because their names live in a different column; caught before release.
* **Checks:** 1050 checks pass, including the contrast audit in both modes, the browser sweep at 1440×900 and 390×844, the live launcher run, penetration tests on the new rules, and the simulated parent and child. Checks written before the duplicate rule, which set the same generated test twice, now cancel or finish the earlier one first, as a parent now must.

---

## Version 29.0 features


Version 29 is a polish release: every screen looks and behaves like a finished commercial product. No route, saved data or business rule has changed.

* **The Student Desk look.**
  * Deep navy (#0B2536) for headings and navigation; teal for actions and active states; warm amber (#D99B26) only for highlights; white cards on soft slate (#F8FAFC) with 1px borders.
  * Teal is #0D9488 for accents and focus rings. Primary buttons and teal link text use a slightly deeper #0F766E, because white on #0D9488 is only 3.7:1, below WCAG AA's 4.5:1 for normal text.
  * One sans-serif font stack, with tabular figures on scores, timers, dates and percentages so numbers line up.
  * Charts use the same palette.
  * New portals are called **Student Desk**. An existing portal keeps the name it has saved; change it in Admin > Shared email and Claude > Portal name.
* **Error pages that never leak.** 400, 403, 404, 405, 413 and 500 already had styled pages. Every other HTTP error (401, 409, 410, 415, 422, 429, 503 …) now gets one too, with an error code and a way back. No page ever shows a traceback, SQL or a file path, under Waitress, Cheroot or Werkzeug.
* **Fresh files after every upgrade.** CSS, JavaScript and images carry the version in their address, so browsers pick up new styles straight away and can cache them safely in between.
* **One layout, shared parts.**
  * `base.html` has title, content and scripts blocks.
  * `templates/_macros.html` holds the shared form field, status badge, score card, empty state and pagination macros, now used on the progress pages, Set work, the work list and the Error log (100 entries a page; the CSV still has them all).
* **Messages by meaning.** Every message is a banner marked success, information, warning or error, with an icon, a close button and a label for screen readers. Errors and warnings are announced straight away.
* **No browser pop-ups.** Handing in a test and clearing a drawing now use the portal's own confirmation dialog, like every other confirmation. The browser's box is only a fallback for very old browsers.
* **Input checking across every page.** An audit of every form that saves something, for every role, found about 75 boxes without a length limit and an email box typed as plain text. Now one table of rules applies twice:
  * the browser gives each box its limit and type;
  * the server refuses anything too long or wrongly shaped (phone numbers, ports, email addresses) in plain words before any page saves it.

  Children's answers, working and drawings aren't limited. A tick box that shares a field's name is never mistaken for that field.
* **Secrets stay secret.** A check puts real-looking passwords, keys and tokens into every secret setting, then reads every admin page's source: none appear. The ones the portal encrypts are confirmed encrypted where they're stored.
* **Works on Windows, Mac, Android and iPhone.**
  * Safari and Firefox prefixes are added, and newer layout features have fallbacks.
  * Boxes use 16px text on phones, so iPhones don't zoom in.
  * Select menus look the same in every browser, long words wrap instead of spilling, and images scale down.
* **Fixed while testing:** on a phone, the student's subject page tabs (Everything, Activity, Homework, Practice Test) overlapped each other.
* **Checks:** 1026 checks pass, including a sweep of every page each role reaches, in a real browser at 1440×900 and 390×844: no sideways scrolling, no cut-off words, no overlapping controls. The new pages were penetration-tested too. Browser checks run in Chromium (the engine of Chrome and Edge); Firefox and Safari weren't available in the test environment.

---

## Version 28.0 features


* **No duplicate scheduling.** A test from the question bank can't be set again for a child while the earlier one is still open: scheduled, to do, in progress, or handed in and waiting for marks. Once it's marked, it can be set again.
  * The rule is checked on the server, on every page that sets work (My children and Set a test), so it can't be bypassed.
  * The message says why, and points to Set work.
  * Surprise tests and practice on a weak topic are made fresh each time, so they're never duplicates.
* **The student is told, too.** Starting a test that's handed in and waiting for marks shows a message ("try a different test"), and no new attempt is made. Starting one that's in progress carries on where they left off.
* **Set work (Tests > Set work).** Every piece of work set for each child, with its status: scheduled, to do, overdue, in progress, waiting for marks or marked.
  * Until the child starts it, a parent can change when it opens and when it's due, practice or exam conditions, and the note, or cancel it. The child is told either way.
  * Once started, handed in or marked, it's locked (checked on the server too).
  * View-only relatives can see the list but not change it.
* **Reminders and overdue work.**
  * The student's desk shows *Due soon* (two days ahead) and *Overdue* work at the top, with Start or Carry on, and the child gets one notice a day for each.
  * Due work appears once on the desk; it used to be listed again under *Needs your attention*.
* **Every pie slice and number card opens the work behind it,** in a grid with tabs for To do, Scheduled, In progress, Waiting for marks and Marked. This works for parents (per child) and students, with Start, Carry on, See it or Mark it on each row.
* **Timers explained.** Each kind of test now has a proper list: *1 minute per mark* (the timer fits the test), *No time limit*, or a number of minutes from 5 to 180, with "What do these choices mean?". The old box only suggested what matched what was already typed, which is why only "marks" appeared.
* **The official logo.** The full logo is on the sign-in page, the book-and-desk mark is in the header, and the browser icons use it too (sized for phones and tabs, with a light tile in dark mode).
* **Readable times in every grid:** for example *Sun 13 Dec 2026, 23:17 GMT* (error log, audit log, off-site copies, set work). Downloads keep the full detail: time to the second, time zone and UTC.
* **Alignment fixes, checked in Chrome:**
  * tick boxes sit with their own words, not floating above them (email and Claude settings);
  * boxes line up across a row even when labels differ in length or have notes under them;
  * the student's lists keep status and Start buttons in line;
  * the Question Bank download controls and buttons are tidy, and no label is cut off;
  * the pie chart has no square focus box.
* **Fixed while testing:**
  * an earlier piece of set work could look "in progress" after the same test was set again and started;
  * a view-only relative could reach the Set work edit page;
  * a parent with no linked children could ask for another child's work list and see an empty page instead of a refusal;
  * the error log's CSV had a column title that broke into two columns.
* **Checks:** 1011 checks pass, including the live launcher run, real-browser alignment measurements, and penetration tests on the new pages:
  * other families can't see, change or cancel set work;
  * work-list addresses can't be used to see other children;
  * admins see no children's work;
  * every change needs the security token.

  The simulated parent and child set work, try to set it twice, see the reminders and open the work behind the pie chart.

---

## Version 27.0 features


* **Why your Error log looked empty.** The screenshots were from **version 25.0**: version 26.0 shows counts in the *Type* list and has a *Health* tab. Version 25.0 didn't record your old off-site message, and nothing new had gone wrong since. To make this easy to check from now on:
  * the Error log starts with a **status line**: whether recording works, where it writes, the newest entry and the **program version**. **Add a test entry** proves it end to end.
  * if the log can't be written, it's **never silent**: the reason is on that line, on Health and in the server log. Testing found one such case (the folder couldn't be created), now fixed.
  * on first start, **past errors are brought in** from the portal's own records, within the retention period: refused sign-ins (with the username tried) and pages that failed or were refused to signed-in people. Robots probing for pages that don't exist are left out. The off-site message from your screenshot is brought in too (it was in 26.0 already).
* **2-step sign-in by QR code.** Setting up 2-step sign-in shows a **QR code** to scan with Authy, Google Authenticator, Microsoft Authenticator or any other authenticator app. The key to type is kept as a fallback, now in groups of four.
  * The QR code is made inside the portal; nothing new to install, and nothing is sent anywhere. The page is never stored by the browser.
  * Each code was checked with a real QR reader, and bit for bit against a second encoder.
* **Admin tabs, grouped.** Overview (Dashboard, Health), People (Users), Settings (email and Claude, network, certificates, time, sign-in codes, SMS), Security (Security, Firewall, Audit log, Error log) and Data (Backups, Off-site backups, Database check, Versions). The current group is highlighted and its pages sit on one line, which scrolls sideways on a phone. *Database check* and *Versions* are now in the tabs too.
* **A cleaner, modern look across the whole portal.** Business logic and saved data are untouched.
  * **One design system:**
    * a light neutral background with a light page header;
    * one indigo accent, with green, amber and red kept for meaning;
    * 1px borders and soft shadows;
    * an 8px spacing scale and a clear type scale;
    * system fonts, so nothing loads from the internet.
  * **Shared parts on every page:** buttons, inputs, tables, badges, alerts, filter chips, empty states, loading skeletons and a confirm dialog.
  * **Clear states everywhere:** hover, keyboard focus ring, disabled, and loading. A button that sends a form shows a spinner and can't be pressed twice.
  * **Forms explain mistakes under the box in plain words** before anything is sent (for example, "Use a number from 5 to 720."), instead of the browser's bubble.
  * **Confirmations** use the portal's own dialog: Escape or Cancel leaves everything as it was.
  * **Empty lists** show a proper empty state. Ask Claude and the test preview show a loading skeleton.
  * **Responsive** on phones, tablets and laptops: no page scrolls sideways, and wide tables scroll inside their own box. Dark mode now comes from the same colours. Motion is reduced for people who ask their device for less.
* **Clearer wording on the student's desk:**
  * "finished in the last 7 days" (it said "this week", next to a weekly card counting from Monday);
  * "This week (since Monday)";
  * "Practise all my mistakes", so it no longer looks like a repeat of *Review today*.
* **Checks:** 977 checks pass, including real-browser checks of the new design: button contrast, hover, focus, disabled, inline messages, the confirm dialog, the admin tabs, and no sideways scrolling at 390, 768 and 1366 px. The simulated parent sets up 2-step sign-in by scanning the QR code.

---

## Version 26.0 features


* **Your off-site message and the empty error log.**
  * The red *Last off-site run* message from version 23 is now in the **Error log** as five entries, one per destination, filed as *Failed operation*, with the original error text (such as `WinError 10049`). The page shows a plain message instead, with a **×** to close it.
  * Every message on every page can now be closed with **×**. Each off-site destination's last result can be closed too; the details always stay in the Error log.
  * The Error log's *Type* list shows how many entries each type has. If a filter hides everything, the page says so and offers *Show every type*. Failed off-site backups are *Failed operation*, not *System error*, which is why the *System error* filter showed nothing.
* **For students: learning, not just scores.**
  * **Review today:** questions you got wrong come back after 1, 3, 7 and 21 days, a few at a time, until you get them right 4 times in a row.
  * **Fix it:** after marking, correct a wrong answer using the feedback before seeing the full-mark answer, and win back half the marks you lost. Multiple choice is checked at once; parents check written answers.
  * **How sure are you?** Mark each answer Sure, Not sure or Guess. *Sure, but not right* lists the misunderstandings most worth fixing.
  * **My topics:** every topic in green, amber or red, with a Practise button.
  * **Exam technique:** command-word tips under questions (Explain, Describe, Compare, Calculate…), a pace guide in timed tests (about a minute a mark), and *Where the time went* after marking.
  * **Revision plan:** add exam dates and get a 20-minute session a day until each exam, weakest topics first, with a mixed review the day before. Today's session is on the desk.
  * **Flashcards** made from your own mistakes (in the menu).
  * **Encouragement without pressure:** days studied in the last 7 (instead of a streak that resets), *better than last month*, and new personal bests.
  * **Display and reading:** larger text, easier-to-read letters (helps with dyslexia), dark colours, and *Read aloud* buttons on questions.
* **For parents.**
  * **This week in 2 minutes** on the home page: what went well, one thing to practise (with *Set a practice on it*), and something to talk about.
  * **Worth a gentle look:** answers given very fast, many blanks, or work late at night. The child sees the same notes.
  * **One-click practice** on any amber or red topic, due in 3 days.
  * **Mark one answer at a time** with big mark buttons, easy on a phone (swipe left to skip).
  * **Corrections to check** when your child fixes an answer.
  * **Claude's monthly limit per family,** with a warning at 80% to that family's parents only.
  * **A calendar link** with exam dates, due dates and revision sessions, for Google, Apple or Outlook. The link is shown once and stored only as a fingerprint.
* **For admins.**
  * **Health:** one page, green, amber or red, for backups, each off-site destination, the restore test, disk space, the certificate, time, email, new errors and the database.
  * **A weekly restore test:** the newest backup is opened in a scratch folder and checked, as a restore would. A failure goes to the error log, with an urgent notice.
  * **Grouped errors:** one line per error code, with *Acknowledge* (stops counting as new) and *Resolve* (shows *Back again* if it recurs).
  * **Test connection** for each off-site destination, without making a backup.
  * **A daily summary email** of the day's important notices, if a person chooses it.
* **Help:** 17 new articles, updates to the changed ones, and a check that every "?" link opens an article that exists.
* **Fixed while testing:**
  * the student desk crashed once there was marked work and an exam date;
  * the parent home page crashed;
  * the parent's weekly card never appeared;
  * view-only relatives could open the new marking and corrections pages;
  * the topic map counted practice-test questions under "Practice tests" instead of their real topics;
  * the Claude warning at 80% could have reached every family's parents;
  * the student menu had no way to Flashcards.
* **Penetration tests** on everything new, all safe:
  * another family's parent or another child can't reach corrections, marking, practice, exam dates or Fix it;
  * made-up calendar links show nothing;
  * line breaks typed into an exam name can't add lines to the calendar;
  * auditors can't change anything;
  * every new form needs the security token;
  * display settings can't inject anything into a page.

---

## Version 25.0 features


* **The error log (Admin > Error log, formerly Error reports) now holds every error, from everyone.**
  * Every error message shown to anyone: students, parents, admins, and people signing in (with the username they tried). That includes form mistakes, pages someone isn't allowed to open, pages not found, forms open too long, blocked requests, and problems listed on a page (marks uploads, question uploads, timetable clashes).
  * Every failed operation and system error, with the full technical error: off-site backups (each destination), emails, Claude marking and Ask Claude, certificates, and faults on the portal's side.
  * **Jobs that run by themselves record their failures**; before, they were silently ignored. This covers the daily backup, the off-site schedule, the weekly report, DuckDNS, the time check, certificate renewal and the clean-up. So do emails sent in the background.
  * **Why your off-site failures weren't listed:** before this version, the error log didn't record them in every case. On its first start, 25.0 copies the off-site failures it can still find (in the audit log, the activity list and old notices, within the retention period) into the error log. It also records which destinations it switched off and what each still needed.
  * Each entry has the time, an **error code**, the type (user input, access, security, failed operation, system error), the account and role, the IP address, the page, **the message the person was shown**, the **technical error**, and any other details.
  * The grid is sortable and resizable, and searchable like the audit log (dates, account, type, code, any word). **Details** shows everything about one entry. **Download as CSV** works for Excel.
  * Error pages show their code (for example `AC-403`), so anyone can quote it.
  * The Dashboard and *Action needed* count only failed operations and system errors from the last 7 days, not typing mistakes. A flood of mistakes can't fill the disk: past a daily limit, only real failures are kept that day.
* **Times in the audit log and error log grids** are shown as **DD-MM-YY HH:MM:SS (time zone)**, for example `14-12-26 03:57:12 (GMT)`, and sort by the real time.
* **Deleting backups from the admin console.**
  * **On this laptop** (Admin > Backups): tick one or several backups (or tick them all), confirm, and press *Delete ticked backups*.
  * **Off-site** (Admin > Off-site backups > *Copies off-site*): choose a destination that's set up, press *Show its copies*, tick the ones to delete, confirm, and delete. This works for Box, SFTP/FTP, the NAS, Google Drive and OneDrive.
  * Only the portal's own backups are listed or deleted; nothing else in those folders is touched. Every deletion is in the audit log.
* **Forms and buttons line up.**
  * Security > *Sign-in, sessions and alerts* is grouped into *Signing out*, *Wrong passwords* and *Audit log and error log*, with short labels, the limits under each box, and number boxes.
  * On every form, the *Fields marked \* must be filled in* note sits on its own line above the fields (it was squeezed into the first box's place), and boxes in a row line up.
  * Password managers are asked not to put their icons in number boxes.
* **Notifications**: the filters and the *Mark all as read* and *Clear all* buttons share one tidy row, all the same height and evenly spaced, on laptops and phones. The sentence under the title fits each person, and the doubled *Portal Portal* tag is gone.
* **Fixed:**
  * the *default admin was added* notice appeared twice, and stayed after the set-up page had replaced that admin;
  * a portal where email was never set up kept trying to send every notification through Gmail, failing silently;
  * long notices pushed their date onto a line of its own;
  * the audit log page said only *the parent* could see it.
* **Penetration testing** of everything new or changed found two weaknesses, both fixed:
  * the audit log's CSV download could carry a spreadsheet formula typed into a search; it's now kept as plain text, as in the error log's download;
  * a redirect could, in principle, leave the portal if given another site's address; every redirect now stays on the portal.

  Also tested and safe:
  * path tricks on deleting and downloading backups, deleting files that aren't portal backups, missing security tokens, and other roles trying to delete;
  * scripts typed as usernames, forged error-log lines, made-up references, and odd searches;
  * access to the error log, and the security headers on the new pages.
* **Checks:** 890 checks pass, including real-browser layout checks (boxes and buttons measured in Chromium on a laptop and a phone), the simulated family, the live launcher run, and a run from the packaged zip itself.

---

## Version 24.0 features


* **Off-site destinations can be switched on only once they're set up.**
  * In *Destinations and schedule*, a destination that isn't fully set up has its **On** box greyed out, says what it still needs (for example *the folder ID* or *a sign-in to Google*), and links to its section.
  * Saving a destination's details switches it on once nothing is missing; otherwise it says what's still needed. If something required is missing, nothing is saved and the message says exactly what.
  * **When you upgrade**, any destination that's switched on but not set up is switched off, and admins get a notice saying which and why. This stops the red "five errors" message: only working destinations stay on.
  * If a destination stops being set up later (for example its sign-in is removed), the next backup switches it off and its section says why.
  * **Back up off-site now** is greyed out until at least one set-up destination is switched on.
* **Each destination shows its own last result, inside its own section, in plain words:** when it last backed up, or what went wrong and what to do (for example *the NAS refused the username or password*). The technical details go to **Admin > Error reports**, linked from that result. After *Back up off-site now*, one line says where the backup worked and where it didn't. The Dashboard lists the destinations switched on and warns if the last backup missed one.
* **Google Drive is one section**, in two steps: the OAuth client, then the sign-in. The leftover *Test the folder* button is gone. Signing out also switches Google Drive off, and changing to another OAuth client removes the old sign-in.
* **How long logs are kept.** Admin > Security: *Keep audit logs and error reports for this many days* (default **182**, about 6 months; from 30 to 3650). Anything older is deleted automatically every day, and at once when you save a shorter time. The audit log is trimmed whole days at a time, so its tamper check still passes. Backups made earlier keep their own copies.
  * **Upgrading:** portals still on the old default (365 days) move to 182, so audit logs and error reports more than 6 months old are deleted when 24.0 first starts. The backup made before the upgrade keeps them. A time an admin chose is kept.
* **Clear, friendly messages for everyone.**
  * No page or message shows raw technical error text any more: email, sign-in codes, text messages, Claude marking and Ask Claude, timetable photos, certificates, DuckDNS, Google and Microsoft sign-in, and undo all say what happened in plain words. The technical details go to Admin > Error reports.
  * Messages end with the right next step for the person: students are told to try again and tell a parent if it keeps happening; parents that the admin has been told; admins where the technical details are.
  * A page someone isn't allowed to open explains why, in words for a student, a parent, a view-only relative, an admin or an auditor (it used to say *This page belongs to the other account* to everyone). Missing pages and links that can't be opened that way are explained too, each with *Go to my home page* and *Go back*.
  * A form that was open too long says so, and that nothing was changed (it used to say the session had expired).
  * Autosave says why it didn't save: no connection, the page is out of date, you were signed out, or a problem on the portal's side.
  * Security limits name the setting in plain words (no more *log keep days must be between 30 and 3650*).
  * Technical problem emails go to admins only; they used to reach parents too.
  * Error reports are listed by when and what went wrong, and each says what the person was told.
* **Clashes and confusing wording fixed.**
  * Google Drive always said *set up first*, even when signed in, and signing out left it switched on, so it failed every night.
  * The off-site start time box was always empty after saving.
  * The Dashboard showed the word "multi" for off-site copies.
  * A *Require 2-step sign-in* box on Security did nothing: from the internet, 2-step sign-in is always required. The box is gone and the page says so.
  * Off-site passphrases now need at least 12 characters, typed twice; before, one typo could make a destination's backups impossible to restore. Passphrases you already saved keep working.
  * Off-site settings from before version 21 (one destination, Box as an "extra copy", one passphrase) are converted once, so nothing runs out of sight. An old *folder* destination that's still switched on is shown, so it can be switched off; it can't be switched back on.
  * *Shared email and Claude* has one name everywhere, and Error reports is on the admin menu.
  * Help: the off-site articles are rewritten (no more folder option or Box "main destination"), OneDrive is included everywhere, and there are two new articles: *When something goes wrong* and *How long audit logs and error reports are kept*.
* **Dry run:** the simulated family also meets everyday mistakes (a page they can't open, a page left open overnight, the wrong file for marks), and the admin sets up an off-site destination step by step. All 840 checks pass, including the live launcher run.

---

## Version 23.1 fixes

* **Fixed:** the **Microsoft OneDrive** section (and Google Drive sign-in) was hidden on portals still using the older single-destination setting, so its *set up first* link did nothing. Both sections now always appear on Admin > Off-site backups.

---


## Version 23.0 features

* **Backups now include the audit log** (sign-ins, security events, changes) **and error reports.** The server log is left out. They travel to every off-site destination and come back with a restore.
* **Off-site backups to Microsoft OneDrive, through Microsoft Graph API calls.**
  * One-time sign-in with a code (user-authorized uploads, OAuth 2.0); the portal never sees your Microsoft password.
  * Large backups are uploaded in 5 MB pieces, and old copies are removed after your retention period.
  * No OneDrive app or synced folder is used.
* **Google Drive, cleaned up:**
  * one *Google Drive* section, holding only Google Drive settings;
  * the backup time of day moved to *Destinations and schedule*;
  * **Sign in to Google** is greyed out, with an explanation, until the OAuth client ID and secret are saved (before, it silently did nothing);
  * a *set up first* link shows until you've signed in;
  * the Save button matches the others.
* **Help:** new articles on OneDrive, Google Drive and what a backup contains.

---

## Version 22.0 features

* **Off-site backups:**
  * the folder destination is gone (Box, SFTP/FTP, NAS by SMB and Google Drive remain), and the old passphrase boxes went with it;
  * the settings card is now just *Google Drive settings*;
  * **Back up off-site now** sits under *Destinations and schedule* and backs up to every destination that's switched on.
* **Backup folder on this laptop:** admins can choose any full Windows path. The default is unchanged (the `backups` folder in the data folder).
* **Buttons no longer run into text boxes:** inline forms and buttons are spaced and wrap properly on desktops, tablets and phones.
* **Sortable tables:** click any column heading to sort (numbers, dates and words), click again to reverse, and drag a heading's edge to resize.
* **Dates and times** show the year, month, day, time and the portal's time zone (for example GMT or BST) everywhere.
* **Help** updated for all of the above.

---

## Version 21.1 fixes (off-site backups page fixed)

* The admin tabs are back at the top of the page, with the page's own section tabs directly below.
* No duplicate choices:
  * the old "Where to" list (Nowhere, A folder, Google Drive directly) is gone;
  * the old single passphrase and "keep" boxes are gone;
  * destinations are switched on only in **Destinations and schedule**, each with its own passphrase.
* Every section has one **Save settings** button. Saving a destination's details switches that destination on, and an older single-destination setup is converted automatically.
* Destinations that aren't set up yet link straight to their section (the Folder section holds the folder's path).
* **Google Drive sign-in** is available whenever the new plan is in use.
* The Box section, and any form whose fields sit in two columns, is aligned properly. The "Fields marked * must be filled in" note now sits above the fields.

---

## Version 21.0 features

* **Notifications:**
  * the bell counts your unread notices, and **Mark all as read** clears it for you only;
  * **Clear all** empties your own list without touching anyone else's;
  * pending tasks stay under *Action needed*.
* **Set a test shows what you're setting as you choose:** the name, subject, kind, number of questions, marks and minutes, for a new test or an existing one.
* **Account notices:** people are told by email (and on their text channel, if set up) when an admin creates or changes their account, or a parent changes a child's details, password or year. Passwords are never sent. Admins can switch this off on Admin > Users.
* **Off-site backups, redesigned.**
  * Tabs for every destination and a **Destinations and schedule** card.
  * Switch on any combination of Box, an SFTP/FTP server, a NAS (SMB), Google Drive and a folder: every backup goes to all of them, each encrypted with its own optional passphrase.
  * Backups on the laptop are always on: daily by default, deleted after 90 days.
  * Off-site copies: daily by default, deleted after 182 days.
  * Admins set all four numbers. Manual backups and the newest three are never deleted automatically.
* **Every table's columns can be resized:** drag the edge of a column heading.

---

## Version 20.1 features

* **Upgrade fix:** `upgrade_portal` no longer uses PowerShell's `Expand-Archive`, which fails on some Windows PowerShell 5.1 machines with *"Cannot find an overload for ExtractToDirectory"*. It unzips with .NET directly, falls back to Windows' built-in `tar`, and stops safely, with nothing changed, if neither works.
  * **If your current upgrade script shows that error:** copy this version's `upgrade_portal.ps1` into your current portal folder first, then run `upgrade_portal.bat` again. The script that runs is always the one in your current folder.
* Everything from version 20.0 (Box backups, several versions kept in every storage) is included.

---

## Version 20.0 features

* **Off-site backups to Box.**
  * Uses a Box app with **Server-to-Server authentication (Client Credentials Grant)** through the official Python SDK `box-sdk-gen`, uploading into the Box folder you choose (shared with the app's service account).
  * Use Box as the **main** off-site destination, or as an **extra copy** of every backup alongside Google Drive, a NAS (SMB, SFTP or FTP) or a folder.
  * The Client Secret is stored encrypted.
* **Several versions in every storage.** Each destination keeps the newest backups (14 by default, the *keep* setting), and older versions are removed automatically. Other files in those folders are never touched.
* **Help:** *Off-site backups to Box* explains how to create the Box app, authorize it, share the folder and find its ID.
* `install_portal` and `upgrade_portal` install `box-sdk-gen` automatically.

---

## Version 19.0 features

* **My Desk:** every item under *Set by your parent* is a link that starts (or continues) the work.
* **Students see only their own notices.** Nothing about running the portal (upgrades, backups, admins, the database, security) ever appears for a student, in *Needs your attention* or in Notifications. Every notice shows how important it is (Urgent, Important, Information) and who it's for (You, Your child, Portal, Everyone).
* **Menu names:** My Desk, My Tests, My Timetable, My Progress.
* **Expired sessions:**
  * if a session ends for any reason, the page goes to the sign-in page with *Your session has expired*;
  * the idle sign-out defaults to **30 minutes**, and admins change it under Security;
  * the background check that notices an ended session doesn't count as activity.
* **Mark all as read** works for everyone, and only for their own notices.
* **Off-site backups by SFTP or FTP:** a username, password (stored encrypted) and any port, with FTP over TLS as an option. SMB NAS shares and Google Drive work as before. SFTP uses the `paramiko` package, which `install_portal` and `upgrade_portal` install automatically.

---

## Version 18.0 features

* **System notices are for admins only.** Upgrades, the temporary failsafe admin and database messages are shown only to admins and god mode. Older ones were moved automatically.
* **Action needed.** What each person must do now is listed first on their home page and in Notifications, and counted on the bell:
  * students: tests to start or finish;
  * parents: work to mark, and tests not handed in by the due date;
  * admins: the failsafe admin to delete, blocked accounts and recent error reports.
* **Mark with Claude now.** Live marking from a test's page or Marking > Mark work. Choose the key (automatic, your own, a child's, or the shared key if allowed); the marks and feedback are saved at once and progress is updated.
* **Off-site backups to a home NAS** using its **SMB username and password** (stored encrypted). Google Drive uses **user-authorized uploads (OAuth 2.0)**.
* **Uninstall with purge** (`uninstall_portal`, as administrator): needs a portal admin and the word PURGE, then permanently removes the portal and all its data.
* **Timetables download as Excel with their colours:** a printable weekly grid, plus a block list that can be uploaded again.
* **Admins choose the user first** (admins included) before setting up email or Claude keys. The shared mailbox and shared key stay available to every parent and admin.
* **Easier to use:**
  * breadcrumbs on every page;
  * the Undo message can be closed;
  * "Question Bank" naming;
  * Time zone sits under Settings, not Tests.
* **Fixed:**
  * the notification filters, and the other filter buttons;
  * the Set a test summary now follows your choices;
  * the security alerts status (alerts go to every parent and admin with an email address);
  * the "Mark with Claude" button was hidden for parents who had their own key.
* **Every email** from the portal starts with a subject prefix (normally `[Study Desk]`; change it in Shared email and Claude).

---

## Version 17.0 features

* **Find tests:**
  * each test shows **Times done** for the chosen child, with **Not tried yet** and **Done before** filters;
  * **Set this test** opens Set a test with that test chosen.
* **Set a test:**
  * a chosen test shows how often each child did it, when, and the best score;
  * with several children, the child is chosen in the form itself;
  * the existing test is set as it is, without making a copy.
* **Notifications:**
  * the **bell** at the top shows the unread count and opens every notification, grouped into **Urgent**, **Important** and **Information**;
  * home pages show only unread urgent and important notices, under *Needs your attention*;
  * *Latest activity* is on the Activity page only.
* **A clearer top bar for everyone.** Your work is on the left: the children's pages for parents, your learning for students, and Dashboard, Users, Security, Backups and Audit log for admins. The bell, Settings, Help, **your name** and Sign out are on the right.
* **Help opens in a new tab** (the Help link and every **?**) and is refreshed for all features.
* **Idle sign-out for everyone, god mode included.** A warning appears a minute before, with *Stay signed in*. Admins set the time under Security; god mode is never longer than 10 minutes.
* **Backups made easy to find.** The admin Dashboard has a **Backups and disaster recovery** card: local backups, the **daily off-site backup to Google Drive or a home NAS**, restore, and versions, upgrades and rollback. Settings lists them too.
  * Upgrades still never delete settings, progress, questions or answers: a backup is made first, the data is only added to and checked, and the old program is kept for rollback.

---

## Version 16.0 features

* **Settings, behind the gear icon (⚙ Settings, top right).** One page with everything each person may change:
  * **Me:** account, password, 2-step sign-in, sign-in codes, my email account.
  * **Family** (parents): Claude API key, My children, Timers, time zone.
  * **Portal** (admins): the portal's own settings.
* **Everyone's own email account.**
  * Each person can save their own Gmail address and **Google App Password** (Settings > My email account). Normal Gmail passwords are refused.
  * The portal then sends that person's emails through their own mailbox. Emails caused by a parent's action, such as a test set for a child without a mailbox, go through the parent's mailbox, and only otherwise through the shared portal mailbox.
  * Passwords are stored encrypted and never shown again, even to admins. Admins can set up a mailbox for a parent or student who asks.
* **Claude API keys per family.**
  * Parents save their own key, and optionally a different key for one child (Settings > Claude API key). Admins can set a parent's key.
  * Marking with Claude, Ask Claude and timetable photos use the child's own family's key, never another family's.
  * The shared portal key is used for a family without its own only if an admin ticks the option. Upgraded portals keep using their shared key until each family has its own.
* **Sign-in codes by phone notification (ntfy) explained where you set them up.** My account > Sign-in codes suggests a private topic and gives three steps: install the ntfy app, subscribe to the topic, press *Send me a code*. Telegram and text-message steps are there too. If no code service is switched on yet, the page says so and points admins to Admin > Sign-in codes.

---

## Version 15.0 features

* **Progress charts.**
  * Students get a simple view: a pie of where their work is, and a bar for each subject (green, amber, red) that opens the subject.
  * Parents get a detailed view: where the work is, the average by subject and by kind of test, recent scores over time, and every topic from weakest to strongest, with shortcuts to mark waiting work or set a surprise test on weak topics.
  * Overview shows the same at a glance, and the admin dashboard has headline numbers.
  * The charts are drawn by the portal itself, so they work offline at home and print well.
* **An interactive My progress page for students:**
  * numbers for to do, in progress, waiting for marks and the average;
  * **What's waiting for me**, with All, To do, In progress and Scheduled buttons, and one-tap Start or Continue;
  * **Needs more work**, listing weak topics with **Quiz me on this** and **Practise my mistakes**.
* **Runs in the background.**
  * **start_portal.bat** starts the portal as a background web server that every laptop, phone and tablet at home can reach.
  * The window shows the addresses for 90 seconds and closes by itself. Closing it doesn't stop the portal, so nobody can stop it by accident, and starting it twice doesn't run two copies.
  * **stop_portal.bat** stops it after you type *yes*. The server's messages go to `logs/server.log` in the data folder.
* **Fixes.**
  * Quizzes and tests a child makes for one topic now count in that topic's progress (earlier ones are fixed automatically).
  * Topics with the same name in different subjects are labelled with their subject.

---

## Version 14.0 features: fixes from the first installation, and a cleaner look

* **Set-up page.**
  * It now offers both ways to start: **sign in with the default admin** (the username is filled in for you; the password is in FIRST_SIGN_IN.md), or create your own accounts.
  * The backup-restore form no longer spills above the header (a layout bug since version 6).
  * The time-zone list stays filled, with your choice kept, after a mistake on the form.
* **Required boxes are marked with a red star** on every form, and each form says what the star means.
* **My children** is rebuilt as one card per child, with four fixed panels: details and weekly goals, school year, tests the child starts, and password.
  * The duplicate **Set work** section is gone (that's on Tests), and boxes never move while you fill them in.
  * The Year list starts with "Choose a year", so a year is never set by accident.
  * Saving details now saves the email address too.
* **Marking with Claude, in one place (Marking > Mark work).**
  * Step 1: tick the handed-in work and download it as one Excel file, with answers, rough work, marks available and mark schemes.
  * Step 2: copy the prompt for Claude.
  * Step 3: upload the marked file back. Marks, feedback and progress update, and the upload is checked by the integrity guard.
* **A cleaner, calmer layout.**
  * The parent menu is down from 15 items to 9: Overview, My children, Tests, Marking, Progress, Timetables, Question bank, Help, My account (plus Sign out). Related pages are tabs.
  * Menus fit the screen and use plain sentence case; kinds of test are written the same way everywhere (*Practice test*, *Activity sheet*).
  * Cards, forms, buttons and tables share one style, and the help page for parents shows every article correctly again.

---

## Version 13.0 features

A review release: clashes, access rules and security were checked end to end, and everything found was fixed.

* **ACCESS_GUIDE.md: who can do what.** It covers the seven kinds of user (signed out, student, parent or guardian, view-only relative, administrator, auditor, god mode): what each can do, and every page with who can open it. It's generated by signing in as each of them and opening every page, and a test fails if the guide and the portal ever disagree.
* **Least privilege rechecked.** Each kind of user can open exactly the pages they need, and every one of those pages can be found from their menus. View-only relatives can no longer open the Timers page.
* **Security fixes from penetration testing:**
  * **Open redirect:** sign-in can no longer be tricked into sending someone to another website after signing in, for example with `/\evil.example`.
  * **Spreadsheet formulas:** text typed by a student that looks like a spreadsheet formula (`=HYPERLINK(...)`) is kept as plain text in every download, so it can't run when a parent opens the file.

  Also tested and confirmed safe: SQL injection, stored scripts, forms without a security token, opening another family's work, path tricks, forged session cookies, extra form fields that try to change a role, fake or broken files, oversized answers, changes made through plain links, and folder listings. Security headers and cookie settings were checked on every page.
* **Real-life clashes fixed:**
  * A parent can no longer delete a test, its questions or its subject while a child is in the middle of it.
  * God mode no longer crashes on the personal account pages.
  * Every account now always has a user type, including those made on the set-up page.
* **Clearer question templates.** The Questions page explains which download to use: *New subject* (empty template with a Claude prompt), *Column guide* (an example row), or *Adding to an existing subject* (download with the For Claude sheet).

---

## Version 12.0 features

* **Default timers (parents: Timers).**
  * The portal gives every kind of test a timer: quizzes 15 minutes, homework and activity sheets 30, practice and surprise tests 1 minute per mark plus reading time.
  * Parents change each default (minutes, *marks* or *none*), give a different timer when setting a test, and can apply a default to the tests already in the bank.
  * A test keeps the timer it started with.
* **Download everything for Claude** (Questions page). Download every question, answer, mark and permanent ID for every year and subject, or for one year or subject. The file includes a **For Claude** sheet with the rules, a summary of every section, and a prompt to paste, so Claude adds new questions to existing sections without duplicating or changing anything.
* **Strict integrity.**
  * Question uploads and marks uploads run as a single change, followed by checks that no account, attempt, answer or set test was lost, that the questions of every past or set test are unchanged, that results only change when marks are uploaded, and that the database check is clean.
  * If anything fails, the whole change is cancelled, the parent is told why, and admins get an error report.
  * Re-uploading a test makes a new version, keeping the old one and its results. The Excel templates explain this.
* **Rollback for admins.**
  * **Admin > Versions** switches any test back (or forward) between versions of its questions, without changing results.
  * Every upgrade saves the program it replaces, with a data backup from that moment. **rollback_portal** (as administrator, plus a portal admin's sign-in) puts it back.
  * **Admin > Error reports** collects every server error, cancelled upload and rollback, and every admin is alerted.
* **End now.** Students can end any test early, in practice or exam mode. What's done is handed in and can be marked, and the reason and the number of questions answered are recorded and shown to parents. Parents can also close unfinished work a child left, so it gets marked.

---

## Version 11.0 features

* **Practice mode or exam mode, chosen by the parent.**
  * Every kind of test (quiz, activity sheet, homework, practice test, surprise test) runs in relaxed **practice mode** by default: the timer is visible, it counts into minus if time runs over, and there's no automatic hand-in.
  * **Exam mode** works like school: instructions first, the rest of the portal closed, leaving the page recorded, and automatic hand-in when time runs out.
  * Parents choose the mode on **Set tests** and **Surprise test**, and on **My children** for tests the child starts on their own.
* **Rough work and drawing.** Every question has a **Rough work** box for calculations. Written questions, and multiple-choice questions worth 2 or more marks, also have a **drawing pad** with pen, eraser, graph paper, undo and clear. It works with touch, a pen or a mouse, and opens by itself when a question asks for a graph, sketch or diagram. Answer boxes grow with the marks. Rough work and drawings are saved as you go, shown when marking, included in the marking spreadsheet, and sent to Claude with the answer.
* **The same question, different marks.** A question can be worth different marks in different tests. On a test's page, a parent changes marks for that test only: totals and past results are recalculated, other tests keep their marks, and it can be undone.
* **Permanent IDs and strict references.**
  * Subjects (`Y7-CHE`), topics (`Y7-CHE-T002`), tests (`Y7-CHE-PT-41`, or `GEN-000123` for tests the portal makes) and questions (`Y7-CHE-Q00015`) have permanent IDs.
  * A question keeps its ID in every test and across Excel re-uploads, using the new **Question UID** column.
  * The database refuses links to missing items and removes what belongs to anything deleted. It's indexed by year, subject, topic and kind.
  * **Admin > Database check** (or `python manage.py db-check`) shows whether every link, ID and total is consistent; the check also runs at every start.
* **Clashes fixed.**
  * Last version's per-child "hand in when time runs out" switch clashed with choosing a mode per test, so it's been replaced by the per-test choice and the child's default.
  * The help explains that *exam mode* isn't the same as a *Practice Test*, which is a kind of test that can run in either mode.

---

## Version 10.0 features

* **Flag questions for review.** In every quiz, activity, homework and practice test, each question has a *Flag for review* box. Flagged questions are listed at the top, so you can jump back to them, and handing in warns about any still flagged or unanswered. Once handed in, answers are locked: the server refuses changes, and the test can't be reopened.
* **Practice tests feel like a real exam** (practice and surprise tests):
  * the instructions to candidates come first;
  * a clean exam paper with no menus, and a real clock that runs even if you leave the page;
  * the rest of the portal is closed until the paper is handed in;
  * leaving the exam page is counted and shown to parents.

  When time runs out, the paper is **handed in automatically by the server**, unless the parent chooses on My children to let the child carry on with a negative timer.
* **Questions you got wrong come back.** New quizzes and homework tests include up to half missed questions, marked *Try again*, until they're answered right. Parents can switch this off per child.
* **Overlaps and clashes fixed:**
  * **Timer:** "tests never end, show a negative timer" conflicted with real exams. Exam mode now hands in when time is up (a per-child choice), while other kinds of test keep the negative timer.
  * **Duplicate quiz:** the desk's old *Quick quiz* repeated the per-topic quizzes, so it's gone.
  * **Set tests:** *Set tests* and *Surprise tests* are now one menu item with two tabs.
  * **Email codes:** *email* is no longer a second-step code choice, because the email sign-in code (version 7) already does that. Anyone using it was moved off automatically.
  * **Settings label:** the old *Send notifications to* field is now clearly an optional extra address for security alerts, since everyone's notifications go to their own email.
* **Undo fixed:** undoing *Set a test* or a deletion could leave stray questions behind, which a later test could then pick up. Undo now keeps the database's rules on, never overwrites anything newer, and leftovers from version 9 are cleaned up automatically.

---

## Version 9.0 features

* **Years and subjects on or off** (parents: Years). Switch a whole school year, a subject or single topics on or off in one press, for example when your child moves up a year. Nothing is deleted, and results stay.
* **Undo for parents' changes.** Switching on or off, deleting questions, tests or subjects, setting tests or surprise tests, giving a timetable, moving a child to a new year, changing a time limit: a yellow bar offers **Undo** for 30 minutes, and every change stays undoable on the Undo page.
* **User types (least privilege).**
  * Admins: **Administrator** or **Auditor** (read-only security, audit log and users).
  * Parents: **Parent or guardian**, or **Relative, view only** (progress and timetables of linked children, nothing else).
  * Students.

  The type is chosen whenever an account is made.
* **Admins.**
  * Several admins can share the same rights.
  * A brand-new portal starts with the default admin from FIRST_SIGN_IN.md; no default admin is added if an admin exists.
  * Each upgrade creates a temporary failsafe admin (home only, 7 days), shown at the end of the upgrade, and every admin sees a banner to delete it.
  * **God mode can rename any account**, including admins.
* **Only admins upgrade.** `upgrade_portal` (as administrator) asks for a portal admin's sign-in before changing anything, backs up, upgrades the data (add-only, verified, automatic rollback) and restarts. Every install and configuration script now refuses to run without administrator rights.
* **Help refreshed.** Every feature is covered, grouped into sections with a contents list, searchable, and written for each type of user.
* **Works across browsers and devices.** Tested in Chromium (Chrome and Edge) at Windows and Mac laptop sizes, on an Android phone and on an iPhone, for students, parents and admins. The styles were checked for Firefox and Safari: phone forms no longer make iPhones zoom in, and nothing scrolls sideways.

---

## Version 8.0 features

* **Timetables.**
  * Students have **My timetable**: what to do **right now**, how long is left, what's next, and the whole week in the printed sheet's colours, with the current block highlighted. The desk shows "right now" too.
  * Parents see the same for each of their children (Timetables > See now, and on Overview).
  * The timetable from the photo of Prangshu's printed sheet is built in and given to Prangshu automatically.
  * Students can only look.
* **Parents manage timetables** (Timetables).
  * Make a new one, empty or as a copy, add or remove blocks, rename, download as Excel, and **give a timetable to a specific child**.
  * Upload Excel, either one row per block (Day, From, To, Activity, Type) or a grid laid out like the printed sheet (From, To, Monday ... Sunday).
  * Add a **photo**; with a Claude API key the portal can read the photo into blocks for you to check first.
  * Every change is **checked for clashes and impossible times**. If anything is wrong, nothing is saved and the problems are listed.
* **Default admin.** If a portal has accounts but no admin (for example after upgrading an old version), a default admin is added. The username and password are in **FIRST_SIGN_IN.md**. It works only from the home network until its password is changed, and must be changed at the first sign-in.
* **God mode in one command.**
  * In PowerShell **as administrator**, run `.\godmode.ps1`, or right-click **godmode.bat** > Run as administrator.
  * It creates a fresh one-time username, password and secret address, switches god mode on for 20 minutes (or `-Minutes 5` to `60`), and opens it in your browser.
  * Only on the laptop, ending after 10 idle minutes, with every action logged and emailed. Details are in the private super-admin guide.
* **Starts at boot for every Windows user.** After running `start_portal.bat` once, a Windows administrator runs **install_autostart.bat** (right-click > Run as administrator) once. It:
  * moves the data to `C:\ProgramData\StudyDesk`, locked so only administrators can read it;
  * makes the program folder read-only for other users;
  * re-protects saved passwords and keys;
  * sets the portal to start at boot as a background task, whichever user signs in.

  `uninstall_autostart.ps1` undoes it and keeps the data.

### Upgrading to 8.0

Close the portal, unzip this version over the old folder, and start `start_portal.bat` (or, once installed for all users, restart the laptop). Run `run_tests.bat` first if you like: it dry-runs every feature in temporary folders.

---

## Version 7.0 features

* **Gmail needs a Google App Password.** Admin > Email and Claude has a **Use Gmail** button. Paste the 16-letter App Password from myaccount.google.com/apppasswords (2-Step Verification must be on); spaces are removed for you. Normal Gmail passwords are refused, because Google doesn't accept them.
* **Everyone has an email address and a description.** Both are required when an account is made. Existing accounts are asked for them once, at their next sign-in. Notifications go to each person's own address, and children are emailed when their marks are ready.
* **Sign in with a 5-digit code sent by email.**
  * On the sign-in page, choose **Email me a sign-in code**.
  * At home, the code alone is enough, and the authenticator app is optional (asked for if you've set it up). From the internet, the **authenticator code is also required**.
  * Codes last 10 minutes, can be requested once a minute and five times an hour. Five wrong codes cancel the code, and wrong codes count towards the lock-out and block rules.
  * After a code sign-in you can set a new password without the old one, which covers forgotten passwords.
* **Stronger password storage.** Passwords can't be decrypted because they are never encrypted: they're hashed one way with **scrypt**, after mixing in a secret **pepper** kept outside the database. A stolen database alone is useless. Older passwords are upgraded at each person's next sign-in, and backups include the pepper, so restores keep working.
* **Who can change whose password.**
  * Students: their own only.
  * Parents: their own, and their linked children's.
  * Admins: their own, plus parents' and students'.
  * God mode: anyone's.

  **Make a temporary password** shows a strong one-time password once, and the person must choose their own at the next sign-in. They're emailed that it happened, but never sent the password.
* **Least privilege.**
  * Admins look after settings and accounts but no longer edit the question bank.
  * Only **god mode** can create admins, give admin rights or change admin accounts.
  * Every page now has a declared access rule. The test suite signs in as each role, tries every page, and fails if anyone can open something they shouldn't.

---

## Version 6.0 features

* **Parents set tests for any topic.** Under **Set tests**, choose a child, then what the test covers: one topic, a whole subject (mixed topics) or every subject in the year (mixed subjects), including earlier years if revision is allowed.
  * Choose a quiz, activity test, homework test, practice test or mixed practice test. The questions, marks and timer come from the question bank.
  * Optionally choose when it **opens** (it can't be started before then) and when it's **due**.
  * Tick **Email** to tell your child: add their email address on **My children** first. Surprise tests can be emailed the same way.
* **My tests (students) and Find tests (parents).**
  * Everything is listed as **To do**, **Scheduled**, **Completed** or **Available to try**.
  * Search by status, school year, subject, topic, type, dates or words, or switch to **Questions** to search the questions themselves. Parents also see the answers; students never do.
  * Parents only ever see their own children.
* **Off-site backups (optional, admin): Admin > Off-site backups.** Each day's full backup can be copied:
  * to a **home NAS** share;
  * to your **Google Drive for desktop** folder (simplest);
  * **directly to Google Drive**, after a one-time sign-in with a code (the portal can only see files it created).

  Copies can be **encrypted with a passphrase** (keep it safe; it's needed to restore), and older copies are removed automatically. If the laptop is lost or broken, install the portal on another one and choose **Restore from a backup** on the set-up page.
* **Updates never lose data, and stay backward compatible:**
  * Everything lives in a data folder separate from the program.
  * Upgrades only add to the data, after a full backup.
  * After every upgrade the portal **counts every table**. If anything was lost, it **puts the backup back automatically** and stops with a message.
  * An older program **refuses** to open data from a newer one, so going back a version can't damage anything.
  * The test suite upgrades real saved databases from **every earlier version (1 to 5)** and checks that every record, setting, password and mark survives.

### Upgrading to 6.0

Close the portal, unzip this version over the old folder, and start `start_portal.bat`. To try the update first, run `run_tests.bat`. It dry-runs every feature in temporary folders, including the upgrade checks, and writes `tests\test-report.md`.

---

## Version 5.0 features


* **School years.** Subjects and questions belong to a year (Year 7 Chemistry, Year 8 Chemistry, and so on). Each child has a current year. When they move up, upload the new year's questions and change their year on **My children**. They can still revise earlier years if you allow it.
* **Uploads for any year.**
  * The standard template has a **Year** column, and the upload form asks which year to use for rows without one.
  * Templates on the Questions page: a blank question template (with a prompt for Claude), a template with examples, a blank evaluation template, and a download of all current questions.
* **Tests for every topic.**
  * On each subject page, every topic can make a **Quiz** (marked at once), an **Activity** test, a **Homework** test and a **Practice test**.
  * There are also mixed-topic practice tests per subject, and a **mixed-subjects** test across the whole year.
  * The portal sets every timer: about a minute per mark plus a little reading time.
* **Ready-made mixed practice tests.** Seven tests of about 40 marks each, built from the Year 7 question bank with full answers and marks: two for Biology, two for Chemistry, and three mixed-subject tests.
* **Surprise tests** (parents: Surprise tests).
  1. Choose the child, then subjects and topics, or pick individual questions. The page suggests the child's weak and untried areas and ticks the weak ones for you.
  2. The portal fixes the marks (from the question bank) and the timer. The test appears on the child's desk straight away.
  3. When it's handed in, download it for Claude and upload Claude's marked file under Results. Marks, full-mark answers and the analysis are kept for tracking.
* **A detailed audit log.** Every action is recorded with:
  * the date and time in the portal's time zone, plus UTC;
  * the IP address;
  * the **MAC address** and **device name** (for devices on the home network; MAC addresses can't be seen across the internet);
  * browser, system and device type;
  * the **laptop's name**, the port, the session and any proxy chain.

  Older log lines still verify. Admins can download the log or copy it from the logs folder.
* **Fail-safe blocking.**
  * **Addresses** are blocked for repeated wrong passwords, hacking-tool probes, request floods or forged forms.
  * **Accounts** are blocked for repeatedly trying pages they aren't allowed to see (such as another family's child) or for repeated wrong 2-step codes.
  * Blocks **stay until an admin removes them**, and **parents and admins are emailed**. A parent's "unlock" button can't lift a safety block.
* **Free ways to get sign-in codes**, which anyone can set up for themselves under **My account**:
  * **email** (free);
  * **Telegram** (free);
  * **ntfy phone notifications** (free);
  * **Textbelt** text messages (free key: one text a day);
  * paid SMS through Twilio or another gateway, including Android phone-gateway apps.

  The admin chooses which are offered (Admin > Sign-in codes). At home these codes are optional. From the internet the authenticator app is still required.
* **Time drop-downs** (parents and admins). Every IANA time zone and a list of free time servers (UK NPL servers 1 to 5, NIST, PTB, the NTP Pool, Cloudflare, Google, Microsoft, Apple), each with a custom entry. Parents see a simple page; admins also see the technical details.
* **Two levels of settings.** Students and parents see plain-language pages; admins (and god mode) see the technical settings.
* **Help.** A searchable help page for each role (admins get help for every setting), **?** tooltips across the portal, and an optional **Ask Claude** box that uses the portal's Claude key with its own daily limit (Admin > Email and Claude).

## Updating

Close the portal, unzip this version over the old folder, and start `start_portal.bat`. Your data is upgraded and backed up first. Existing subjects and children are put in **Year 7**; change a child's year on My children when they move up. Before rolling out future updates, run `run_tests.bat`: it dry-runs every feature in temporary folders and writes `tests\test-report.md`.

## Quick guides

* **Move a child to Year 8.**
  1. Questions: upload the Year 8 file, choosing "Year 8" for rows without a year.
  2. My children: set the school year to Year 8, and tick "Can revise earlier years" if you want them to keep Year 7.
* **Set a surprise test.** Surprise tests: choose the child, tick topics (weak ones are pre-ticked) or press "Show questions for the ticked topics" to pick single questions, choose a length, then press **Set the surprise test**.
* **Turn on free sign-in codes (admin).** Admin > Sign-in codes: tick Email, Telegram (paste a bot token from @BotFather), ntfy or Textbelt. Each person then picks one under My account and confirms it with a code.
* **Unblock someone (admin).** Admin > Users shows a **blocked** tag with the reason and an **Unblock** button. Admin > Firewall lists blocked addresses.

Earlier features (roles and families, god mode, the firewall, HTTPS and Let's Encrypt, time servers, backups, Excel marking with Claude) are covered in the in-portal Help, which is always up to date with your version.
