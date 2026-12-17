# Student Desk: who can do what

This guide is generated from the portal itself: the test suite signs in as every type of user, opens every page and records who gets in. If the portal changes, the tests fail until this guide is regenerated (`python tests/access_guide.py`), so it always matches the portal.

## Types of user

| User | Who they are | What they can do |
|---|---|---|
| **Student** | A child. Created by an admin (or on the set-up page) and linked to their parents. | Their own desk, tests, timetable, progress, account and help. They take tests (typing, choosing, rough work, drawing, flags, end early), see their own results and change their own password. They can't see other children, answers before marking, or any parent or admin page. |
| **Parent or guardian** | A parent or guardian. Created by an admin; linked to their own children. | Everything about their own linked children: results, marking, progress, activity, set and surprise tests (timer, practice or exam mode), timetables, years and subjects on or off, the question bank (upload, download, marks per test), timers, the portal time, Undo, and their children's passwords. Nothing about other families, and no portal settings unless the super admin gives them admin rights. |
| **Relative (view only)** | A relative with a view-only account (for example a grandparent). Created by an admin. | Sees the progress, results and timetable of the children linked to them. Can't change anything: no tests, no marking, no timetables, no question bank, no passwords. |
| **Administrator** | Portal administrator. The default admin, the set-up page or the super admin creates admins. Several admins share the same rights. | Settings (email, Claude, network, HTTPS, time, sign-in codes and senders), security, firewall, audit log, backups, off-site backups, database check, error reports, question versions, and parents' and students' accounts (create, type, rename, reset passwords). Admins don't see children's work or the question bank, and can't manage other admin accounts. Upgrading and rolling back the program also need Windows administrator rights on the laptop. |
| **Auditor** | A read-only admin. Created by the super admin. | Reads the admin dashboard, users, security, audit log, database check, versions and error reports. Can't change anything. |
| **God mode** | The super admin. Switched on from the laptop only (godmode script as Windows administrator), for a limited time, with one-time details. | Everything parents and admins can do, plus admin accounts: create, rename, reset, remove, give admin rights. Every action is logged and emailed; it ends after 10 idle minutes. |

Signed-out visitors can only open the sign-in pages (and, on a brand-new portal, the set-up page from the home network).

## What each user can do

| Operation | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|
| Take tests: type, choose options, rough work, draw, flag, hand in, end early | ✔ |  |  |  |  |  |
| See own results, progress and timetable | ✔ |  |  |  |  |  |
| Change own password, email, description, display and calendar choices, 2-step sign-in | ✔ | ✔ | ✔ | ✔ | ✔ |  |
| See children's results, progress, activity and timetable |  | ✔ | ✔ |  |  | ✔ |
| Evaluate work (spreadsheet, on screen or with Claude); close unfinished work |  | ✔ |  |  |  | ✔ |
| Set tests and surprise tests; choose timer and practice or exam mode |  | ✔ |  |  |  | ✔ |
| Children's year, goals, mode, missed questions; reset children's passwords |  | ✔ |  |  |  | ✔ |
| Timetables: make, change, upload, give to a child |  | ✔ |  |  |  | ✔ |
| Question bank: upload, download for Claude, marks per test, hide, delete |  | ✔ |  |  |  | ✔ |
| Switch years, subjects and topics on or off; Undo own changes |  | ✔ |  |  |  | ✔ |
| Default timers; portal time zone |  | ✔ |  | ✔ |  | ✔ |
| Create parents and students, choose their type, rename them, reset their passwords |  |  |  | ✔ |  | ✔ |
| Create, rename or reset admin accounts; give admin rights |  |  |  |  |  | ✔ |
| Connect own Telegram, email, ntfy app or text messages; choose which notices to get | ✔ | ✔ | ✔ | ✔ | ✔ |  |
| Lock a child's notification groups on |  | ✔ |  |  |  | ✔ |
| Settings, network, HTTPS, sign-in codes and senders, firewall, backups, off-site backups |  |  |  | ✔ |  | ✔ |
| Read audit log, security, database check, versions, error reports |  |  |  | ✔ | ✔ | ✔ |
| Switch a test back to an earlier version of its questions |  |  |  | ✔ |  | ✔ |
| Upgrade or roll back the program (laptop, Windows administrator + portal admin) |  |  |  | ✔ |  |  |
| Switch on god mode (laptop, Windows administrator) |  |  |  |  |  |  |

God mode is switched on only from the laptop, by a Windows administrator running `godmode` (see the private super-admin guide).

## Every page, and who can open it

✔ = can open it; blank = refused (the attempt is logged, and repeated attempts block the account until an admin unblocks it).

### Signing in

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| Sign in | Sign in with a password (2-step code from the internet). | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Sign in with an email code | A 5-digit code by email instead of a password. | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| 2-step sign-in | The authenticator or message code after the password. |  |  |  |  |  |  |  |
| Reset a forgotten password | A link and a 6-digit code by email from the portal's own mailbox; the same answer whether or not the account exists. | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| New activation email | For an account waiting for activation: a new link and code (earlier ones stop working). | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Help with signing in | Help for people who aren't signed in: signing in, resets, activation, the browser check and being blocked from outside. Linked from the sign-in page. | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Set-up page | Only on a brand-new portal, only from home: create the admin, a parent and a student. |  |  |  |  |  |  |  |
| Sign out | Ends the session. |  | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Home | Sends each person to their own start page. |  | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |

### Everyone's own pages

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| Notifications (bell) | Every notice, grouped into urgent, important and information. |  | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Stay signed in | Used by the 'Stay signed in' button before the idle sign-out. |  | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| Settings (gear icon) | Every setting this person may change, in one place. |  | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| My account | Name, email, description, time zone, sign-in codes. |  | ✔ | ✔ | ✔ | ✔ | ✔ |  |
| Notifications on my phone or by email | Each person's own Telegram, email, ntfy app and text messages (connect, confirm, test, switch off, disconnect) and which groups of notices they get. Parents also lock their children's groups (view-only relatives see them). |  | ✔ | ✔ | ✔ | ✔ | ✔ |  |
| 2-step sign-in set-up | Authenticator app and recovery codes. |  | ✔ | ✔ | ✔ | ✔ | ✔ |  |
| Change password | Change your own password: the current one is needed, except straight after signing in with a password someone set for you and asked you to change (forgotten it? Reset it by email). |  | ✔ | ✔ | ✔ | ✔ | ✔ |  |
| Claude API keys | A parent's own key (or one per child); admins set parents' keys. Never shared between families. |  |  | ✔ |  | ✔ |  | ✔ |
| Help | Searchable help written for each type of user; Ask Claude if switched on. |  | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |

### Student pages

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| My desk | What to do now, scheduled work, surprise tests, subjects, making tests, practising mistakes. |  | ✔ |  |  |  |  |  |
| My tests / Find tests | To do, scheduled and completed tests; parents search their children's tests and questions. |  | ✔ | ✔ | ✔ |  |  | ✔ |
| Past attempts | Every piece of work this student has handed in, with search and filters; only their own. Feedback is searched only while results are shown to students. |  | ✔ |  |  |  |  |  |
| Timetable | What to do right now and the whole week. |  | ✔ | ✔ | ✔ |  |  | ✔ |
| My progress | Simple charts, what's waiting (with filters), and what needs more work, with one-tap quizzes. |  | ✔ |  |  |  |  |  |
| Flashcards | Cards made from the child's own marked mistakes. |  | ✔ |  |  |  |  |  |
| Work list | The work behind each pie slice and number card: to do, scheduled, in progress, waiting for evaluation, marked. |  | ✔ | ✔ | ✔ |  |  | ✔ |
| Open by ID | Type a test ID (TST-...) or attempt ID (ATT-...) to open your own work, or, for parents, to go straight to evaluating it. |  | ✔ | ✔ | ✔ |  |  | ✔ |

### Parent pages

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| Overview | Each child's latest work, what they should be doing now, notices. |  |  | ✔ | ✔ |  |  | ✔ |
| Evaluate work | Download handed-in work for Claude in one Excel file, then upload the marked file back. |  |  | ✔ |  |  |  | ✔ |
| Mark one at a time | Mark answers one by one (phone friendly, swipe to skip). |  |  | ✔ |  |  |  | ✔ |
| Corrections to check | Answers a child fixed after marking: give back half the lost marks. |  |  | ✔ |  |  |  | ✔ |
| Scheduled work | Everything set for each child; change or cancel it until it's started. |  |  | ✔ | ✔ |  |  | ✔ |
| Time | How long each piece of work took: overall, active and idle, with drill-down to sections and questions. |  |  | ✔ | ✔ |  |  | ✔ |
| Open by ID | Type a test ID (TST-...) or attempt ID (ATT-...) to open your own work, or, for parents, to go straight to evaluating it. |  | ✔ | ✔ | ✔ |  |  | ✔ |
| Results | Every attempt; open one to mark it, see rough work and drawings, close unfinished work. |  |  | ✔ | ✔ |  |  | ✔ |
| Progress | Each child in a tab: where the work is, then one set of filters for strengths and gaps, marks over time, recent scores, mastery by section and a marks breakdown; topics, exam plans and more detail. |  |  | ✔ | ✔ |  |  | ✔ |
| Activity | When each child signed in and what they did. |  |  | ✔ | ✔ |  |  | ✔ |
| My children | Year, goals, practice or exam mode, missed questions coming back, passwords (typed, or random and never shown). |  |  | ✔ | ✔ |  |  | ✔ |
| Set tests | Build a test for a child: kind, timer, practice or exam mode, opening and due dates. |  |  | ✔ |  |  |  | ✔ |
| Test preview | Questions, marks and minutes of the test being chosen on Set a test. |  |  | ✔ |  |  |  | ✔ |
| Surprise test | Pick topics or questions and a length (10, 20, 40, 60 marks or Custom); a summary shows exactly the test before it is set. |  |  | ✔ |  |  |  | ✔ |
| Surprise test summary | The questions, marks, timer and subjects of the surprise test being chosen (step 4), for the parent's own children. |  |  | ✔ |  |  |  | ✔ |
| Timers | Default timer for each kind of test. |  |  | ✔ |  |  |  | ✔ |
| Upload marks | Upload the marking spreadsheet (checked by the integrity guard). |  |  | ✔ |  |  |  | ✔ |
| Timetables | Make, copy, upload or photograph timetables and give them to a child. |  |  | ✔ |  |  |  | ✔ |
| My recent changes | Undo any change you made. |  |  | ✔ |  |  |  | ✔ |

### Question bank

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| Questions | Every test, preview, marks per test, hide or show, delete, upload, download. |  |  | ✔ |  |  |  | ✔ |
| Search questions | Find any question in the question bank by year, subject, topic, section, type of work, question type, marks, pictures or words, and edit it. |  |  | ✔ |  |  |  | ✔ |
| Years | Switch a year, subject or topic on or off. |  |  | ✔ |  |  |  | ✔ |
| Download questions | Every question, answer, mark and ID, with a sheet that briefs Claude. |  |  | ✔ |  |  |  | ✔ |
| Column guide | Upload template with every column explained and an example row. |  |  | ✔ |  |  |  | ✔ |
| New-subject template | Empty template with a prompt for Claude. |  |  | ✔ |  |  |  | ✔ |
| Blank marking sheet | Empty marking spreadsheet. |  |  | ✔ |  |  |  | ✔ |

### Administration

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| Admin dashboard | Status, notices, links to every admin page. |  |  |  |  | ✔ | ✔ | ✔ |
| Users | Accounts, user types, links, passwords (typed, or random and never shown), renames (read-only for auditors). |  |  |  |  | ✔ | ✔ | ✔ |
| General settings | The portal's name, the colour scheme for everyone, the 'How sure are you?' choices students see, notes about students, and the admin's own display and calendar settings. |  |  |  |  | ✔ |  | ✔ |
| Shared email and Claude | Mail server (Gmail App Password) and the Claude key. The portal name is in General settings. |  |  |  |  | ✔ |  | ✔ |
| Network | Address, home HTTP and HTTPS ports, the home network range, internet access (Cloudflare Tunnel or direct), the internet ports and what happens to plain HTTP from the internet. |  |  |  |  | ✔ |  | ✔ |
| HTTPS certificates | The home certificate from the portal's own certificate authority, the internet certificate (Let's Encrypt or uploaded), renewal, undo and recent certificate events. |  |  |  |  | ✔ |  | ✔ |
| Download the home CA certificate | The portal's certificate authority's public certificate, to install on the family's devices (never its key). Admins only. |  |  |  |  | ✔ |  | ✔ |
| Time | Time zone and time servers (parents may change these too). |  |  | ✔ |  | ✔ |  | ✔ |
| Sign-in codes and senders | The four shared senders (Telegram bot, shared mailbox, ntfy server, Textbelt key) with health checks; which ways people can connect; which ways can carry sign-in codes. |  |  |  |  | ✔ |  | ✔ |
| Security | Sessions, lockouts, blocked accounts, how long logs are kept (read-only for auditors). |  |  |  |  | ✔ | ✔ | ✔ |
| Security feed | Every automatic and manual security action; mark rows reviewed or as a false positive (read-only for auditors). |  |  |  |  | ✔ | ✔ | ✔ |
| Under attack | Live numbers, strict and maintenance mode, the browser check, rate limits, detectors, signing everyone out and blocks (read-only for auditors). |  |  |  |  | ✔ | ✔ | ✔ |
| Recovery | The recovery checklist after an attack, rotating the session key and the incident timeline (read-only for auditors). |  |  |  |  | ✔ | ✔ | ✔ |
| Firewall | Allow and block lists, traps, study hours, and where new accounts can be used. |  |  |  |  | ✔ |  | ✔ |
| Firewall script | Windows Firewall rules as a script. |  |  |  |  | ✔ |  | ✔ |
| Windows firewall help | Rules for Windows Firewall. |  |  |  |  | ✔ |  | ✔ |
| Audit log | Every action, tamper-evident; kept 182 days by default. |  |  |  |  | ✔ | ✔ | ✔ |
| Audit log download | The log as a file. |  |  |  |  | ✔ | ✔ | ✔ |
| Backups | Make, download, restore and delete backups. |  |  |  |  | ✔ |  | ✔ |
| Off-site backups | Copies to Box, SFTP/FTP, a NAS, Google Drive or OneDrive; each destination's own result. |  |  |  |  | ✔ |  | ✔ |
| Database check | Every link, ID and total checked. |  |  |  |  | ✔ | ✔ | ✔ |
| Versions | Program versions saved for rollback; switch a test between versions of its questions. |  |  |  |  | ✔ | ✔ | ✔ |
| Error log | Every error anyone saw and every background failure: time, code, message shown, technical error (sortable, searchable). |  |  |  |  | ✔ | ✔ | ✔ |
| Error log download | The filtered error log as CSV. |  |  |  |  | ✔ | ✔ | ✔ |
| Health | Backups, off-site, restore test, disk, certificate, time, email, errors, database: green, amber or red. |  |  |  |  | ✔ | ✔ | ✔ |

### No longer offered (38.0)

| Page | What it's for | Signed out | Student | Parent or guardian | Relative (view only) | Administrator | Auditor | God mode |
|---|---|---|---|---|---|---|---|---|
| Paid SMS (no longer offered) | 38.0: hidden from everyone (404); text messages go through Textbelt (Sign-in codes and senders). Saved settings are kept. |  |  |  |  |  |  |  |
| My email account (no longer offered) | 38.0: personal mailboxes are hidden from everyone (404); every email goes through the portal's shared mailbox. Mailboxes saved before are kept, unused. |  |  |  |  |  |  |  |

## Protections that apply to everyone

* **Least privilege:** each account gets the lowest type that's enough; parents see only their linked children; admins see no children's work; auditors and relatives can't change anything.
* **Sign-in:** strong passwords stored as peppered one-way hashes; lockout after repeated failures; 2-step sign-in required from the internet; email sign-in codes; temporary admins work only from home.
* **Every request:** CSRF tokens on every form, security headers (content security policy, no framing, no sniffing), session cookies that scripts can't read, redirects only within the portal.
* **Fail-safe:** refused attempts are logged; repeated ones block the account or address until an admin unblocks it; admins are alerted.
* **Data:** uploads run inside the integrity guard (nothing lost, past tests unchanged, otherwise rolled back); every parent change can be undone; database rules refuse broken links; spreadsheet downloads never contain live formulas from typed text; backups daily, before changes and before upgrades; program versions kept for rollback.
