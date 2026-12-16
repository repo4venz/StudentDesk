# Student Desk test report

Run on Wednesday 16 December 2026 at 10:57, Python 3.14.10, without the live launcher dry run.

**1113 of 1120 checks passed** in 1398 seconds. See the failures below.

Internet services are replaced by local stand-ins that behave the same way: a time server, Let's Encrypt with DuckDNS, a mail server and an SMS gateway.
Any name lookup or connection to something other than this laptop is refused, as if offline. Refused: `192.168.1.1`, `unreachable.invalid`, `api.ipify.org`.


## A. Set-up and roles

| Result | Check |
|---|---|
| Pass | Weak passwords are refused at set-up |
| Pass | Set-up creates admin, parent and student, linked, and loads the question banks |
| Pass | Ready-made mixed practice tests cover every subject and many topics |
| Pass | Admin signs in to the admin dashboard |
| Pass | Parent signs in to their child's overview |
| Pass | Student signs in to their desk |
| Pass | Admin can't see children's results or progress |
| Pass | Parent can't open admin pages |
| Pass | Fail-safe: repeatedly trying forbidden pages blocks the account |
| Pass | ...and parents and admins are emailed about it |
| Pass | Only an admin can unblock it |
| Pass | Student can't open parent or admin pages |
| Pass | Wrong password is refused |

## B. Student work: timers, autosave, hand-in, summary, quizzes

| Result | Check |
|---|---|
| Pass | Exam bar with timer and progress is shown |
| Pass | No answer or mark scheme appears on the answering page |
| Pass | Picture file names can't give answers away |
| Pass | Autosave works |
| Pass | Hand-in after the time limit is accepted and overtime recorded |
| Pass | Summary shows time taken, overtime and the slowest question |
| Pass | Quick quiz is marked straight away |

## C. Evaluating with Claude

| Result | Check |
|---|---|
| Pass | Parent downloads the answers as Excel (with a Details sheet of test and attempt IDs) |
| Pass | Claude's completed file marks the attempt |
| Pass | Student sees marks, feedback and model answers (lost marks: 'Fix it' first, then the answer) |
| Pass | Live Claude API marking works; marks never exceed the maximum |

## D. Content: Claude-made uploads, templates, deletions

| Result | Check |
|---|---|
| Pass | Upload shows a preview first, with the new subject flagged |
| Pass | Import creates the new subject |
| Pass | Script in question text is shown as text, not run |
| Pass | Blank template for Claude includes the prompt |
| Pass | Deleting questions recalculates past results |
| Pass | Deleting an assessment works, with a backup first |

## E. Data safety: upgrades, backups, restore

| Result | Check |
|---|---|
| Pass | A version-1 database upgrades to the latest version |
| Pass | Every record survives the upgrade |
| Pass | The existing parent keeps admin rights and sees every child |
| Pass | A backup is taken before the upgrade and old secrets get encrypted |
| Pass | Restoring a backup brings back deleted work |

## F. Secrets and email

| Result | Check |
|---|---|
| Pass | Email sends without encryption |
| Pass | Email sends with STARTTLS |
| Pass | An untrusted mail-server certificate is refused when checking is on |
| Pass | The API key is stored encrypted and never shown |

## G. Network, portal name and host checks

| Result | Check |
|---|---|
| Pass | Ports below 1024 are refused |
| Pass | Admin can change the port |
| Pass | Invalid portal names are refused |
| Pass | Portal name is saved and used for links |
| Pass | The portal answers to its name and the laptop's computer name |
| Pass | Unknown host names are refused (DNS rebinding) |
| Pass | Self-signed certificate includes the portal name |
| Pass | Windows Firewall rule file is generated |

## H. Several parents, linked children and privacy

| Result | Check |
|---|---|
| Pass | Admin creates parents and students and links them |
| Pass | A new parent can't sign in before activating the account (version 36: the portal's email works) |
| Pass | ...and activates it with the emailed link and code, choosing their own password |
| Pass | Parents can change their own password |
| Pass | Both parents see their shared child |
| Pass | Another family's parent sees only their own child |
| Pass | ...can't switch to an unlinked child |
| Pass | ...can't open, download or mark an unlinked child's attempt |
| Pass | ...gets nothing from a bulk download of it |
| Pass | ...can't upload marks for it |
| Pass | ...doesn't see its activity or notifications |
| Pass | An unlinked child is visible to no parent |
| Pass | Parents can't create or delete accounts |
| Pass | Parents scheduled work only for their own children |
| Pass | Scheduled work appears on the child's desk |
| Pass | Scheduled work is marked done after hand-in |
| Pass | Weekly goals are tracked |
| Pass | Changing goals for an unlinked child is refused |
| Pass | Notifications reach only that child's parents |
| Pass | Admin resetting a password signs the student out |
| Pass | Admins can't switch off or change admin accounts, even their own (god mode only) |
| Pass | A switched-off account can't sign in |

## I. Security: attacks and protections

| Result | Check |
|---|---|
| Pass | Five failed sign-ins from one address block it |
| Pass | The block stays until an admin removes it |
| Pass | Admins see the security alert in the portal; parents get it by email, not among their children's notices |
| Pass | Ten wrong passwords from different addresses lock the account |
| Pass | The laptop itself can still sign in a locked account |
| Pass | Hacking-tool probes are blocked |
| Pass | Request floods are slowed down (429) |
| Pass | Forms without the security token are rejected |
| Pass | Security headers are sent |
| Pass | Pictures and backups can't be reached with path tricks |
| Pass | Home-network-only mode blocks internet addresses but lets home devices in |
| Pass | You can't block your own address |
| Pass | Students are kept out outside study hours |
| Pass | Idle sessions are signed out |
| Pass | 'Sign out every other device' works |

## J. 2-step sign-in rules

| Result | Check |
|---|---|
| Pass | From the internet, parent without an authenticator app is refused |
| Pass | From the internet, admin without an authenticator app is refused |
| Pass | From the internet, student without an authenticator app is refused |
| Pass | At home, 2-step sign-in is optional |
| Pass | Authenticator app can be set up, with recovery codes |
| Pass | From the internet, the app code is then asked for |
| Pass | A wrong code is refused |
| Pass | The right code signs in from the internet |
| Pass | 2-step sign-in can't be turned off from the internet |
| Pass | Version 36: at home the app code isn't asked by default |
| Pass | A recovery code works once |
| Pass | ...and not twice |
| Pass | A parent confirms their mobile number with a texted code |
| Pass | Version 36: at home, no texted code is asked by default |
| Pass | An admin can choose 'Ask at home too' for one person |
| Pass | With that choice, a texted code is sent at sign-in at home |
| Pass | A wrong texted code is refused |
| Pass | The texted code signs in |
| Pass | A texted code is never enough from the internet |
| Pass | Students can use an authenticator app too |

## K. Audit log

| Result | Check |
|---|---|
| Pass | Requests, sign-ins, firewall events and settings changes are logged |
| Pass | Refused attempts to see another family's child are logged |
| Pass | Only admins can open the audit log |
| Pass | Logs download as a ZIP with an integrity report |
| Pass | Logs download as CSV |
| Pass | Editing a log line is detected |

## L. God mode and account recovery

| Result | Check |
|---|---|
| Pass | Recovery page doesn't exist until switched on |
| Pass | ...and never from other devices |
| Pass | The god-mode account is invisible |
| Pass | Wrong recovery password is refused |
| Pass | The console lists every account, including admins and students |
| Pass | God mode recovers the admin account |
| Pass | ...and any student account |
| Pass | ...and can lift a safety block |
| Pass | God mode opens the whole portal |
| Pass | ...sees every child, including unlinked ones |
| Pass | ...and every admin page |
| Pass | God mode ends when recovery is switched off |
| Pass | God-mode actions are in the audit log |
| Pass | manage.py status lists every role |
| Pass | The help text doesn't mention recovery |

## M. Time: national time servers and time zones

| Result | Check |
|---|---|
| Pass | The clock is checked against the time servers |
| Pass | A server that doesn't answer is reported, others still used |
| Pass | The portal's time is corrected by the measured offset |
| Pass | Several time zones are shown |
| Pass | Unknown time zones are refused |
| Pass | Parents can open time settings; students can't |
| Pass | Each person can see times in their own time zone |
| Pass | The correction can be switched off |

## N. Free HTTPS certificates (Let's Encrypt, tested against a local stand-in)

| Result | Check |
|---|---|
| Pass | Local names can't get public certificates |
| Pass | A certificate is issued using the DuckDNS check |
| Pass | Every request to Let's Encrypt is properly signed |
| Pass | A certificate is issued using the web (port 80) check |
| Pass | The certificate has about 90 days left |
| Pass | The portal itself answers Let's Encrypt's check |
| Pass | A failure is reported clearly |
| Pass | Only admins can request certificates |

## P. School years

| Result | Check |
|---|---|
| Pass | Upload preview shows the year of each row |
| Pass | Year 8 Chemistry is a separate subject from Year 7 Chemistry |
| Pass | A Year 7 student doesn't see Year 8 subjects |
| Pass | Moving the child up to Year 8 shows Year 8 subjects, with Year 7 for revision |
| Pass | Revision of earlier years can be switched off |
| Pass | Downloads include the Year column |
| Pass | A blank evaluation template can be downloaded |

## Q. Tests for every topic, and mixed tests

| Result | Check |
|---|---|
| Pass | Each topic offers Quiz, Activity, Homework and Practice test |
| Pass | Quiz, activity and practice tests are made for the topic |
| Pass | Topic tests use only that topic's questions (its own, or quiz questions on that topic) |
| Pass | A topic quiz is multiple choice and marked at once |
| Pass | Activity and homework tests use activity and homework questions |
| Pass | The portal sets the timer from the parent's defaults (quizzes 15 minutes, homework and activities 30, tests by the marks) |
| Pass | A mixed practice test covers several topics |
| Pass | A mixed-subjects test draws on every subject of the year |
| Pass | Another child can't start someone else's test |

## R. Surprise tests

| Result | Check |
|---|---|
| Pass | The parent is shown the child's weak areas |
| Pass | ...with the weak topic already ticked |
| Pass | A surprise test is made from the chosen topics |
| Pass | Marks come from the portal, not the parent |
| Pass | The portal sets the timer |
| Pass | A parent can pick individual questions |
| Pass | A surprise test can mix subjects |
| Pass | It appears on the child's desk |
| Pass | Another family's parent can't set one for this child |
| Pass | The child starts it with the portal's timer |
| Pass | Claude's marks, model answers and analysis are uploaded and tracked |
| Pass | The surprise-test list shows the score |

## S. Audit log details

| Result | Check |
|---|---|
| Pass | Entries record the device's MAC address on the home network |
| Pass | ...the laptop's name, the time zone and UTC time |
| Pass | ...the browser and system |
| Pass | Internet visitors are marked as not on the home network |
| Pass | CSV downloads include MAC, device, laptop name and zone |
| Pass | Only admins can download the logs |

## T. Fail-safe blocks and alerts

| Result | Check |
|---|---|
| Pass | Attacks are blocked until an admin removes the block |
| Pass | Parents and admins are emailed |
| Pass | Parents can't remove blocks |
| Pass | Admins can |
| Pass | A student probing admin pages is blocked |
| Pass | A parent's 'unlock' doesn't lift a safety block |
| Pass | An admin unblocks the account |

## U. Free ways to send sign-in codes

| Result | Check |
|---|---|
| Pass | The admin switches on free code services |
| Pass | A student sets up codes by Telegram |
| Pass | At home, the code arrives by Telegram and signs in |
| Pass | ntfy gets a long private topic made by the portal |
| Pass | Textbelt sends with the free key |
| Pass | Email isn't offered as a second step (email sign-in codes do that job) |
| Pass | Wrong formats are refused |
| Pass | From the internet a message code is never enough |

## V. Time settings for parents and admins

| Result | Check |
|---|---|
| Pass | Parents get a simple time page with drop-downs |
| Pass | Admins also see the technical details |
| Pass | Custom entries work alongside the lists |
| Pass | Every IANA time zone is offered |
| Pass | An unknown custom zone is refused |

## W. Help, tooltips and Ask Claude

| Result | Check |
|---|---|
| Pass | Help is searchable |
| Pass | Students see student help, not admin settings |
| Pass | Admins see help for every setting |
| Pass | Tooltips link to help across the portal |
| Pass | Ask Claude is off until the admin turns it on |
| Pass | Ask Claude answers from the help |
| Pass | Ask Claude has a daily limit |

## X. Parents set tests for any topic

| Result | Check |
|---|---|
| Pass | A parent can add their child's email |
| Pass | A parent can set a quiz, activity, homework and practice test for a topic, and mixed tests |
| Pass | Tests set by a parent use the portal's marks and the default timer for their kind |
| Pass | Mixed tests cover a whole subject or every subject |
| Pass | Parents can set tests from an earlier year when revision is allowed |
| Pass | A test can be scheduled to open later |
| Pass | ...and can't be started before it opens |
| Pass | The child is emailed about the test |
| Pass | Once open, the child can start it |
| Pass | Surprise tests can be emailed too |
| Pass | Another family's parent can't set tests for this child |
| Pass | Students can't set tests |

## Y. Finding tests and questions

| Result | Check |
|---|---|
| Pass | My tests shows to do, scheduled, completed and available |
| Pass | Filter by status |
| Pass | Filter by subject |
| Pass | Filter by type |
| Pass | Filter by topic (including tests built from it) |
| Pass | Filter by dates |
| Pass | Filter by school year |
| Pass | Search by words |
| Pass | Question search works for students and parents |
| Pass | Students never see answers in search; parents do |
| Pass | Parents find their child's tests |
| Pass | ...but not another family's |
| Pass | Searches are recorded in the audit log |

## Z. Off-site backups (optional)

| Result | Check |
|---|---|
| Pass | Short passphrases are refused |
| Pass | ...and so is a passphrase that isn't typed the same twice |
| Pass | The daily schedule knows a backup is due |
| Pass | Backups are copied to the NAS folder, encrypted |
| Pass | Old copies beyond the number to keep are removed |
| Pass | ...and the next daily run waits until tomorrow |
| Pass | An unreachable NAS is reported to the admin, in plain words in the NAS section, with the details in an error report |
| Pass | Google sign-in shows a code to approve on another device |
| Pass | Until approved, it waits |
| Pass | After approval, Google Drive is signed in and switched on |
| Pass | Backups are uploaded to a Google Drive folder, encrypted |
| Pass | Old Drive copies are removed too |
| Pass | An encrypted backup won't restore with the wrong passphrase |
| Pass | A brand-new install offers restore on the set-up page |
| Pass | Disaster recovery: a new laptop gets all accounts, questions and progress back |
| Pass | ...and people can sign in as before |
| Pass | Restore on the set-up page is refused once the portal is set up |

## AA. Backward compatibility: upgrading every earlier version

| Result | Check |
|---|---|
| Pass | Version 1 data upgrades to version 23 with nothing lost |
| Pass | Version 1 settings are kept |
| Pass | Version 1 passwords still work |
| Pass | Version 1 password hashes are upgraded to peppered scrypt at sign-in |
| Pass | Version 1 marks and answers are still there |
| Pass | Version 2 data upgrades to version 23 with nothing lost |
| Pass | Version 2 settings are kept |
| Pass | Version 2 passwords still work |
| Pass | Version 2 password hashes are upgraded to peppered scrypt at sign-in |
| Pass | Version 2 marks and answers are still there |
| Pass | Version 3 data upgrades to version 23 with nothing lost |
| Pass | Version 3 settings are kept |
| Pass | Version 3 passwords still work |
| Pass | Version 3 password hashes are upgraded to peppered scrypt at sign-in |
| Pass | Version 3 marks and answers are still there |
| Pass | Version 4 data upgrades to version 23 with nothing lost |
| Pass | Version 4 settings are kept |
| Pass | Version 4 passwords still work |
| Pass | Version 4 password hashes are upgraded to peppered scrypt at sign-in |
| Pass | Version 4 marks and answers are still there |
| Pass | Version 5 data upgrades to version 23 with nothing lost |
| Pass | Version 5 settings are kept |
| Pass | Version 5 passwords still work |
| Pass | Version 5 password hashes are upgraded to peppered scrypt at sign-in |
| Pass | Version 5 marks and answers are still there |
| Pass | An older program refuses data from a newer version (nothing is changed) |
| Pass | An upgrade that would lose data is undone automatically |
| Pass | ...and the normal upgrade still works afterwards |

## BB. Password storage

| Result | Check |
|---|---|
| Pass | Every password is stored as a peppered one-way scrypt hash |
| Pass | No password appears anywhere in the database |
| Pass | The pepper is kept outside the database, in the data folder |
| Pass | Backups include the pepper, so restores keep passwords working |
| Pass | An old-style hash still signs in, and is upgraded straight away |
| Pass | A stolen copy of the database can't be used to check passwords without the pepper file |

## CC. Signing in with a code sent by email

| Result | Check |
|---|---|
| Pass | The sign-in page offers an email code |
| Pass | Unknown accounts get the same message, and no email (nothing is given away) |
| Pass | A 5-digit code is emailed to the account's own address |
| Pass | Codes can't be requested again within a minute |
| Pass | At home, the email code alone signs in (2-step optional) |
| Pass | Version 36: even after a code sign-in, changing the password needs the current one |
| Pass | ...and a forgotten password is replaced with the emailed reset link and code, without the old one |
| Pass | Five wrong codes cancel the code |
| Pass | Wrong codes are recorded like wrong passwords |
| Pass | From the internet, an email code without an authenticator app is refused |
| Pass | From the internet, the email code is followed by the authenticator code |
| Pass | ...and both together sign in |
| Pass | Blocked accounts get no code |

## DD. Who can change whose password

| Result | Check |
|---|---|
| Pass | A student can change their own password |
| Pass | ...but nobody else's |
| Pass | A parent can give their child a random password that nobody sees, not even the parent |
| Pass | ...the child is emailed a link and a one-time code, never a password |
| Pass | ...and chooses their own with them, without the old one; the link then stops working |
| Pass | A parent can't reset another family's child |
| Pass | Parents can't reset adults' passwords |
| Pass | An admin can reset a parent's password (a random one, never shown) |
| Pass | ...and the parent is emailed a link and code to choose their own (never the password itself) |
| Pass | An admin can set a student's password |
| Pass | Admins can't create admin accounts |
| Pass | Admins can't reset an admin's password |
| Pass | Admins can't give admin rights |
| Pass | God mode can create admins |
| Pass | God mode can reset an admin's password |

## EE. Email addresses, descriptions and Gmail

| Result | Check |
|---|---|
| Pass | New accounts need an email address |
| Pass | ...and a description |
| Pass | Accounts without an email or description are asked for them at sign-in |
| Pass | ...and can't go anywhere else until they add them |
| Pass | Students can add their own email and description |
| Pass | 'Use Gmail' fills in Gmail's server settings |
| Pass | A normal Gmail password is refused (Gmail needs an App Password) |
| Pass | A Google App Password is accepted, with its spaces removed |
| Pass | Children are emailed at their own address when marks are ready |

## FF. Least privilege: every page, every role

| Result | Check |
|---|---|
| Pass | Every page has a declared access rule |
| Pass | A student can open exactly the pages a student needs, and nothing else |
| Pass | A parent can open exactly the pages a parent needs, and nothing else |
| Pass | A admin can open exactly the pages a admin needs, and nothing else |
| Pass | Signed-out visitors can open nothing but the sign-in pages |

## GG. Timetables

| Result | Check |
|---|---|
| Pass | The timetable from the photo is built in, with the photo |
| Pass | ...and given to Prangshu automatically |
| Pass | The student sees what to do now and next, by day and time |
| Pass | At study time there's a link to the tests |
| Pass | The full week is shown with the current block highlighted |
| Pass | The desk shows 'right now' too |
| Pass | A parent sees what their child should do now |
| Pass | Another family's parent can't see this child's timetable |
| Pass | Students can't change or set timetables |
| Pass | Admins can't see children's timetables |
| Pass | The built-in timetable can't be changed (copy it instead) |
| Pass | A parent can copy a timetable |
| Pass | A clashing block is refused, with the clash explained |
| Pass | A block that ends before it starts is refused |
| Pass | A valid block is added on the chosen days |
| Pass | A timetable downloads as Excel and uploads again unchanged |
| Pass | A grid laid out like the printed sheet is understood, joining repeated half-hours |
| Pass | An Excel file with a clash or an unknown day is refused, nothing saved |
| Pass | A photo can be added to a timetable |
| Pass | Files that aren't pictures are refused |
| Pass | With a Claude key, the photo is read into a timetable to check first |
| Pass | ...and used once the parent accepts it |
| Pass | A parent gives a timetable to a specific child |
| Pass | ...but not to another family's child |
| Pass | Another family can't open this family's timetables |

## HH. Default admin

| Result | Check |
|---|---|
| Pass | A portal without an admin gets the default admin |
| Pass | The default password is in the first sign-in guide |
| Pass | The default admin can't sign in from the internet |
| Pass | At home it signs in and must change the password first |
| Pass | After the change it's an ordinary admin, and the default password no longer works |
| Pass | Portals that already have an admin get no default admin |

## II. God mode from the laptop's command line

| Result | Check |
|---|---|
| **FAIL** | One command makes a fresh username, password and address, for a set time (god-mode needs PowerShell opened as administrator) (This command changes the portal: run it in PowerShell or CMD opened as administrator (right-click > Run as administrator).) |
| Pass | godmode.ps1 and godmode.bat refuse to run without administrator rights |

## JJ. Starting at boot for every Windows user

| Result | Check |
|---|---|
| Pass | Once installed, every Windows account uses the shared data folder |
| **FAIL** | Saved secrets are re-protected for the background task and still readable |
| Pass | In shared mode, new secrets use the folder-protected key, not one user's Windows protection |
| Pass | The installer needs administrator rights and starts the portal at boot as SYSTEM |
| Pass | ...locks the data to Administrators and SYSTEM, and the program against changes by other users |
| Pass | ...moves the data, marks it machine-wide and re-protects secrets |
| Pass | An uninstaller removes the start-up task and keeps the data |

## KK. Years, subjects and topics on or off, with Undo

| Result | Check |
|---|---|
| Pass | A parent can switch a whole subject off |
| Pass | ...the Undo bar offers to put it back |
| Pass | ...and children no longer see it |
| Pass | Undo brings the subject back |
| Pass | A single topic can be switched off, leaving the rest |
| Pass | A whole year can be switched off in one go (when the child moves up); tests in use stay until they're evaluated |
| Pass | ...children see none of that year's subjects to choose from |
| Pass | ...but their results are kept |
| Pass | Undo puts back exactly what was there (a test hidden before stays hidden) |
| Pass | Single test hide or show can be undone too |
| Pass | Deleted questions come back with the answers and scores |
| Pass | A deleted test comes back with its attempts and answers |
| Pass | A deleted subject comes back with all its questions |
| Pass | Moving a child to another year can be undone |
| Pass | Setting a test can be undone |
| Pass | Nobody else can undo your changes |
| Pass | The Undo page lists every change |
| Pass | Undo leaves nothing behind (no stray questions, attempts or answers) |
| Pass | Students can't switch things off or undo |

## LL. Help for every feature

| Result | Check |
|---|---|
| Pass | Help has a contents list grouped into sections |
| Pass | New features are covered |
| Pass | Each person sees help written for them |
| Pass | Help is searchable for every topic |
| Pass | Every help topic belongs to a section |

## MM. Installation and configuration scripts need administrator rights

| Result | Check |
|---|---|
| Pass | Every PowerShell script refuses to run without administrator rights |
| Pass | Every CMD script refuses to run without administrator rights |
| Pass | Installation, upgrade and autostart come in both PowerShell and CMD form |
| Pass | The installation guide explains administrator mode for every script |
| Pass | manage.py treats every command that changes the portal as administrator-only |

## NN. Default admin on a new portal, failsafe admin on upgrades

| Result | Check |
|---|---|
| Pass | A brand-new portal starts with the default admin |
| Pass | ...and the sign-in page also offers the set-up page |
| Pass | The set-up page isn't offered to devices outside the home |
| Pass | The default admin signs in at home and must add details and change the password |
| Pass | Using the set-up page replaces the default admin |
| Pass | A portal that has an admin gets no extra admin |
| Pass | An upgrade adds a temporary failsafe admin, valid for 7 days |
| Pass | ...its details are saved for the end of the upgrade |
| Pass | ...no default admin is added because an admin already exists |
| Pass | The failsafe admin works at home but not from the internet |
| Pass | Existing admins see a banner asking them to delete it |
| Pass | An admin can delete it in one press, and the banner goes |
| Pass | After 7 days it stops working |
| Pass | ...and is switched off at the next start |

## OO. User types and least privilege

| Result | Check |
|---|---|
| Pass | Accounts are made with a type |
| Pass | A view-only relative sees the child's progress and timetable |
| Pass | ...but can't set tests, surprise tests or timetables, or upload marks |
| Pass | ...or change anything at all |
| Pass | God mode created the auditor account |
| Pass | An auditor can read the audit log, security and users |
| Pass | ...but can't change settings, the firewall or accounts |
| Pass | A type that doesn't fit the role is refused |

## PP. Only a portal admin can upgrade

| Result | Check |
|---|---|
| Pass | A wrong password can't upgrade |
| Pass | An auditor can't upgrade |
| Pass | A parent can't upgrade |
| Pass | An admin can |
| Pass | Version 3: a non-admin's upgrade is refused before anything changes |
| **FAIL** | Version 3: an admin's upgrade keeps every record and shows the failsafe admin (This command changes the portal: run it in PowerShell or CMD opened as administrator (right-click > Run as administrator).
) |
| Pass | Version 4: a non-admin's upgrade is refused before anything changes |
| **FAIL** | Version 4: an admin's upgrade keeps every record and shows the failsafe admin (This command changes the portal: run it in PowerShell or CMD opened as administrator (right-click > Run as administrator).
) |

## QQ. God mode renames accounts; several admins share the same rights

| Result | Check |
|---|---|
| Pass | Still in god mode |
| Pass | God mode can change an admin's username |
| Pass | Several admins have exactly the same rights |
| Pass | Ordinary admins can't rename admin accounts |
| Pass | Admins can rename parents and students |
| Pass | Usernames stay unique |

## SS. Edge, Chrome, Firefox and Safari: laptops, Android and iPhone

| Result | Check |
|---|---|
| Pass | chromium on Windows laptop: every page renders without sideways scrolling or script errors |
| Pass | chromium on Mac laptop: every page renders without sideways scrolling or script errors |
| Pass | chromium on Android phone: every page renders without sideways scrolling or script errors |
| Pass | chromium on iPhone: every page renders without sideways scrolling or script errors |
| Pass | firefox on Windows laptop: every page renders without sideways scrolling or script errors |
| Pass | firefox on Mac laptop: every page renders without sideways scrolling or script errors |
| Pass | firefox on Android phone: every page renders without sideways scrolling or script errors |
| Pass | firefox on iPhone: every page renders without sideways scrolling or script errors |
| Pass | Engines available in this test run |

## TT. Flagging questions, and locking after hand-in

| Result | Check |
|---|---|
| Pass | Every question has a 'Flag for review' box, with a list at the top |
| Pass | Flags are saved as you go |
| Pass | ...and still there when you come back to the question |
| Pass | Flags can be taken off again |
| Pass | After hand-in, answers can't be changed |
| Pass | ...and the test can't be reopened |

## UU. Practice mode by default, exam mode when the parent chooses

| Result | Check |
|---|---|
| Pass | Practice tests start in relaxed practice mode by default |
| Pass | ...the timer is visible and nothing else is locked |
| Pass | ...going over the time doesn't hand it in: the timer counts into minus |
| Pass | A parent can move the child's own tests to exam mode |
| Pass | Exam mode starts with the instructions to candidates |
| Pass | The exam runs on a clean paper with the real clock and automatic hand-in |
| Pass | The rest of the portal is closed until it's handed in |
| Pass | Leaving the exam page is recorded and shown to the parent |
| Pass | When time is up the paper is handed in by the server, and late answers aren't saved |
| Pass | ...and the portal opens up again |
| Pass | Quizzes, activities and homework run in practice mode unless chosen |

## VV. Questions you got wrong come back

| Result | Check |
|---|---|
| Pass | The quiz is marked and the wrong answers are remembered |
| Pass | The next quiz brings back questions that were wrong, up to half of a quiz (5 of 10) |
| Pass | ...marked 'Try again' |
| Pass | Once answered right, a question stops being marked 'Try again' |
| Pass | Homework tests bring back missed homework questions too |
| Pass | A parent can switch this off |

## WW. Overlapping features tidied up

| Result | Check |
|---|---|
| Pass | One way to make quizzes: the old 'Quick quiz' is gone from the desk |
| Pass | Set tests and Surprise tests are one menu item with two tabs |
| Pass | Email is no longer a second-step choice (email sign-in codes do that) |
| Pass | The old notification address is clearly an extra alert address |
| Pass | Upgrading moves anyone using email second-step codes off it |
| Pass | Help explains flags, the two modes and questions coming back |
| Pass | Help no longer offers email as a second-step channel |

## XX. The parent chooses practice or exam mode for each test

| Result | Check |
|---|---|
| Pass | Setting a test offers practice mode (chosen by default) or exam mode |
| Pass | A quiz set in exam mode runs that way |
| Pass | A homework set in practice (default) mode runs that way |
| Pass | A activity set in exam mode runs that way |
| Pass | A surprise test can be set in exam mode |
| Pass | ...and is in practice mode unless the parent picks exam mode |
| Pass | The child's own setting is gone from the screen where it clashed ('hand in when time runs out') |

## YY. Typing, choosing, rough work and drawing

| Result | Check |
|---|---|
| Pass | Written questions have an answer box, a rough work box and a drawing pad |
| Pass | Typed answers, rough work and drawings are all saved as you go |
| Pass | Anything that isn't a picture is refused |
| Pass | Coming back shows the rough work and the drawing again |
| Pass | Whoever marks sees the rough work and the drawing |
| Pass | The marking spreadsheet includes the rough work and says there's a drawing |
| Pass | Answer boxes grow with the marks (2 lines for 1 mark, up to 7 for 4 or more) |

## ZZ. Permanent IDs, strict references and different marks per test

| Result | Check |
|---|---|
| Pass | Every subject has a permanent code (year and subject) |
| Pass | Every topic, test and question has a permanent ID |
| Pass | IDs are unique where they must be |
| Pass | A question keeps the same ID in every test it's copied into |
| Pass | The database refuses a link to something missing (questions) |
| Pass | The database refuses a link to something missing (attempts) |
| Pass | The database refuses a link to something missing (topics) |
| Pass | Deleting a test removes everything that belonged to it |
| Pass | New tests get their IDs automatically |
| Pass | Data is indexed by year, subject, topic and kind for quick lookups |
| Pass | The database check finds everything consistent after all the tests so far |
| Pass | Admins can see the check |
| Pass | ...and so can the laptop: manage.py db-check |
| Pass | Each question shows its ID, its marks in this test and where else it's used |
| Pass | The same question can be worth different marks in another test |
| Pass | ...the test's total follows |
| Pass | ...and the database is still consistent |
| Pass | A marks change can be undone |
| Pass | Re-uploading questions from Excel keeps each question's permanent ID |
| Pass | The database is consistent after the re-upload |

## TIM. Default timers for every kind of test

| Result | Check |
|---|---|
| Pass | The portal sets a default timer for each kind of test |
| Pass | A parent can change the defaults (minutes, 'marks' or 'none') |
| Pass | New quizzes use the new default |
| Pass | Bank activity sheets without their own timer use the default |
| Pass | A test already started keeps the timer it started with |
| Pass | 'none' means no time limit |
| Pass | A parent can give a different timer when setting a test |
| Pass | Surprise tests use their default too |
| Pass | Set tests and Surprise tests show the timer box |
| Pass | Defaults can be applied to the tests already in the bank |
| Pass | ...and changed back with Undo |

## DLC. Downloading everything to add questions with Claude

| Result | Check |
|---|---|
| Pass | One download has every question, answer, mark and ID of every year and subject |
| Pass | A 'For Claude' sheet explains the rules and lists every section |
| Pass | It can be narrowed to one year and subject |
| Pass | Students can't download the bank |
| Pass | The blank template explains IDs and that uploads never change existing tests |

## INT. Uploads can't lose or change anything

| Result | Check |
|---|---|
| Pass | Uploading a whole subject back, with a new question, keeps every attempt, answer, result and past question exactly |
| Pass | ...and the new question arrives as a new test with a new ID |
| Pass | ...and the database check is clean |
| Pass | An upload that would change a past test's question is cancelled completely |
| Pass | ...an error report is saved and the admins are alerted |
| Pass | ...and admins can read the report |

## VER. Rolling back questions and the program

| Result | Check |
|---|---|
| Pass | Admins see every test with more than one version |
| Pass | An admin can switch a test back to an earlier version of its questions |
| Pass | ...without changing any result, and the newer version is kept |
| Pass | ...and switch forward again |
| Pass | Parents can't use the admin versions page |
| Pass | Auditors can look but not switch |
| **FAIL** | Before an upgrade, the program and a data backup are saved |
| **FAIL** | Rolling back to a saved program version (snapshot-program needs PowerShell opened as administrator) (This command changes the portal: run it in PowerShell or CMD opened as administrator (right-click > Run as administrator).) |
| Pass | upgrade_portal unzips without Expand-Archive (which fails on some Windows PowerShell 5.1 machines), with tar as a fallback |
| Pass | rollback_portal (PowerShell and CMD) needs administrator rights and a portal admin; upgrades save the program first |

## END. Ending a test early is recorded, and the work can still be marked

| Result | Check |
|---|---|
| Pass | Every test has an End now button |
| Pass | Ending early hands the work in and records why and how much was done |
| Pass | The parent is told and sees it on the attempt |
| Pass | The unfinished work can be marked: it's in the marking spreadsheet |
| Pass | Exams can be ended early too, and the portal opens again |
| Pass | A parent can close work a child left unfinished, so it can be marked |
| Pass | ...but not another family's |

## ROLE7. Least privilege for all seven kinds of user, and the access guide

| Result | Check |
|---|---|
| Pass | Signed out: exactly the pages they need, nothing more |
| Pass | Student: exactly the pages they need, nothing more |
| Pass | Parent or guardian: exactly the pages they need, nothing more |
| Pass | Relative (view only): exactly the pages they need, nothing more |
| Pass | Administrator: exactly the pages they need, nothing more |
| Pass | Auditor: exactly the pages they need, nothing more |
| Pass | God mode: exactly the pages they need, nothing more |
| Pass | Every page is described in the access guide |
| Pass | ACCESS_GUIDE.md matches the portal exactly (regenerate with python tests/access_guide.py) |

## REACH. Every page someone may open can be found from their menus

| Result | Check |
|---|---|
| Pass | Student: every page they may open is linked from their menus |
| Pass | Parent or guardian: every page they may open is linked from their menus |
| Pass | Relative (view only): every page they may open is linked from their menus |
| Pass | Administrator: every page they may open is linked from their menus |
| Pass | Auditor: every page they may open is linked from their menus |

## PEN. Penetration tests

| Result | Check |
|---|---|
| Pass | SQL injection in the sign-in form doesn't sign anyone in |
| Pass | SQL injection in searches and filters is harmless |
| Pass | Stored script in a description is shown as text, never run |
| Pass | Stored script in an answer is shown as text, never run |
| Pass | A typed formula can't run in the downloaded spreadsheet |
| Pass | Forms without the security token are refused (CSRF) |
| Pass | Another family can't open, download or mark this child's work |
| Pass | Path tricks can't reach files outside the pictures folder |
| Pass | Sign-in never redirects to another site (open redirect) |
| Pass | Session cookies can't be read by scripts and aren't sent by other sites |
| Pass | A forged session cookie gets nobody in |
| Pass | Every account has a user type, however it was created |
| Pass | Extra form fields can't change someone's role or type (mass assignment) |
| Pass | Every page sends the security headers |
| Pass | Fake or broken files are refused politely, never crash the portal |
| Pass | Changing actions can't be done with a plain link (GET) |
| Pass | No folder listings |
| Pass | A huge answer doesn't crash anything |
| Pass | After all the attacks the database is intact |

## REAL. Real-life situations

| Result | Check |
|---|---|
| Pass | The same child on a laptop and a phone: the latest answer is kept, nothing is duplicated |
| Pass | A parent can't delete a test while the child is doing it |
| Pass | ...or delete its questions |
| Pass | A child who moves up a year mid-test can still finish and hand it in |
| Pass | A test scheduled for tomorrow can't be started today |
| Pass | ...and can once it opens |
| Pass | Two parents marking the same work: the last upload counts, totals add up, nothing breaks |
| Pass | The portal is consistent after every real-life situation |

## UX. First set-up, forms, menus and marking

| Result | Check |
|---|---|
| Pass | The set-up page offers both ways to start: the default admin or new accounts |
| Pass | The set-up page is laid out correctly (nothing spills above the header) |
| Pass | ...and the default admin link fills in the username |
| Pass | After a mistake on the set-up page the time zones are all still there, with the choice kept |
| Pass | Required boxes are marked as required |
| Pass | My children no longer repeats 'Scheduled work' (that's on Tests) |
| Pass | Each child's settings sit in fixed panels: details, year, tests, password |
| Pass | Saving details keeps the weekly goals and saves the email |
| Pass | The parent's own menu (left) is short: at most 8 items; bell, settings, help and sign out sit on the right |
| Pass | Menu items are in plain sentence case (Question bank is a name) |
| Pass | Parents' help shows every article in full (the section tabs don't interfere) |
| Pass | Related pages are tabs within one menu item |
| Pass | Marking: handed-in work is listed, ready to download for Claude |
| Pass | Kinds of test are written the same way everywhere (sentence case) |
| Pass | ...one click downloads the answers, marks and mark schemes as Excel |
| Pass | ...and the marked file uploads back: the child sees the marks and progress is updated |
| Pass | Required boxes show a star and each form explains it (in a real browser) |
| Pass | Boxes stay where they are while you fill them in |

## CH. Progress charts and an interactive progress page

| Result | Check |
|---|---|
| Pass | Before any marks the student sees friendly empty charts, not errors |
| Pass | The student sees a simple pie of where their work is |
| Pass | ...and a bar for each subject, coloured by how well it's going and linking to the subject |
| Pass | Pending work is listed with filters and a one-tap Start |
| Pass | Topics that need more work are shown, with 'Quiz me on this' and 'Practise my mistakes' |
| Pass | 'Quiz me on this' makes a quiz on that topic straight away |
| Pass | The parent sees a detailed view: status, subjects, kinds of test, marks over time, recent scores and mastery by section |
| Pass | ...with a shortcut to set a surprise test on the weak topics |
| Pass | The parent's Overview has an at-a-glance chart |
| Pass | The admin dashboard shows headline numbers that link to the details |
| Pass | Names inside charts are shown as text, never run |
| Pass | A view-only relative sees the charts but no buttons to change anything |

## BG. The portal runs in the background on the home network

| Result | Check |
|---|---|
| Pass | start_portal runs the portal as a background web server |
| Pass | ...and remembers which process it is, so it can be stopped later |
| Pass | Starting it again doesn't start a second copy |
| Pass | The window shows the addresses, then closes by itself (the portal keeps running) |
| Pass | Phones and tablets at home can reach it on the laptop's network address |
| Pass | server-status says it's running |
| Pass | stop_portal asks first: without 'yes' nothing stops |
| Pass | stop_portal stops it completely: server gone, port free, nothing left behind |
| Pass | Stopping when it isn't running is harmless |
| Pass | start_portal.bat starts it without a window and shows the banner; stop_portal.bat stops it |

## SET. Settings menu, everyone's own email, Claude keys per family, phone-notification codes

| Result | Check |
|---|---|
| Pass | Everyone has a Settings (gear) menu at the top |
| Pass | ...showing only what each person may change |
| Pass | A student's normal Gmail password is refused (Gmail needs an App Password) |
| Pass | Every user can save their own mailbox; the password is stored encrypted and never shown |
| Pass | Version 36: email to the student comes from the portal's shared mailbox, never the student's own |
| Pass | ...and never from the mailbox of the parent whose action caused it |
| Pass | ...and otherwise through the shared portal mailbox |
| Pass | With no shared portal mailbox nothing is sent, not even through personal mailboxes |
| Pass | Version 36: an admin gets 403 trying to set a student's email password |
| Pass | ...but can change a student's non-secret email settings |
| Pass | A parent can set up their linked child's mailbox, password included |
| Pass | Students can't open Claude keys |
| Pass | A parent saves their own Claude key, stored encrypted |
| Pass | Marking with Claude uses the parent's own key |
| Pass | Another family never uses that key: without their own, Claude marking asks for one |
| Pass | A key just for one child is used for that child |
| Pass | A parent can't set another parent's key |
| Pass | An admin can set a parent's key, used only for that parent's children |
| Pass | ...but not keys for single children |
| Pass | New portals don't share the portal key between families |
| Pass | ...unless an admin chooses to |
| Pass | Upgraded portals that had one shared key keep working until each family has its own |
| Pass | Sign-in codes: without a code service the page says who switches it on |
| Pass | Phone notification (ntfy) shows where and how to set it up: the app, a private topic, then a test code |

## V17. Finding and setting tests, notifications, banner, idle sign-out, help, backups

| Result | Check |
|---|---|
| Pass | Find tests shows how many times the child did each test, with a 'Not tried yet' filter |
| Pass | Each test can be chosen: 'Set this test' opens Set a test with it |
| Pass | Set a test shows the chosen test and how often the child did it |
| Pass | With two children the parent chooses the child in the form, and sees each child's history |
| Pass | ...and the existing test is set for the chosen child (no copy is made) |
| Pass | Notices are classed as urgent, important or information |
| Pass | The home page no longer lists every notification or the latest activity |
| Pass | ...only urgent and important ones, under 'Needs your attention' |
| Pass | The bell in the banner opens all notifications, grouped by importance |
| Pass | Latest activity is on the Activity page |
| Pass | The banner shows who is signed in (Student) |
| Pass | The banner shows who is signed in (Parent) |
| Pass | The banner shows who is signed in (Admin) |
| Pass | Admin options are grouped: portal work on the left (Dashboard, Users, Security, Backups, Audit log), personal on the right |
| Pass | Help opens in a new tab |
| Pass | Help covers the new features and is searchable |
| Pass | Admins find off-site backups, restore and upgrades on the Dashboard and in Settings |
| Pass | Everyone has an idle sign-out timer with a warning |
| Pass | After the idle time the server signs the person out |
| Pass | 'Stay signed in' keeps the session going |
| Pass | God mode has the idle timer too (here 1 minute, never more than 10) |
| Pass | ...and is ended by the server after it |

## V18. Admin-only system notices, action needed, filters, live Claude marking, NAS, purge and more

| Result | Check |
|---|---|
| Pass | Notices about upgrades, the failsafe admin and the database are for admins only (old ones too) |
| Pass | Students see what they need to do on their home page: due work under Overdue / Due soon, the rest under 'Action needed' |
| Pass | Every email from the portal starts with the subject prefix |
| Pass | Parents see work waiting to be marked as 'Action needed' |
| Pass | Notifications start with the actions needed, with their own filter |
| Pass | The notification filters work (hidden rows really disappear) |
| Pass | Admins are told to delete the temporary failsafe admin (Action needed) |
| Pass | Breadcrumbs show where you are |
| Pass | Time zone sits under Settings, not Tests (no test tabs there) |
| Pass | The menu says 'Question bank' |
| Pass | Set a test has a live summary that follows the choices |
| Pass | The Undo message can be closed |
| Pass | The timetable downloads as Excel with its colours and layout |
| Pass | ...and the same file uploads again without doubling anything |
| Pass | A parent with their own Claude key sees 'Mark with Claude now' and can choose the key |
| Pass | Claude marks it straight away with the chosen key, and the marks are saved for progress |
| Pass | ...and says so when the chosen key doesn't exist |
| Pass | Off-site backups can go to a home NAS with its SMB username and password (stored encrypted) |
| Pass | ...it signs in to the share, copies the backup, then signs out |
| Pass | Google Drive is described as user-authorized uploads (OAuth 2.0) |
| Pass | Version 36: an admin can't open another admin's email settings (403), and other admins aren't listed |
| Pass | ...and admins' own Claude keys |
| Pass | Security alerts no longer ask for a separate parent email: they go to everyone's own address |
| Pass | Uninstall with purge: only a portal admin can delete the data |
| Pass | ...only after typing PURGE |
| **FAIL** | ...then everything is gone for good (This command changes the portal: run it in PowerShell or CMD opened as administrator (right-click > Run as administrator).
) |
| Pass | uninstall_portal (PowerShell and CMD) needs administrator rights, a portal admin and PURGE, and removes the task, data, firewall rule and program |

## V19. Desk links, student-only notices, sessions, mark as read, SFTP/FTP backups

| Result | Check |
|---|---|
| Pass | Set by your parent: each item is a link that starts the work |
| Pass | ...and clicking it starts the test |
| Pass | The student menu reads My desk, My tests, My timetable, My progress |
| Pass | Students only see notices about their own work, never about running the portal |
| Pass | ...and each notice says who it's for as well as how important it is |
| Pass | Needs your attention on the desk shows only the student's own things |
| Pass | Everyone can mark all their notices as read |
| Pass | ...which only affects their own notices |
| Pass | The idle sign-out defaults to 30 minutes |
| Pass | Admins can set the idle time on the Security page |
| Pass | The page's 'still signed in?' check doesn't count as activity |
| Pass | An expired session goes to the sign-in page |
| Pass | ...which says the session has expired |
| Pass | Off-site backups can go to a NAS by SFTP with a username, password (encrypted) and custom port |
| Pass | ...the SFTP backup connects on that port, signs in, uploads, keeps only the newest copies and closes |
| Pass | ...or by FTP (here over TLS) on a custom port |
| Pass | SFTP support is installed with the portal (paramiko in requirements) |
| Pass | The off-site page offers SFTP/FTP, the SMB NAS and Google Drive |

## V20. Off-site backups to Box (Server-to-Server), with versions kept everywhere

| Result | Check |
|---|---|
| Pass | Box settings are checked (the folder ID is a number) |
| Pass | An admin sets up Box with the app's Client ID, Client Secret (encrypted), Enterprise ID and folder |
| Pass | Box uses Server-to-Server authentication (Client Credentials Grant) with the app's details |
| Pass | ...uploads the backup into the chosen folder |
| Pass | ...and keeps only the newest versions (other files in the folder are left alone) |
| Pass | Box takes a copy of every backup alongside the other switched-on destinations |
| Pass | Every storage keeps several versions (the newest, up to the number chosen) |
| Pass | Without the Box SDK installed, Box's own section says to run upgrade_portal (the missing package is named in the error report) |
| Pass | box-sdk-gen is installed with the portal |
| Pass | The help explains how to set up the Box app and share the folder |

## V21. Notifications clear per person, live test preview, account notices, several off-site destinations, schedules

| Result | Check |
|---|---|
| Pass | The bell shows the unread count |
| Pass | Mark all as read clears the bell for that person |
| Pass | ...but not for anyone else |
| Pass | Clear all empties that person's list only |
| Pass | Set a test shows the questions, marks and minutes of the test as it's chosen |
| Pass | ...without keeping the sample test it builds |
| Pass | ...and for an existing test: its name, subject, kind, questions, marks and minutes |
| Pass | Students can't use the test preview |
| Pass | People are emailed when an admin creates their account (with the username, never a password) |
| Pass | ...and when their account details change |
| Pass | Admins can switch these notices off |
| Pass | The off-site page has a proper title and tabs for each destination (they stay put when chosen) |
| Pass | Several off-site destinations can be switched on together, each with its own passphrase |
| Pass | The schedule and retention are saved (laptop daily for 90 days, off-site daily for 182 days) |
| Pass | Impossible schedules are refused |
| Pass | Every backup goes to all the switched-on destinations, encrypted with each one's own passphrase |
| Pass | ...so one destination's passphrase can't open another's copy |
| Pass | Laptop backups are made on schedule and deleted after the retention period (newest kept) |
| Pass | Off-site backups follow their own schedule (every 3 days: not due after 1 day) |
| Pass | The off-site page: admin tabs at the top, one 'Save settings' per section, no duplicate destination choices |
| Pass | The 'fields marked *' note sits above a form's layout, never inside a grid cell |
| Pass | The off-site page has no folder destination and one common 'Back up off-site now' under Destinations and schedule |
| Pass | Admins can choose another Windows folder for the laptop's backups (default: the data folder) |
| Pass | ...and a folder that isn't a full path is refused |
| Pass | Tables can be sorted by clicking a heading |
| Pass | Dates and times show the time zone |
| Pass | Backups include the audit log and error reports (not the server log) |
| Pass | OneDrive: the app ID is checked, the admin signs in with a code, and the sign-in is stored encrypted |
| Pass | ...every backup is uploaded to OneDrive with Microsoft Graph (an upload session), old copies are removed, and the new sign-in token is kept |
| Pass | Google Drive: one section, 'not set up yet' (with a link to it) until signed in, and sign-in greyed out until the client ID and secret are saved |
| Pass | OneDrive and Google Drive sign-in are on the page whatever the older off-site setting is |
| Pass | Every table's columns can be resized |

## V24. Off-site destinations: switched on only when set up, each with its own result

| Result | Check |
|---|---|
| Pass | A destination that isn't set up can't be switched on, and the portal says what it still needs |
| Pass | ...its On box is greyed out, with what's missing and a link to its section |
| Pass | 'Back up off-site now' is greyed out until a set-up destination is switched on |
| Pass | Saving a destination with something missing saves nothing and says exactly what's missing |
| Pass | ...and once it's fully set up, saving switches it on |
| Pass | On upgrade, destinations switched on but not set up are switched off, and the admins are told why (the five red errors stop) |
| Pass | ...so a backup then gives one plain sentence instead of five errors |
| Pass | A destination that stopped being set up (its sign-in was removed) is switched off at the next backup, and its section says why |
| Pass | After 'Back up off-site now', one plain line says where it worked and where it didn't |
| Pass | Each destination shows its own last result inside its own section, in plain words |
| Pass | ...and the technical detail is in Admin > Error log, linked from that section |
| Pass | A NAS that refuses its password says so plainly; Windows' own message goes only to the error report |
| Pass | Admins get one urgent notice per failed run, pointing to the off-site page |
| Pass | The Dashboard lists the destinations switched on, and warns when the last backup didn't reach one |

## V24. Google Drive in one section

| Result | Check |
|---|---|
| Pass | Google Drive's settings and sign-in are one section, and the old 'Test the folder' button is gone |
| Pass | ...and the old folder test does nothing any more |
| Pass | Saving Google Drive without the client ID and secret says what's needed |
| Pass | Once signed in, Google Drive is switched on |
| Pass | Changing to another OAuth client removes the old sign-in and switches Google Drive off |
| Pass | Signing out of Google Drive also switches it off (before, it stayed on and failed every night) |

## V24. How long audit logs and error reports are kept

| Result | Check |
|---|---|
| Pass | By default, audit logs and error reports are kept 182 days (about 6 months) |
| Pass | Admins set it on Security, in one place, with the default explained |
| Pass | Audit-log days and error reports older than that are deleted automatically; newer ones stay |
| Pass | ...whole days at a time, so the audit log's tamper check still passes afterwards |
| Pass | ...and the clean-up itself is recorded in the audit log |
| Pass | Too short a time is refused in plain words, and nothing is deleted |
| Pass | Saving a shorter time deletes the older ones at once, and says so |
| Pass | Upgraded portals still on the old 365-day default move to 182; a time an admin chose is kept |
| Pass | Error reports are listed by when and what went wrong, with how long they're kept |

## V24. Clear, friendly messages for every role

| Result | Check |
|---|---|
| Pass | A page someone isn't allowed to open explains why, in words for a student |
| Pass | ...for a parent |
| Pass | ...and for an admin |
| Pass | Missing pages and wrong links are explained, with a way back |
| Pass | A form that was open too long says what happened and that nothing was changed |
| Pass | A fault on the portal's side: students are told it isn't their fault and to tell a parent if it keeps happening |
| Pass | ...parents that the admin has been told; admins where the technical details are |
| Pass | ...nobody sees technical text (no traceback or error names) |
| Pass | ...while the error log keeps the technical detail and what the person was told |
| Pass | Technical problem emails go to admins only, never to parents |
| Pass | Failed emails are explained in plain words |
| Pass | Claude problems are explained plainly (a refused key, no credit left), with the API's reply kept for the report |
| Pass | Ask Claude never shows a student the technical reason it failed |
| Pass | A certificate and key that don't match are explained without SSL error codes |
| Pass | The undo, text-message and code failures use plain words too |
| Pass | No page or message shows raw error text (every source file checked) |
| Pass | Autosave says why it didn't save (no connection, page out of date, signed out, or a portal problem) |
| Pass | Security limits name the setting in plain words (not internal names) |
| Pass | An impossible time of day is refused in plain words |

## V24. Clashes, duplicates and confusing wording

| Result | Check |
|---|---|
| Pass | The off-site start time shows what was saved (before, the box was always empty) |
| Pass | Security no longer has a 2-step switch that did nothing; it says internet sign-ins always need 2-step |
| Pass | 'Shared email and Claude' has one name everywhere |
| Pass | Help no longer describes removed choices (the folder option, Box as main destination or extra copy) |
| Pass | Help explains what to do when something goes wrong, and how long logs are kept |
| Pass | An old single-destination setting is converted once, and nothing keeps running out of sight |
| Pass | ...the old folder can be switched off, but not back on |
| Pass | Settings names every off-site destination, not just Google Drive and a NAS |

## V25. The error log: every error anyone saw, and every failure in the background

| Result | Check |
|---|---|
| Pass | An error message a parent sees is in the error log: who, where, when, the message shown and a code |
| Pass | A page a student isn't allowed to open is recorded, and the page shows the error code |
| Pass | Failed sign-ins by people who aren't signed in are recorded, with the username they tried |
| Pass | A fault on the portal's side is recorded with the full technical error, and the code on the page matches the log |
| Pass | A failed off-site backup is in the error log as a failed operation: the plain message shown and Windows' own error |
| Pass | The state in your screenshot is recorded at start-up: which destinations were switched off and what each still needed |
| Pass | Off-site failures from before version 25 are brought into the error log once, from the audit log and the activity list |
| Pass | ...only once, however often the portal starts |
| Pass | Emails that fail in the background (where nobody sees a message) are recorded |
| Pass | ...but nothing is tried, or recorded, when email was never set up |
| Pass | Jobs that run by themselves (daily backup, off-site schedule, weekly report, DuckDNS, time, certificates, clean-up) record their failures instead of hiding them |
| Pass | The error log grid shows time, code, type, account, page, what went wrong, the message shown and the technical error, sortable and resizable |
| Pass | Times in the error log grid read like Sun 13 Dec 2026, 23:17 GMT, and sort by the real time |
| Pass | ...and the same in the audit log grid |
| Pass | The error log can be searched like the audit log: by account, type, code and any word |
| Pass | Details show everything about one entry: when, code, type, account, page, address, the message shown and the full technical error |
| Pass | The error log downloads as CSV for Excel |
| Pass | The Dashboard and Action needed count real problems (failed operations and system errors) from the last 7 days, not typing mistakes |

## V25. Forms, buttons and grids line up, on a laptop and a phone

| Result | Check |
|---|---|
| Pass | Security's sign-in settings are grouped, with short labels, number boxes (with their limits) and every box required |
| Pass | ...and password managers are asked not to put their icons in those number boxes |
| Pass | The 'Fields marked *' note can never sit inside a grid cell, on any form |
| Pass | Notifications: filters and buttons share one toolbar; the wording fits the person; no doubled tags or notices |
| Pass | In a real browser (1366 px): boxes in the same row line up exactly, and the 'Fields marked *' note is a line of its own above them |
| Pass | ...on a phone (390 px) the boxes stack, full width, and nothing scrolls sideways |
| Pass | Notifications in a real browser: every filter and button is the same height, in line, and none touch (laptop and phone) |
| Pass | Error log in a real browser: error codes stay on one line (the grid scrolls sideways in its own box instead) |

## V25. Deleting backups on this laptop and off-site

| Result | Check |
|---|---|
| Pass | Deleting needs a confirmation tick: without it nothing is deleted |
| Pass | An admin deletes several backups on this laptop at once; the others stay |
| Pass | The Backups page has a tick box per backup, one to tick them all, and a Delete button |
| Pass | Off-site: an admin lists the copies at a destination, newest first; other files there aren't shown |
| Pass | ...and deletes the ticked ones; everything else in that folder is left alone |
| Pass | Google Drive copies can be listed and deleted the same way |
| Pass | OneDrive copies too (only the portal's own files) |
| Pass | Box copies too |
| Pass | Only admins can delete backups (a parent is refused, and nothing is deleted) |

## PEN25. Penetration tests on everything new or changed in version 25

| Result | Check |
|---|---|
| Pass | Deleting backups: path tricks and files outside the backups folder are refused |
| Pass | Deleting off-site copies: only the portal's own backups can be deleted (path tricks and other files refused, and recorded as a security event) |
| Pass | Deleting needs the form's security token and a POST; students and auditors are refused |
| Pass | Stored script: a script typed as a username is shown as harmless text in the error log |
| Pass | Error log details: path tricks and made-up references show nothing private |
| Pass | Only admins and auditors can open or download the error log |
| Pass | Spreadsheet formulas in the audit log and error log downloads are kept as plain text |
| Pass | Log injection: a username with a line break can't forge extra error-log entries |
| Pass | Open redirect: going 'back' never leaves the portal, even with a forged Referer |
| Pass | A flood of typing mistakes can't fill the disk: past a daily limit only real failures are kept |
| Pass | Odd searches (regex, SQL, very long, broken dates) never break the error log |
| Pass | The new and changed pages send the security headers |
| Pass | Backup downloads can't be tricked into sending other files |

## V26. Help: every '?' link has its article, and the guide covers the new features

| Result | Check |
|---|---|
| Pass | Every '?' help link on every page opens an article that exists |
| Pass | Help uses today's names everywhere (Evaluate, Scheduled work, Mode; not Marking, Set work or Colours) |
| Pass | The help guide has an article for each new feature |
| Pass | ...and no article still describes the old streak or the old 'Error reports' page |

## V26. Your screenshots: the old off-site message, closing messages, and the error log

| Result | Check |
|---|---|
| Pass | Your exact old message is in the error log on first start: one entry per destination, as failed operations |
| Pass | ...and the page shows a plain message instead, with a close (×) button |
| Pass | Pressing × closes it for good (the details stay in the error log) |
| Pass | Every message on every page can be closed with × |
| Pass | Error log: each type shows how many entries it has, and a filter that hides everything says so (failed off-site backups are 'Failed operation') |

## V26. Students: review, Fix it, how sure, topics, exam technique, revision, flashcards, encouragement, display

| Result | Check |
|---|---|
| Pass | Spaced review: mistakes from 3 days ago are due today |
| Pass | ...a missed question comes back after 1, 3, 7 and 21 days, is mastered after 4 right in a row, and starts again if missed |
| Pass | The desk shows 'Review today' with a Start button, days studied instead of a streak, and a link to flashcards |
| Pass | ...and starting it makes a short test of exactly the questions due |
| Pass | After marking, lost-mark questions show 'Fix it' first and their full-mark answer only afterwards |
| Pass | Fix it (multiple choice): a right correction wins back half the lost marks at once; the first mark stays |
| Pass | ...and a question can only be fixed once |
| Pass | Fix it (written answer): it goes to the parent to check, and shows under Action needed |
| Pass | ...the parent marks it right: half the lost marks are won back and the child is told |
| Pass | 'Show me the answer' instead: the answer appears, and fixing that one is then closed |
| Pass | Each answer can be marked Sure, Not sure or Guess; anything else is ignored |
| Pass | Exam technique: command words are explained under the question, and timed tests show a pace guide |
| Pass | ...and after marking, 'Where the time went' shows questions that took far longer than a minute a mark |
| Pass | My topics: green, amber and red by topic with Practise buttons, leaving out bank groupings such as 'Mixed topics' |
| Pass | 'Sure, but not right' lists confident mistakes; 'How sure, and how right' compares confidence with marks |
| Pass | Revision planner: adding an exam date makes daily 20-minute sessions, weak topics first, a mixed review the day before |
| Pass | ...dates in the past and nameless exams are refused in plain words |
| Pass | The desk shows today's revision session with a Start button, and the timetable shows the whole plan |
| Pass | ...pressing Start begins a short test on that topic |
| Pass | Flashcards are made from the child's own mistakes (answers on the back) |
| Pass | ...and stay off when the portal doesn't show answers to students |
| Pass | A new personal best is celebrated on the results page |
| Pass | Display and reading: larger text, easier-to-read letters, dark colours and Read aloud, saved per person |
| Pass | ...anything else is ignored (no way to inject into the page) |

## V26. Parents: the week in 2 minutes, gentle signals, practice in one click, marking on a phone, Claude limits, calendar

| Result | Check |
|---|---|
| Pass | Parent home: 'This week in 2 minutes' says what went well, one thing to practise (with a button) and something to talk about |
| Pass | Gentle signals (here, work late at night), and the child sees the same note |
| Pass | One click sets a practice test on a weak topic, due in 3 days, and tells the child |
| Pass | Marking one answer at a time: one question, the answer, the model answer and big mark buttons |
| Pass | ...marking the last one marks the whole test and tells the child |
| Pass | Claude: each family has a monthly limit (set by a parent); at the limit, Claude stops with a plain message |
| Pass | ...parents see their family's use, admins see every family's |
| Pass | Calendar link: exam dates, due dates and revision sessions as a calendar feed for phones and Outlook |
| Pass | ...the link is shown once, stored only as a hash, and 'Stop the link' turns it off |

## V26. Admins: Health, the restore test, grouped errors, testing a connection, the daily summary email

| Result | Check |
|---|---|
| Pass | Health: one page, green, amber or red, for backups, off-site, restore test, disk, certificate, time, email, error log and database |
| Pass | The restore test opens the newest backup in a scratch folder and checks it |
| Pass | ...a damaged backup fails the test, goes into the error log and the admins are told |
| Pass | Grouped errors: one line per code with how many times, first and last; Acknowledge stops it counting as new |
| Pass | ...Resolve, and if it happens again it shows as 'Back again' |
| Pass | Test connection: checks a destination's sign-in and folder without making a backup, and explains a failure plainly |
| Pass | Daily summary email (chosen per person): one email with the day's urgent and important notices |
| Pass | ...sent at most once a day |

## PEN26. Penetration tests on everything new in version 26

| Result | Check |
|---|---|
| Pass | Another family's parent can't check corrections, mark answers, set practice or add exam dates for someone else's child |
| Pass | A student can't fix, or see, another student's work |
| Pass | Calendar links: made-up, short or odd tokens show nothing |
| Pass | Calendar feed: line breaks, commas and semicolons typed in an exam name can't add lines to the calendar |
| Pass | ...and the same name is shown as harmless text on the timetable |
| Pass | Auditors can open Health and the grouped error log, but can't change an error's state, test a backup or close messages |
| Pass | Error states only accept real codes and states |
| Pass | Every new form needs the security token |
| Pass | A view-only relative sees the progress and plan, but can't mark, check corrections, set practice or add exams |

## V27. 2-step sign-in: scan a QR code with any authenticator app

| Result | Check |
|---|---|
| Pass | The setup page shows a QR code next to the steps, with the key to type as a fallback |
| Pass | The QR code holds the standard authenticator link for this account (decoded with a real QR reader) (skipped: OpenCV isn't installed) |
| Pass | Scanning it and typing the app's code turns 2-step sign-in on |
| Pass | The setup page is never kept by the browser, and the QR code disappears once 2-step sign-in is on |
| Pass | The QR maker itself: long links (up to version 10) and short ones are encoded |

## V27. The error log checks itself, and brings in past errors

| Result | Check |
|---|---|
| Pass | The Error log shows whether recording works, where it writes, the newest entry and the program version |
| Pass | 'Add a test entry' proves it end to end: the entry is at the top |
| Pass | ...only admins can add one (with the security token) |
| Pass | If the error log can't be written, it's never silent: the Error log page and Health say why |
| Pass | Past errors are brought in once from the portal's own records: refused sign-ins and pages that failed |
| Pass | ...not robots probing for pages that don't exist, and only once |

## V27. Grouped admin tabs and the design system, in a real browser

| Result | Check |
|---|---|
| Pass | Admin pages share one navigation: five groups, each page's tab under its group, every page still linked |
| Pass | Every page loads the shared design (ui.css), served safely |
| Pass | Clearer wording on the desk: 'in the last 7 days', 'This week (since Monday)', and 'Practise all my mistakes' beside Review today |
| Pass | Empty lists show a helpful empty state instead of a bare line |
| Pass | Buttons: the main button's text has strong contrast (at least 4.5 to 1) |
| Pass | Buttons change on hover, inputs show a clear focus ring, and disabled buttons look disabled |
| Pass | Forms explain mistakes under the box in plain words, before anything is sent |
| Pass | Confirmations use the portal's own dialog; Escape cancels and nothing happens |
| Pass | Admin tabs: five groups, the current group's pages on one line |
| Pass | No page scrolls sideways on a phone (390 px), a tablet (768 px) or a laptop (1366 px) |

## V28. A test can't be set twice while it's still open; the student is told why

| Result | Check |
|---|---|
| Pass | Setting the same test again while it's still to do is refused, with the reason |
| Pass | ...the same from Set a test (choosing a test from the bank) |
| Pass | ...while the child is working on it |
| Pass | ...and while it's waiting for evaluation |
| Pass | The child trying the same test again while it waits for marks gets a clear message, and no new attempt |
| Pass | Once it's marked, it can be set again |
| Pass | Practice on a topic can't be set again while the first is still open (version 30: generated work counts too) |

## V28. Scheduled work: change or cancel it until the child starts it

| Result | Check |
|---|---|
| Pass | Tests > Scheduled work lists everything set, with its status and Change for work not started |
| Pass | A parent changes its due date, mode and note; the child is told |
| Pass | Impossible dates are refused in plain words (a past due date; opening after it's due) |
| Pass | Once the child has started it, nothing can be changed or cancelled (even with a hand-made request) |
| Pass | Work not started can be cancelled; the child is told |

## V28. Reminders, and the work behind every chart

| Result | Check |
|---|---|
| Pass | The desk shows work due soon and work that's overdue, with Start buttons |
| Pass | Due work shows once on the desk (in Overdue / Due soon), not again under 'Needs your attention' |
| Pass | ...and the child gets one notice a day for each, not one per visit |
| Pass | Every pie slice and number card links to the work it counts (parents and students) |
| Pass | The work list shows that work in a grid, with tabs and counts for each state |

## PEN28. Penetration tests on the new pages

| Result | Check |
|---|---|
| Pass | Another family can't see, change or cancel this child's scheduled work, or open their work list |
| Pass | A view-only relative sees the scheduled work but can't change it |
| Pass | Admins (who don't see children's work) and made-up children get nothing |
| Pass | A student can't use the work list to see another child's work (the address is ignored) |
| Pass | Changing and cancelling need the security token |

## V28. Timers explained, the official logo, readable times, and alignment in a real browser

| Result | Check |
|---|---|
| Pass | Timers: a list of real choices (1 minute per mark, no limit, or minutes) with an explanation |
| Pass | ...and the choices save as before |
| Pass | The official logo: full logo on the sign-in page, the mark in the header, and browser icons |
| Pass | Tick boxes sit at the left of their own words (email and Claude settings) |
| Pass | Boxes in the same row line up exactly, even with longer labels or notes under a box |
| Pass | Question bank buttons show their whole label |
| Pass | Pie slices are links to the work, with no square focus box |
| Pass | The desk's lists keep their Start buttons in one line on the right |
| Pass | The logo images load |

## V29. Error pages, versioned static files, layout blocks and shared parts

| Result | Check |
|---|---|
| Pass | Every error page (400, 403, 404, 405, 409, 429, 500) is the styled page, with no traceback, SQL, file path or server text |
| Pass | CSS, JavaScript and images carry the version (so browsers fetch them fresh after an upgrade), and can be cached safely |
| Pass | One base layout with title, content and scripts blocks, and shared macros (form field, badge, score card, empty state, pagination) in use |
| Pass | Messages are banners by meaning (success, information, warning, error), announced to screen readers, each with a close button |
| Pass | No plain browser pop-ups: every confirmation uses the portal's own dialog (the browser's is only a fallback for very old browsers) |
| Pass | The Student Desk palette: navy #0B2536, teal #0D9488 (deeper #0F766E behind white text, for contrast), amber #D99B26, slate #F8FAFC; numbers in tabular figures |
| Pass | The product name for new portals is Student Desk (an existing portal keeps the name it has) |

## V29. One table of limits for every box, in the browser and on the server

| Result | Check |
|---|---|
| Pass | Over-long and wrongly shaped values are refused in plain words, and nothing is saved |
| Pass | ...tick boxes and children's answers aren't limited (a long answer is still saved in full) |
| Pass | Every typed box in every form that saves something has a length limit (students' answers excepted) |

## V29. Secrets never appear in a page

| Result | Check |
|---|---|
| Pass | Saved passwords, keys and tokens never appear in any admin page's source |
| Pass | ...and the ones the portal encrypts are stored encrypted, not as plain text |

## V29. Every page, in a real browser, on a laptop (1440x900) and a phone (390x844)

| Result | Check |
|---|---|
| Pass | No page scrolls sideways (124 page views) |
| Pass | No button, badge, tab, heading or label has its words cut off |
| Pass | No buttons, links or boxes sit on top of each other |

## V30. The same work can't be given twice while it's open: tests from the bank, generated tests, topic practice and surprise tests

| Result | Check |
|---|---|
| Pass | Set a test: the same generated homework on the same topic is refused while the first is to do (your screenshot) |
| Pass | ...and Set practice on that topic (the topics list) is refused too |
| Pass | ...while a different topic, or a different kind of test, can still be set |
| Pass | Mixed practice tests across all subjects aren't set twice either (your screenshot) |
| Pass | ...nor while it's waiting for evaluation |
| Pass | Once evaluated, it can be set again |
| Pass | Duplicates made before this rule are labelled 'same as another open item' on Scheduled work, so one can be cancelled |

## V30. Names, tabs and sign-in

| Result | Check |
|---|---|
| Pass | Set a test and Scheduled work are clearly named, and the page says what rescheduling changes (dates, conditions, note: never the questions) |
| Pass | Mark work is now Evaluate work, under an Evaluate menu |
| Pass | Student Desk everywhere: the product name in pages, Help and the sign-in page (no 'Study Desk' left) |
| Pass | An existing portal still using the old default name is renamed Student Desk on upgrade (a name someone chose is kept) |
| Pass | Opening the sign-in page while signed in goes to your home page; signed out, it shows the sign-in form |
| Pass | Progress shows a tab for each child linked to the parent |

## V30. Corrections only after evaluation, on quizzes, homework, activities and practice tests

| Result | Check |
|---|---|
| Pass | Before evaluation, nothing can be corrected |
| Pass | ...after evaluation, Fix it is offered on homework |
| Pass | Surprise tests (and exams) don't offer corrections |

## V30. Notices clear themselves once done; what's still to do stays

| Result | Check |
|---|---|
| Pass | A due-date reminder is shown while the work is still to do |
| Pass | ...stays while the child is still working on it, and clears itself once it's handed in |
| Pass | A parent's 'work to evaluate' notice stays until it's evaluated, then clears itself |
| Pass | 'Your marks are ready' clears itself once the child has opened their results |

## V30. Help for every page, and readable in dark mode

| Result | Check |
|---|---|
| Pass | Every page has 'Help for this page', opening its own article (or Help searched for the page) |
| Pass | Help is searchable for the new and renamed features |
| Pass | Dark mode: every piece of text meets WCAG AA contrast on its own background (your screenshots) |
| Pass | Light mode: the same |

## V31. General settings for admins; the email page keeps only email and Claude

| Result | Check |
|---|---|
| Pass | Admin > Settings > General has the portal name, the colour scheme for everyone, students, Display and reading, and the calendar link |
| Pass | ...and the Shared email and Claude page no longer has the portal name or students sections (it points to General) |
| Pass | The portal name saves from General settings (and the old form address still works) |
| Pass | Only admins can open General settings |
| Pass | Display and reading saves from General settings and comes back to it; Account keeps the same section |

## V31. Six colour schemes, allow-listed on the server, per person and for everyone

| Result | Check |
|---|---|
| Pass | Every scheme meets WCAG AA for text, links, buttons, badges and focus rings (checked from the colour table) |
| Pass | The stylesheet is made from that table (no hand edits) |
| Pass | Pages draw the scheme on the html element (no flash of the wrong colours), defaulting to Classic navy and teal; the scheme is chosen in Settings, not in the page header |
| Pass | The switch at the top of every page changes the scheme and keeps it in the person's settings |
| Pass | Mode Dark with a light scheme uses its own dark look (Warm slate goes to Slate night); the label says Mode |
| Pass | An unknown scheme is ignored, nothing typed reaches the page, and the switch never sends you to another site |
| Pass | ...and the switch needs the security token |
| Pass | The admin's scheme for everyone is saved once (an upsert: one new setting, nothing else touched) and used by people who haven't chosen |
| Pass | A made-up scheme is refused, and a damaged saved value falls back safely to Classic navy and teal |
| Pass | Signed out, the switch is kept for this browser session (the sign-in page follows it) |
| Pass | Error pages follow the scheme too |

## V31. The parent's Progress analytics

| Result | Check |
|---|---|
| Pass | With nothing evaluated, each chart explains what will appear (no empty boxes) |
| Pass | With one evaluated piece of work, Marks over time says the trend appears after the second |
| Pass | Marks over time and Recent scores say exactly what they show (child, subject, section, dates, raw marks or percentages), each with a ? explanation |
| Pass | Points have tooltips with the date, work, subject, section, raw marks, percentage and change on the previous one (and can be reached by keyboard) |
| Pass | Recent scores show the work, subject, section, date, X / Y with the percentage, and a status badge |
| Pass | Subject and section mastery is ranked weakest first |
| Pass | The marks breakdown splits answers into full marks, part marks, no marks and not answered (the numbers add up) |
| Pass | Strengths and gaps names the weakest section and what to revise next |
| Pass | The filters (subject, section or topic, dates) change every chart and table together |
| Pass | Odd filter values are ignored safely (no error) |
| Pass | Another family can't see this child's progress by changing the address |

## V32. Mode and colour scheme: every choice changes the portal, chosen only in Settings

| Result | Check |
|---|---|
| Pass | No colour scheme switch in the page header for anyone; it's in Settings > My account > Display and reading |
| Pass | All 18 combinations of Mode and colour scheme were drawn; Light and Dark always differ, and different schemes look different (except Classic's dark look, which is Dark study) |
| Pass | Every look has its colours, 'Same as my device' switches to the dark look when the device is dark, and every look meets WCAG AA |
| Pass | Banners, buttons, links and headings follow the scheme: information and success banners take each scheme's own colours |

## V32. Clearer pages: filters, headings, help on every heading, tabs, grids and plurals

| Result | Check |
|---|---|
| Pass | Progress filters update their section in place (no page reload, no jump to the top); without JavaScript they still work and return to the same place |
| Pass | Tiles say what they measure: Performance by subject, Score breakdown by test format and Performance by topic, each with a line on its scope |
| Pass | Every section and card heading on every page, for every role, has a ? explaining it |
| Pass | Headings follow one order on every page (no skipped levels) |
| Pass | Parent sub-tabs (Progress, Activity) use the same underline tabs as the Admin pages |
| Pass | Counters use the right singular or plural (1 day, 2 days, 1 entry, 3 entries) |
| Pass | Log grids (error log, audit log) wrap long text instead of scrolling sideways on a laptop |

## V32. Tests keep their integrity while they're in use

| Result | Check |
|---|---|
| Pass | A test set and still to do can't be deleted, hidden, re-marked or re-timed; the parent is told why |
| Pass | ...nor while the child is working on it |
| Pass | ...nor while it's waiting for evaluation |
| Pass | Switching its subject off leaves the test in use visible (others are switched off), and says so |
| Pass | Once evaluated, it can be changed again |
| Pass | Students can't reach any of the Question bank's changing pages at all |

## V33. Test and attempt IDs

| Result | Check |
|---|---|
| Pass | Scheduling gives the work a test ID, and its attempt gets an attempt ID with the same test ID |
| Pass | Work a child starts on their own gets its own test ID |
| Pass | Existing rows without IDs are filled in safely (and only those) |
| Pass | IDs are unique (the database refuses a duplicate) and case doesn't matter |

## V33. Open by ID, with ownership checks

| Result | Check |
|---|---|
| Pass | A student opens their own attempt by its ID (small letters too) |
| Pass | ...and work set but not started opens with a Start button |
| Pass | A parent goes straight to evaluating an attempt, or to rescheduling work not started |
| Pass | Another family's parent, another child, or an admin can't open it by ID (it simply isn't found) |
| Pass | Nonsense is refused politely, and typed text never reaches the page |
| Pass | Parent grids show test and attempt IDs (Evaluate work, Results, Scheduled work), with an Open by ID box |
| Pass | The test and results pages show their IDs |

## V33. Excel: named by ID, checked on the way back in

| Result | Check |
|---|---|
| Pass | A single attempt downloads as <test ID>_<attempt ID>_<subject>_<type>.xlsx |
| Pass | The Details sheet and every question row carry the test, attempt, student and question IDs |
| Pass | A mark above Max Marks rejects the whole file: nothing is saved, and the row is named |
| Pass | A test ID or question ID that doesn't match is refused, changing nothing |
| Pass | A correct file saves every mark together and evaluates the attempt |
| Pass | Another family can't mark this child's attempt with the file |

## V33. Question uploads change existing questions only where the parent ticks

| Result | Check |
|---|---|
| Pass | The preview lists each changed question (now and in the file) and each one missing from the file, with tick boxes |
| Pass | Nothing ticked: the test stays exactly as it was (no change, nothing removed) |
| Pass | Ticked: only that question changes; the question missing from the file is kept (removal wasn't ticked); past answers keep the old version |

## V33. Time and idle: batched heartbeats, stored safely

| Result | Check |
|---|---|
| Pass | The idle threshold is set on Timers and reaches the test page |
| Pass | Heartbeats store active and idle time for the attempt and each question |
| Pass | Totals only grow, can't exceed the time since the attempt started, and questions from other tests are ignored |
| Pass | Another child can't send time for this attempt (even with their own valid token), nobody can without the security token, and finished attempts are closed |

## V33. The Time page, sign-in and help

| Result | Check |
|---|---|
| Pass | Progress > Time shows overall, active and idle time per attempt, and the slowest sections, each opening to sections and questions |
| Pass | Another family can't see this child's time |
| Pass | Signing in always goes to the person's own home page first |
| Pass | Help covers the new features (IDs, Excel round trip, time and idle, safe question updates), searchable |
| Pass | In a real browser (1440 and 390 wide): a bar opens by keyboard, its section opens to question rows, numbers use tabular figures, nothing scrolls sideways |

## SIM. A simulated family: a parent and a student use every part of the portal

| Result | Check |
|---|---|
| Pass | The parent sees the child's overview and what they should be doing now |
| Pass | The child's desk shows both tests the parent set |
| Pass | The child types, chooses, shows working, draws and flags, all saved |
| Pass | The child hands in the homework |
| Pass | The surprise test in exam mode starts with the instructions |
| Pass | ...and locks the portal until handed in |
| Pass | The child hands in the exam and the portal opens again |
| Pass | The parent marks the homework with the spreadsheet |
| Pass | The child sees the marks and feedback, with their own rough work and drawing |
| Pass | Results and progress show the work |
| Pass | The parent changes a question's marks in this homework only, and the result is recalculated |
| Pass | The parent switches Year 7 off and back on with Undo |
| Pass | The parent sets a 10-minute default for quizzes and the child's next quiz has it |
| Pass | The child ends the quiz early; it's recorded and marked |
| Pass | The parent downloads every question with the 'For Claude' sheet |
| Pass | The child checks their progress (simple charts) and the parent sees the detail |
| Pass | The family's database is consistent at the end |

## SIM. The same family meets everyday mistakes, and the admin sets up off-site backups

| Result | Check |
|---|---|
| Pass | The child opens a parent's page by mistake and is told plainly how to get back |
| Pass | The child sends a page that was left open too long: told nothing was changed and what to do |
| Pass | The parent uploads the wrong file for marks and is told what's wrong, with nothing changed |
| Pass | The parent can't open the admin's backup pages, and is told why in a parent's words |
| Pass | The admin tries to switch on Google Drive before setting it up and is told what it needs |
| Pass | ...then sets up the NAS, which switches on, backs up, and shows its own result in its section |
| Pass | The admin keeps audit logs and error reports for 120 days instead of 182 |
| Pass | The child adds an exam date and sees today's revision session on their desk |
| Pass | The child sees their topics in green, amber and red, and how sure they were compared with their marks |
| Pass | The child chooses larger, easier-to-read text with Read aloud |
| Pass | The child opens Flashcards from the menu |
| Pass | The parent reads 'This week in 2 minutes' on their home page |
| Pass | The parent opens marking one answer at a time, and corrections to check |
| Pass | The admin opens Health, and the error log grouped by code |
| Pass | The parent sets up 2-step sign-in by scanning the QR code (QR reading skipped: OpenCV isn't installed) |
| Pass | The parent sets homework due tomorrow, and can't set it again while it's still to do |
| Pass | The child sees it under 'Due soon' on their desk |
| Pass | The parent opens the work behind a pie slice |
| Pass | The admin finds the child's and the parent's mistakes in the error log, with codes and readable times (Sun 13 Dec 2026, 23:17 GMT) |
| Pass | The admin deletes a backup they don't need, and the rest stay |
| Pass | These everyday mistakes are in the error log as user input and access errors, and none counts as a problem to review |
| Pass | The family's database is still consistent |

## SIM. Every page reachable from the menus, for every role

| Result | Check |
|---|---|
| Pass | Every page a student can reach opens without an error (44 pages visited) |
| Pass | Every page a parent can reach opens without an error (400 pages visited) |
| Pass | Every page a admin can reach opens without an error (177 pages visited) |
