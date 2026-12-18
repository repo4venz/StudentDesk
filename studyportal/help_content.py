"""Help articles. Each has the roles that see it: student, parent, admin (admins see everything)."""
import re

A = []
def art(id, title, roles, summary, body): A.append({"id": id, "title": title, "roles": roles, "summary": summary, "body": body})

# ---------------------------------------------------------------- everyone
art("signin", "Signing in and passwords", "student parent admin", "Sign in with your username and password; change your password under My account.",
    "Sign in with the username and password you were given. To change your password, open My account and press Change my password. "
    "Choose something long and hard to guess. If you forget it, ask your parent or the admin to reset it; you'll choose a new one at the next sign-in. "
    "After too many wrong passwords the account locks for a few minutes. If a device keeps getting it wrong, it may be blocked until the admin unblocks it.")
art("twostep", "2-step sign-in (authenticator app)", "student parent admin", "A code from an app on your phone as well as your password. Needed to use the portal away from home.",
    "2-step sign-in means a thief who learns your password still can't get in without your phone. At home it's optional; from outside the home it's required. "
    "To set it up: My account > 2-step sign-in > Set up 2-step sign-in. Open Authy, Google Authenticator, Microsoft Authenticator or another authenticator app, add an account, choose 'Scan a QR code' and point the camera at the code on the page (can't scan? open 'Type the key instead'), then type the 6-digit code the app shows. "
    "then type the 6-digit code the app shows. Save the recovery codes somewhere safe: each one works once if you lose your phone.")
art("codes", "Getting a sign-in code by email, Telegram, notification or text", "student parent admin", "At home you can get a sign-in code by email, Telegram, the ntfy app or text message.",
    "Settings > Sign-in codes by message (on My account). For a phone notification: install the free ntfy app, subscribe to the private topic the portal suggests, choose Phone notification and press Send me a code. Telegram and text messages work too; the steps are on the page. (Email isn't a choice here because you can already sign in with a code sent by email.) "
    "Enter where to send it, press Send me a code, and type the code to confirm. After that, at home you'll get a code when you sign in. "
    "From outside the home you always need the authenticator app as well, because messages can be intercepted more easily than an app code.")
art("timezone", "Time zones", "student parent admin", "Choose the time zone the portal shows times in for you, under My account.",
    "Times are shown in the portal's time zone unless you choose your own under My account > My time zone. Pick from the list, or choose Other and type a name such as Asia/Kolkata.")
art("search", "Using help", "student parent admin", "Search for any word; the ? marks around the portal open the matching help.",
    "Type words into the search box on this page. The small ? next to settings and buttons opens the matching help topic. "
    "If the admin has switched it on, you can also ask Claude a question about using the portal.")
art("emailcode", "Signing in with a code sent by email", "student parent admin", "No password to hand? Get a 5-digit code by email instead.",
    "On the sign-in page, choose 'Email me a sign-in code', type your username or email address, and type the 5-digit code from the email (it lasts 10 minutes). "
    "From outside the home you also need the code from your authenticator app. After signing in this way you can set a new password under My account without the old one, which helps if you forgot it.")
art("passwords-who", "Who can change whose password", "student parent admin", "You can always change your own; parents reset their children's; admins reset parents' and students'.",
    "Everyone can change their own password under My account. Parents can set or reset the password of their own linked children (My children). "
    "Admins can set or reset parents' and students' passwords (Admin > Users), but not other admins'. Only the super admin, in god mode, can reset an admin's password. "
    "'Set a random password' sets a strong password that nobody ever sees; the person gets an email with a link and a one-time code to choose their own. "
    "When you change your own password, every other device is signed out and this browser carries on with a new session, so a copy of its old session can't be used either.")
art("timetable", "Your timetable: what to do now", "student parent", "The timetable page shows what to do right now, what's next, and the whole week.",
    "Open My timetable (parents: Timetables, then See now for a child). The big panel says what to do now and how many minutes are left, and what comes next. "
    "The grid below is the whole week, coloured like the printed sheet, with the current block outlined in red. When it's study time, the button takes you to your tests. "
    "Only parents can change timetables.")
# ---------------------------------------------------------------- student
art("desk", "My desk", "student", "Your work, what to do next, scheduled work from your parent, and your study calendar.",
    "My desk shows what to do next, work your parent has set (with due dates), surprise tests, your weekly goals and a calendar of the days you studied. "
    "Choose a subject to see all its activities, homework, quizzes and practice tests.")
art("maketest", "Making your own test for a topic", "student", "On a subject page, each topic can make a quiz, activity test, homework test or practice test; there are mixed tests too.",
    "Open a subject. Next to each topic, press Quiz (10 multiple-choice questions, marked straight away), Activity, Homework or Practice test. "
    "Practice tests are timed by the portal, about a minute per mark. 'Mixed practice test' mixes all the topics of the subject; on My desk, 'Mixed subjects' mixes every subject in your year.")
art("timer", "The timer", "student", "The timer counts down; if time runs out it keeps counting into minus numbers and you can still finish.",
    "The bar at the top shows the time left and how many questions you've answered. In quizzes, activities and homework, if you run over, the timer goes red and shows minus time and "
    "you can still hand in; practice and surprise tests run in exam mode (see 'Practice tests feel like a real exam'). Your summary shows how long you took and which question took longest. Answers save by themselves as you type.")
art("flags", "Flagging questions to come back to", "student", "Tick 'Flag for review' on any question; the flagged ones are listed at the top so you can jump back.",
    "While answering any quiz, activity, homework or practice test, tick Flag for review on a question you want to check later. The strip at the top lists flagged questions: tap one to go back to it. "
    "When you hand in, the portal tells you how many are still flagged or unanswered. Once handed in, answers are locked: you can't change them or go back into the test.")
art("exam-mode", "Practice mode and exam mode", "student parent", "Every test runs in relaxed practice mode unless a parent chooses exam mode.",
    "Practice mode is the default for every kind of test: the timer is shown, you can go over the time (it turns red and counts into minus) and hand in when you're ready. "
    "Exam mode is like a school exam: instructions first, a clean paper, a real clock that runs even if you leave the page, the rest of the portal closed until you hand in, leaving the page recorded, "
    "and the paper handed in automatically when time runs out. Parents choose the mode when setting a test or a surprise test, and on My children they choose the mode for tests the child starts on their own. "
    "(Don't confuse exam mode with a 'Practice Test', which is a kind of test: a Practice Test can run in either mode.) "
    "The exam clock measures real time, so an exam on the night the clocks change for summer time still gets exactly its minutes, and nobody is signed out at the change.")
art("rough-work", "Rough work and drawing", "student parent", "Every question has a rough work box; written questions also have a drawing pad for graphs and pictures.",
    "Under each question, open Rough work to show calculations: it's saved with your answer, and whoever marks your work sees it. Open Draw a graph or picture for a pad with a pen, an eraser, "
    "graph paper, undo and clear: draw with a finger, a pen or the mouse. The pad opens by itself when a question asks for a graph, a sketch or a diagram. The more marks a question has, the bigger its answer box: "
    "use the marks to judge how much to write.")
art("marks-per-test", "The same question, different marks", "parent", "A question can be worth different marks in different tests; change it in one test without touching the others.",
    "Open a test on the Questions page. Each question shows its permanent ID (for example Y7-CHE-Q00015), its marks in this test, and where else it's used with what marks. "
    "Change the marks and press Save marks for this test only: the test's total and past results are recalculated, nobody keeps more marks than the question is now worth, and other tests keep their own marks. "
    "It can be undone. Children always see the marks for the test they're doing, and the answer box size and guidance follow them.")
art("end-early", "Ending a test early", "student parent", "End now hands in what you've done; it's recorded and can still be marked.",
    "Press End now at the bottom of any quiz, activity, homework or test (in practice or exam mode) and choose why. What you've done is handed in and marked as it is; unanswered questions score 0. "
    "Your parent sees that you ended early, why, and how many questions you answered. Parents can also close unfinished work a child left (Close and hand in for marking), so it can be marked too.")
art("repeat", "Questions you got wrong come back", "student parent", "Questions you lost marks on come back: in Review today when they're due, and mixed into new quizzes and homework.",
    "When you make a quiz or homework test, up to half of it can be questions you lost marks on before, marked 'Try again: you lost marks on this before'. Parents can switch this off on My children. "
    "Separately, Review today on your desk brings each missed question back after 1, 3, 7 and 21 days; after 4 right answers in a row it's mastered and stops coming back. "
    "'Practise my mistakes' makes a test of every question you've lost marks on, whether it's due or not.")
art("surprise-student", "Surprise tests", "student", "Your parent can set a surprise test; it appears on My desk with its own timer.",
    "A surprise test from your parent appears at the top of My desk. Your parent chooses the topics, the length and the timer (or no time limit). Do your best, hand it in, and your parent will get it marked.")
# ---------------------------------------------------------------- parent
art("children", "My children", "parent", "See and help only the children linked to you; set their school year, goals and work.",
    "My children lists the children linked to your account. For each one you can set their school year (for example move them up to Year 8), "
    "allow revision of earlier years, set weekly goals, scheduled work with a due date, and reset their password. Ask the admin to link a child to you.")
art("years", "School years and moving up a year", "parent admin", "Subjects belong to a school year; change a child's year on My children when they move up.",
    "Every subject belongs to a school year, such as Year 7 Chemistry or Year 8 Chemistry. Children see their own year's subjects (and earlier years if you allow revision). "
    "When your child moves up: upload the new year's questions (Questions > choose the year when uploading), then on My children change their year.")
art("upload", "Adding subjects and questions for any year", "parent admin", "Download a template, fill it in (or ask Claude to), choose the year and upload.",
    "On Questions: download the blank template, which includes a prompt you can give Claude. Each row is one question with its answer and marks; the Year column says which school year it's for. "
    "Upload the file, choose the year for rows without one, check the preview, then Import. New subjects are created automatically.")
art("surprise", "Setting a surprise test", "parent", "Choose a child, topics (or single questions) and a length; check the summary, then set it.",
    "Open Set tests > Surprise test. Choose the child; the page suggests their weaker areas. 1. Tick subjects and topics. 2. Choose a length: Short (about 10 marks), "
    "Standard (about 20), Long (about 40), Very long (about 60) or Custom, where you type a target from 1 to 200 marks. Questions keep their own marks, so the test "
    "can be a little over or under the target, and shorter if the topics don't have enough questions. Or press Show questions for the ticked topics: the list opens "
    "below without leaving the page, and the test then has exactly the questions you tick. 3. Optionally give it a title, a note and a timer: leave the Timer box "
    "empty for your default for surprise tests (Timers), or type 0 to 300 minutes, where 0 means no time limit. 4. Check before setting shows the number of "
    "questions, the total marks, the timer and the questions from each subject; it changes as you change the choices, and it is exactly the test Set makes. "
    "The test appears on the child's desk straight away, and the message, notification and email all state its timer. "
    "When it's handed in, download it for Claude from the list, and upload Claude's marked file under Results > Upload an evaluation.")
art("evaluate", "Marking work with Claude", "parent", "Download the answers as Excel, ask Claude to mark them, upload the file back.",
    "On Results, choose handed-in work and press Download for Claude. In claude.ai, attach the file and paste the prompt from its first sheet. "
    "Claude fills in the marks, why marks were lost and what a full-mark answer looks like. Upload Claude's file under Results > Upload an evaluation. The child then sees the marks and feedback.")
art("progress", "Progress, calendar and reports", "parent", "Overview and Progress show marks over time, strong and weak areas, scheduled work and the study calendar.",
    "Overview shows the latest work, weak areas and a study calendar. Its two charts sit side by side on a wide screen and one above the other on a phone: "
    "Marks over time (overall) has one point per evaluated piece of work, and Marks over time (subject wise) has a bar for each subject in each of the last six months, "
    "showing the percentage of marks scored that month. A question in a mixed test counts for its own subject. On a computer, point to a bar for its marks; "
    "Show as a table lists them all. Progress shows marks by topic and section. A weekly report is emailed on Sunday evenings if the admin has set up email. "
    "Under Questions where most marks were lost, a question your child has since answered fully is tagged 'now right'. If your question bank has a topic called "
    "'Targeted practice' (for example '9. Targeted practice: your weak areas'), a test on it takes your child's own weak questions in that subject first: every question "
    "whose latest answer lost marks, or was right but not marked 'Sure', the biggest losses first. The topic's own questions fill the rest. The list keeps itself up to date: "
    "a question drops out once it's answered fully and surely, and new losses come in. Set targeted practice sets one; nothing is added to the shared question bank.")
art("time-parent", "Portal time", "parent admin", "Choose the portal's time zone, extra clocks and the time servers it checks against.",
    "Open Time. Choose the portal's time zone and any extra clocks (for example India) from the lists, or choose Other and type one. "
    "Choose which official time servers to check against; the UK National Physical Laboratory servers are already chosen. Press Check the time now to test.")
art("settest", "Setting a test for your child", "parent", "Build a quiz, activity, homework, practice or mixed test for any topic; schedule it and email your child.",
    "Open Set tests. Choose what it should cover: all subjects of the year (mixed subjects), one subject's topics mixed together, or one topic. Choose the kind: quiz (multiple choice, marked at once), "
    "activity test, homework test, practice test or mixed practice test. The questions, marks and timer come from the Question bank. Optionally choose when it opens and when it's due, "
    "and tick Email to tell your child (add their email address on My children first). Scheduled tests appear on their desk but can't be started until they open.")
art("findtests", "Finding tests and questions", "student parent", "Search by date, school year, subject, topic, type, status or words.",
    "Students: My tests lists everything to do, scheduled (not open yet), completed and available to try. Parents: Find tests shows the same for each of your children. "
    "Filter by status, year, subject, topic, type and dates, or type words to search titles and questions. Choose Show: Questions to search the questions themselves "
    "(parents also see the answers; students don't).")
art("upgrades", "Updates keep your data", "parent admin", "Installing a new version never removes questions, progress, accounts or settings.",
    "Everything is stored in a data folder separate from the program. A new version upgrades the data only by adding to it, after a full backup. It then checks that no record was lost, "
    "and if anything went missing it puts the backup back and stops with a message. An older program refuses to open data from a newer one, so nothing can be damaged by going back a version.")
# ---------------------------------------------------------------- admin (technical)
art("admin-users", "Users, roles and linking", "admin", "Admins manage accounts; parents see only linked children; students see their own work.",
    "Admin > Users: create admin, parent or student accounts; link each student to one or more parents (only linked parents can see a child). "
    "Give a parent admin rights if one person does both jobs; at least one admin always remains. Reset passwords, switch accounts off, unlock, "
    "turn off 2-step sign-in for a lost phone, and unblock accounts blocked for safety (only admins can). "
    "On a phone each account below the list is just its name: tap it (or the name in the list) to open its settings, one account at a time. After you save, the page opens that account again.")
art("admin-blocks", "Security blocks and alerts", "admin", "Suspicious activity blocks the address or account until an admin unblocks it; parents and admins are emailed.",
    "The portal blocks an address after repeated wrong passwords, probes by hacking tools, floods of requests or repeated forged forms, and blocks an account after repeated "
    "attempts to open pages it isn't allowed to (such as another family's child) or repeated wrong 2-step codes. With 'blocks stay until an admin removes them' on (the default), "
    "only an admin can unblock: Admin > Firewall for addresses, Admin > Users for accounts. Every block is emailed to parents and admins and recorded in the audit log. "
    "The laptop itself (localhost) is never blocked, and manage.py unban-all on the laptop clears address blocks in an emergency.")
art("admin-audit", "Audit log", "admin", "Every request and action, with IP, MAC address, device name, laptop name, local time, zone and UTC.",
    "Each entry records time (portal time zone and UTC), account and role, IP address, MAC address and device name for devices on the home network "
    "(MAC addresses can't be seen for internet visitors), browser and system, the laptop's name, port, session, any proxy forwarding chain, the page and the result. "
    "Lines are chained with SHA-256 so edits or deletions are detected (Check the log), including removing the newest lines: the portal keeps the number and fingerprint of the last line it wrote. Download CSV or ZIP, or copy the daily files from the logs folder shown on the page. "
    "Days older than the retention period (182 days by default, set on Security) are deleted automatically, whole days at a time, so the check still passes.")
art("admin-otp", "Sign-in code services", "admin", "Configure free code delivery: email (SMTP), Telegram bot, ntfy, Textbelt; or paid SMS.",
    "Admin > Sign-in codes. (Email isn't offered as a second step: everyone with an email address can sign in with an email code instead.) Telegram: create a bot with @BotFather, paste its token; each person enters their chat ID and must message the bot once. "
    "ntfy: uses ntfy.sh (or your own server); people install the ntfy app and subscribe to their private topic; topics are only as private as their names, so the portal makes long random ones. "
    "Textbelt: the shared 'textbelt' key sends one free text a day; buy a key for more. Twilio or a web SMS gateway (including Android phone gateway apps) cost money. "
    "Codes by message only count at home; from the internet the authenticator app is always required.")
art("admin-time", "Time servers and zones", "admin", "SNTP checks against NPL, NIST, PTB and others; the portal corrects its own clock.",
    "The portal queries the chosen NTP servers (UDP port 123), uses the median offset and corrects its own time. Windows' clock isn't changed (that needs administrator rights); "
    "the Time page shows the w32tm commands to make Windows use the same servers. If no server answers, check that the router allows outgoing UDP 123.")
art("admin-network", "Network, portal name and HTTPS", "admin", "Address and port, portal name (FQDN), HTTPS certificates, Cloudflare Tunnel or DuckDNS.",
    "Network: choose the address and port (then Restart), set a portal name such as study.home.arpa and point it at the laptop in your router's local DNS, "
    "turn on HTTPS with a self-signed or uploaded certificate, or get a free Let's Encrypt certificate (HTTPS certificates page; DuckDNS method needs no router changes). "
    "For internet access, a Cloudflare Tunnel is safest; port forwarding needs HTTPS and the firewall settings.")
art("admin-firewall", "Firewall", "admin", "Who may connect, block and allow lists, traps, rate limits, study hours, Windows Firewall rule.",
    "Firewall modes: anyone except blocked, home network only, or allow list only. Traps block devices that probe for weaknesses; the host check refuses requests for unknown names; "
    "rate limits slow floods. Student study hours and home-only access are set here. Download the Windows Firewall rule and run it as administrator.")
art("admin-email-claude", "Shared email and Claude", "admin", "SMTP for notifications and codes; Claude API key for live marking and help answers.",
    "Email: any SMTP server, SSL/TLS (465) or STARTTLS (587); Gmail and Outlook need an app password. Claude: keep the key in the ANTHROPIC_API_KEY environment variable "
    "(most secure) or saved encrypted; set a daily limit. 'Ask Claude for help' on the Help page uses the same key and its own daily limit.")
art("admin-backups", "Backups, updates and tests", "admin", "Automatic backups; data kept separate from the program; run_tests.bat before updates.",
    "Data lives in %LOCALAPPDATA%\\StudentDesk (or C:\\ProgramData\\StudentDesk once installed for all users; see Where the data is kept) and is backed up daily, before updates and before deletions. "
    "Download backups to keep a copy elsewhere; restore from the Backups page. A backup only appears in the list once it's complete: if one can't be finished "
    "(for example the disk is full), nothing half-made is kept, the page says why, and the backup check refuses any backup that wasn't finished. To update, use upgrade_portal as administrator (see Upgrading); run run_tests.bat first to dry-run every feature in temporary folders.")

art("getting-started", "Getting started: what's where", "student", "A quick tour of your menus.",
    "On the left of the top bar: My desk (what to do next), My tests (to do, scheduled, done), My timetable (what to do now) and My progress (charts, what's waiting, what to revise). "
    "On the right: the bell (notifications), Settings (your account, password, sign-in codes, email), Help (opens in a new tab), your name, and Sign out.")
art("getting-started-parent", "Getting started: what's where for parents", "parent", "A quick tour of the parent menus.",
    "On the left of the top bar, everything about your children: Overview, My children, Tests (Set a test, Surprise test, All tests, Scheduled work, Timers), Evaluate, Progress, Timetables and the Question bank. "
    "On the right, everything about you and the portal: the bell (notifications), Settings (your account, email, Claude key, timers, time zone), Help (opens in a new tab), your name and Sign out. "
    "A relative with a view-only account sees Overview, Results, Tests, Progress and Timetables. Boxes marked * must be filled in.")
art("getting-started-admin", "Getting started: what's where for admins", "admin", "A quick tour of the admin menus.",
    "On the left: Dashboard (headline numbers, what needs attention, backups), Users, Security, Backups and Audit log. On the right: the bell, Settings (every portal setting, grouped), Help (new tab), your name and Sign out. "
    "Admins don't see children's work or the Question bank. Installing and upgrading are done on the laptop with the administrator scripts (see INSTALL_GUIDE.md).")
art("browsers", "Phones, tablets and browsers", "student parent admin", "Works in Edge, Chrome, Firefox and Safari on Windows, Mac, Android, iPhone and iPad.",
    "Open the portal's address in any up-to-date browser. On phones the menu is behind the Menu button; tables scroll sideways inside their box when they don't fit (with a keyboard, press Tab until the table is outlined, then use the arrow keys). Every button and link you tap on a phone is at least finger-sized. "
    "On iPhone or Android you can add the portal to the home screen (Safari: Share > Add to Home Screen; Chrome: menu > Add to Home screen) so it opens like an app. "
    "If a page looks wrong, reload it; if it still does, tell the admin which phone and browser you use.")
art("years-onoff", "Switching years, subjects and topics on or off", "parent", "When your child moves up a year, switch the old year off in one go; switch topics on or off any time.",
    "Open Years. For each school year you can switch everything off or on in one press, or open a subject to switch the whole subject or single topics. "
    "Switched-off work is hidden from children (desk, subjects, tests they make, set tests and surprise tests); nothing is deleted and results stay in Results and Progress. "
    "Single tests can still be hidden on the Questions page. Every change can be undone.")
art("undo", "Undoing a change", "parent", "Made a mistake? Undo puts things back exactly as they were.",
    "After you change something (switch a year off, delete questions or a test, set a test, give a timetable, move a child to a new year, change a time limit), "
    "a yellow bar at the top offers Undo for the next 30 minutes. Older changes are listed under Years > all my changes (or the Undo page): press Undo next to any of them. "
    "Only you can undo your own changes. Deleting also saves a full backup first.")
art("user-types", "Types of account", "parent admin", "Each person gets the lowest level of access that's enough for them.",
    "Admins: Administrator (settings, security and parents' and students' accounts) or Auditor (can only look at security, the audit log and the list of users; those pages show the settings as values, without change buttons). "
    "Parents: Parent or guardian (everything for their own linked children) or Relative, view only (sees progress and timetables of the children linked to them and can't change anything about them; they can still change their own password, details, display and calendar choices; their pages show the children's details as text, without change, download-for-Claude or upload buttons). "
    "Students: their own work only. The type is chosen when the account is made (Admin > Users) and can be changed there; the person is signed out so the change takes effect at once. When you add an account, the User type list shows only the types that fit the Role you chose (a student is always Student). If the portal can't create the account (a username already taken, a weak password), the form comes back with what you typed, except the password.")
art("admin-accounts", "Admin accounts, default and temporary admins", "admin", "Several admins share the same rights; only god mode manages admin accounts; temporary admins are created as a safety net.",
    "A portal can have several admins with exactly the same rights. Only the super admin in god mode can create, rename, reset or remove admin accounts or give admin rights "
    "(admins manage parents and students, and can rename them). A brand-new portal starts with a default admin (FIRST_SIGN_IN.md): it works only from home and must have its password changed at once; "
    "using the set-up page replaces it. If a portal has no admin, the default admin is added. Each upgrade also adds a temporary failsafe admin (home only, 7 days) in case nobody can sign in afterwards; "
    "its details are shown at the end of the upgrade and saved in UPGRADE_ADMIN.txt in the data folder. Every admin sees a banner until it's deleted: press Delete once you know you can sign in.")
art("admin-install", "Installing and configuring (administrator mode)", "admin", "Every installation and configuration script runs only from PowerShell or CMD opened as administrator.",
    "Right-click the .bat file and choose Run as administrator, or open PowerShell as administrator and run the .ps1. install_portal: first installation (Python packages and firewall). "
    "install_autostart / uninstall_autostart: start at boot for every Windows user. upgrade_portal: new versions (portal admin only). godmode: the super user. allow_on_home_network and admin_console: firewall and maintenance commands. "
    "Only start_portal.bat (daily start, when not installed at boot) and run_tests.bat don't need administrator rights. manage.py also refuses commands that change the portal unless it runs as administrator. "
    "See INSTALL_GUIDE.md for step by step instructions.")
art("admin-upgrade", "Upgrading to a new version (admins only)", "admin", "upgrade_portal (as administrator) asks for a portal admin's sign-in, backs up, upgrades and checks nothing was lost.",
    "Download the new version's zip, then in PowerShell as administrator run .\\upgrade_portal.ps1 -Zip <path to zip> (or right-click upgrade_portal.bat > Run as administrator and give the path). "
    "It asks for a portal admin's username and password (auditors, temporary and default admins are refused) before changing anything, then stops the portal however it was started "
    "(the background task, or start_portal.bat; if the portal is still running after that, nothing is changed and it tells you how to stop it), saves a backup, replaces the program "
    "(the data folder is never touched), installs any new packages, upgrades the data by adding only, checks every table still has all its records (otherwise it puts the backup back), "
    "restarts the background task (or tells you to start the portal again with start_portal.bat) and shows the temporary failsafe admin. "
    "If pages fail after an upgrade and Admin > Error log says the program files were replaced while the portal kept running, restart the portal: stop_portal.bat, then start_portal.bat. "
    "The program can't be upgraded from the web pages on purpose: whoever can upload program code can take over the laptop.")

art("error-log", "The error log", "admin", "Every error anyone saw, and every failure in the background, with a code, the message shown and the technical error.",
    "Admin > Error log lists every error message shown to anyone (students, parents, admins, and people signing in), every page someone wasn't allowed to open, every blocked request, "
    "and every failure in jobs that run by themselves, such as off-site backups, emails and the daily backup. Each entry has the date and time (DD-MM-YY HH:MM:SS and the time zone), an error code, "
    "the type (user input, access, security, failed operation or system error), the account, the page, the message the person was shown and the technical error. "
    "The line at the top says whether recording works, where the log is written, the newest entry and the program version; 'Add a test entry' proves it works. "
    "If the log can't be written, that line and Health say why. Each type shows how many entries it has; if a filter hides everything, the page says so (failed off-site backups are listed as Failed operation). Filter by dates, account, type, code or any word, sort by any column, drag a column's edge to resize it, open Details for everything about one entry, or download the list as CSV. "
    "Error pages show their code, so anyone can quote it. The Dashboard and Action needed count failed operations and system errors from the last 7 days.")
art("delete-backups", "Deleting backups", "admin", "Delete backups on this laptop, or copies at an off-site destination, one or several at a time.",
    "On this laptop: Admin > Backups > Saved backups. Tick the backups to delete (the box in the heading ticks them all), tick 'Yes, delete the ticked backups' and press Delete ticked backups. "
    "Off-site: Admin > Off-site backups > Copies off-site. Choose a destination that's set up, press Show its copies, tick the copies to delete, confirm and press Delete ticked copies. "
    "Only the portal's own backups are listed or deleted; nothing else in those folders is touched. Deleted backups can't be brought back, and every deletion is in the audit log.")
art("question-search", "Searching the question bank", "parent", "Question bank > Search and edit questions finds any question by year, subject, topic, section, type of work, question type, marks, pictures or words.",
    "Combine as many filters as you like; Words searches the question, the shared information, the answer and the question ID. Each result shows its test, subject, year, section, type, marks "
    "and how many pictures it has, with Edit beside it. Fifty results show per page.")
art("question-edit", "Editing a question", "parent", "Change a question's wording, shared information, options, answer, marks or pictures, safely.",
    "Open Edit from Search questions, or from a test's question list. Pictures can be added (PNG, JPG, GIF or WebP, up to 5 MB each) or ticked to remove, both for the question and for its answer. "
    "If nobody has taken the test yet, it changes straight away. If it has been taken, saving makes a new version: past attempts keep the wording they answered and new work uses the new wording. "
    "A test that's scheduled, being worked on or waiting for evaluation can't be changed until it's evaluated; the page says why. Make each question clear on its own: never 'in Q1' or 'the investigation above'.")
art("upload-checks", "Checks before importing questions", "parent", "Before anything is added, the upload is checked and every problem is explained, with what to do.",
    "The check page lists: rows that can't be read (and are skipped); question numbers used twice in a test; pictures that weren't accepted (only PNG, JPG, GIF or WebP up to 5 MB, checked by their "
    "content, not just their name); pictures the file names but you didn't upload; pictures you uploaded that no question uses; and tests in use, which won't be changed. "
    "You can import everything that's fine now and fix the rest later. Nothing is added until you press Import.")
art("question-pictures", "Pictures for questions and answers", "parent", "Name pictures in the Excel file and upload the picture files with it.",
    "In each question's row, type the picture's file name in the Images column, exactly as the file is called (for example onion-cells.png); several pictures are separated by semicolons. "
    "Pictures that belong with the answer or mark scheme go in Answer Images. For a picture inside a table cell, write img:onion-cells.png in that cell of the Table column. "
    "Pictures pasted into Excel cells aren't read: only the names. On Add questions from Excel, choose the Excel file and, under Pictures used by the questions, all the picture files. "
    "When Claude writes questions, its prompt asks for a Pictures sheet listing each picture and what it must show, so you can make or find them. To change a picture later, use Edit on the question, "
    "or upload the file again with the new picture under the same name and tick the change (or Force update).")
art("shared-information", "Information that several questions share", "student parent", "An investigation, story or data used by several questions is shown with each of them.",
    "The first question shows it in full; each later question has 'Read the information for this question again', so you never need to scroll back. Every question names what it refers to.")
art("test-ids", "Test IDs and attempt IDs", "student parent", "Every piece of work has a test ID (TST-20261214-A7K2) and every attempt an attempt ID (ATT-20261214-M9P4). Type either to open it.",
    "The IDs appear on your work, results and evaluation pages and in Excel files. Capitals or small letters both work. Students: type an ID in 'Open by test or attempt ID' on My desk or My tests to "
    "open or carry on with your own work. Parents: type one on Evaluate work, Results or Scheduled work to go straight to evaluating it (or to rescheduling work that hasn't been started). "
    "An ID that isn't yours to open simply isn't found. Work set by a parent shares its test ID with the attempt your child makes.")
art("excel-round-trip", "Evaluating offline with Claude (Excel)", "parent", "Download the work as Excel, let Claude mark it at claude.ai, and upload the file back.",
    "A single attempt downloads as <test ID>_<attempt ID>_<subject>_<type>.xlsx (types: TST practice test, QUZ quiz, HWK homework, ACT activity, SUR surprise test). The Details sheet lists the IDs; "
    "every row carries the test ID, attempt ID, student ID and question ID. When you upload it, every row is checked first: if an ID doesn't match the portal, a mark isn't a number or is more than "
    "Max Marks, or a question is marked twice, nothing is changed and each problem is listed with its row. Otherwise all the marks are saved together. Rows with no mark are left unmarked.")
art("time-idle", "Time, active and idle", "parent", "Progress > Time shows how long each piece of work took, how much was active and how much idle, and the slowest sections.",
    "While a test is open, time counts as active while your child types, clicks or scrolls, and as idle after a quiet spell (60 seconds unless you change it on Tests > Timers). "
    "Time with the test in another tab or app isn't counted. Open any bar to see its sections, then each question's time, idle seconds and marks. The slowest-sections chart works the same way.")
art("upload-confirm", "Updating questions from Excel safely", "parent", "When an upload would change or remove questions already in the portal, nothing changes unless you tick it.",
    "Check the upload shows each changed question (now and in the file), including changed pictures, and each question missing from the file. Tick the ones to update or remove, or tick Force update to apply every change. "
    "Unticked changes keep the portal's question; missing questions stay unless you tick Remove; new questions are added. A new version is made, so past answers keep the questions they answered. "
    "Tests in use (scheduled, being worked on or waiting for evaluation) are never changed. Keep the Question UID column so questions are matched exactly.")
art("tests-in-use", "Tests in use can't be changed", "parent admin", "A test that's scheduled, to do, being worked on or waiting for evaluation can't be changed, hidden or deleted.",
    "This keeps every test fair while it's in motion. Until the work is evaluated, the Question bank refuses to change a test's questions, marks or timer, to hide it or to delete it, and says why. "
    "Switching a year, subject or topic off leaves tests in use visible until they're evaluated; Timers > 'also use it for the tests already in the bank' skips them; an Excel import skips them; "
    "and Undo won't change them (showing a test again, or cancelling work that hasn't started, is still fine). To move or cancel the work itself, use Tests > Scheduled work. The question bank is shared by every family on the portal, so a test, some of its questions or a whole subject can't be deleted while children in another family have work there (their answers and marks would go too): hide the test, or switch the subject off on Years, instead. Each family can still delete what only its own children used.")
art("portal-general", "General settings (admins)", "admin", "Admin > Settings > General: the portal's name, the colour scheme for everyone, and your own display and calendar settings.",
    "Portal name: shown in the header, page titles and emails. Colour scheme for everyone: the scheme people see until they choose their own. "
    "Students: accounts are created and linked on Users; parents set goals and work on My children. Display and reading and Calendar link are your own settings, the same as in My account.")
art("colour-schemes", "Colour schemes and mode", "student parent admin", "Choose one of six calm colour schemes, and Light, Dark or Same as my device.",
    "Choose in Settings > My account > Display and reading. The schemes: Classic navy and teal (Student Desk), Warm slate, Sage and parchment, Royal indigo, Dark study and Charcoal espresso. "
    "Every scheme has a light and a dark look, and Mode chooses which: Light, Dark or Same as my device (which follows your phone or computer). Dark study and Charcoal espresso are dark schemes, "
    "so Light mode shows their light companion; Classic navy and teal's dark look is Dark study. Every message banner, button, link and heading follows your choice. "
    "Every scheme meets the WCAG AA contrast standard. If you haven't chosen, you see the scheme the admin chose for everyone.")
art("progress-analytics", "Reading the progress charts", "parent", "Marks over time, Recent scores, mastery by subject and section, a marks breakdown and a summary of strengths and gaps.",
    "Choose a subject, a section or topic and dates at the top; every chart and table below follows the same choice. Marks over time: one point per evaluated piece of work, as a percentage "
    "(of the chosen section only, if you chose one); point at, tap or tab to a point for the date, work, raw marks and the change on the previous one. Recent scores: the last eight, with raw marks, "
    "percentage and a badge: On track (75% or more), Needs practice (50 to 74%) or Priority focus (below 50%). Subject and section mastery: weakest first, so practise the top rows first. "
    "Marks breakdown: full marks, part marks, no marks and blanks in the last ten pieces of work. Strengths and gaps: the top strength, the weakest section and what to revise next.")
art("headings-help", "The ? beside every heading", "student parent admin", "Every section and card has a ? that says what it shows and what to do with it.",
    "Tap or press the ? beside a heading (it works with a keyboard too); tap again or press Escape to close it. For more, use 'Help for this page' at the top right, or search Help.")
art("student-desk", "About Student Desk", "student parent admin", "Student Desk is the family's student evaluation portal: tests, marking, progress and revision in one place.",
    "Students take quizzes, homework, activities and tests, review their mistakes and revise for exams. Parents set and schedule work, evaluate it (or let Claude do it), and follow progress. "
    "Admins look after accounts, security, backups and settings. Every page has 'Help for this page' at the top right, and Help can be searched for any word.")
art("scheduled-work", "Scheduled work: reschedule or cancel", "parent", "Tests > Scheduled work lists everything you've set; reschedule or cancel it until it's started. To set something new, use Set a test.",
    "Set a test makes new work; Scheduled work is where you look after it. Each row shows the child, when it opens, when it's due and its status: scheduled, to do, overdue, in progress, waiting for evaluation or evaluated. "
    "Until your child starts it, 'Reschedule or cancel' lets you change when it opens and when it's due, practice or exam conditions and your note, or cancel it; the questions themselves never change. "
    "Once it's started, handed in or evaluated it's locked. A child can't be given the same work twice while the first is still open, whether it's from the question bank, a generated test or practice on a topic; "
    "older duplicates are labelled 'same as another open item' so you can cancel one.")
art("evaluate-work", "Evaluate work", "parent", "Evaluate (formerly Marking) is where you mark your children's handed-in work.",
    "Evaluate > Evaluate work: download the work for Claude or a spreadsheet, upload the marks, or evaluate one answer at a time on a phone. All results lists everything evaluated; "
    "Corrections to check lists answers your child fixed after evaluation. Work waiting for evaluation also shows under Action needed until it's done.")
art("notices", "Notifications and what needs your attention", "student parent admin", "Notices clear themselves once what they're about is done; what still needs doing stays in view.",
    "The bell shows unread notices; your home page shows the urgent and important ones under Needs your attention. When the thing a notice is about is done (the work is handed in or evaluated, "
    "a correction is checked, a problem is acknowledged, a backup works again), it's marked read automatically and leaves your home page. Everything stays in the full list on the Notifications page, "
    "where 'Mark all as read' and 'Clear all' also work. Things still to do (work to start, work to evaluate) are listed under Action needed until they're done.")
art("child-tabs", "Several children", "parent", "With more than one child, tabs along the top of Overview and Progress switch between them.",
    "Each child has a tab at the top of the Overview and Progress pages. Choose a tab to see that child's work, topics, signals and exam plan.")
art("signing-in", "Signing in and out", "student parent admin", "Sign in with your username and password; while you're signed in, the sign-in page takes you to your home page.",
    "If you open the sign-in page while you're already signed in, you go straight to your home page. To change account, use Sign out first. "
    "You're signed out after a while without activity (the admin sets how long), or when you press Sign out.")
art("corrections-when", "When corrections can be made", "student parent", "Fix it appears only after a quiz, homework, activity or practice test has been evaluated.",
    "Until a parent (or Claude, or the spreadsheet) has evaluated the work, your answers can't be changed or corrected. After evaluation, questions you lost marks on show Fix it. "
    "Surprise tests, work done in exam conditions and review sets don't offer corrections.")
art("form-limits", "Why a box won't take more", "student parent admin", "Every box has a sensible length limit, and some need a particular shape, such as a phone number or port.",
    "Names can be up to 120 characters, usernames 40, email addresses 254, notes 200 and passwords or keys 256; ports are numbers from 1 to 65535, and phone numbers use digits, spaces, brackets, dashes and a leading +. "
    "If something doesn't fit, the box says so before anything is sent, and the portal checks again when it arrives, so nothing half-saved can happen. Students' answers and working aren't limited.")
art("set-work", "Scheduled work: change or cancel, and no duplicates", "parent", "See everything you've set, change its dates or cancel it until it's started; a test can't be set twice while it's still open.",
    "Tests > Scheduled work lists every piece of work set for each child, with its status: scheduled, to do, overdue, in progress, waiting for evaluation or marked. "
    "Until your child starts it, press Change to move its opening or due date, switch between practice and exam conditions, change the note, or cancel it (your child is told). "
    "Once started, handed in or marked it's locked, so nothing changes under your child's feet. "
    "A test from the question bank can't be set again for the same child while it's still scheduled, to do, in progress or waiting for evaluation; once it's marked it can be set again. "
    "Surprise tests and practice on a weak topic are new tests each time, so they're never duplicates.")
art("work-list", "The work behind the charts", "student parent", "Tap a slice of the pie or a number card to see exactly which work it counts.",
    "On My progress (and a child's Progress page), each slice of 'Where the work is' and each number card at the top opens the Work list: a table of the work in that state, "
    "with Start, Carry on, See it or Evaluate it. The tabs along the top switch between To do, Scheduled, In progress, Waiting for evaluation and Marked.")
art("due-reminders", "Due dates and reminders", "student parent", "The desk shows work due in the next two days and anything overdue; the student also gets a notice.",
    "When work has a due date, the student's desk shows 'Due soon' from two days before (today, tomorrow, in 2 days) and 'Overdue' after the date, with Start or Carry on. "
    "The student also gets one notice a day for each of these. Parents see overdue work on Tests > Scheduled work.")
art("same-test-again", "Trying the same test again", "student", "A test that's waiting for evaluation can't be started again until it's marked: try a different one.",
    "If you've handed in a test and it's waiting for evaluation, starting it again shows a message instead: trying different tests helps you learn more. "
    "Once it's marked you can try it again. If you'd started a test and not finished it, Start takes you back to where you left off.")
art("review-today", "Review today", "student parent", "Questions you got wrong come back after 1, 3, 7 and 21 days, a few at a time, until you know them.",
    "Your desk shows Review today: the questions you lost marks on that are due today. Press Start today's review for a short test of just those. "
    "Each one comes back after 1 day, then 3, 7 and 21 days while you keep getting it right; miss it again and it starts over. After 4 right answers in a row it's mastered. "
    "Spacing practice out like this is one of the best-proven ways to remember things for exams.")
art("fix-it", "Fix it: correcting answers after marking", "student parent", "After marking, fix a wrong answer before seeing the full-mark answer, and win back half the marks you lost.",
    "On your results, a question you lost marks on shows Fix it first. Press Fix it, read the feedback and write a better answer. Multiple choice is checked at once; written answers go to a parent to check. "
    "Right this time? You win back half the marks you lost (your first mark stays as it was). The full-mark answer appears after you've tried, or press 'Show me the answer instead' (that question can then no longer be fixed). Each question can be fixed once: opening its Fix it page again shows what happened (sent to a parent, marks won back, or answer shown) and a link back to your results. "
    "Parents: Evaluate work > Corrections to check (also under Action needed): press Right or Not yet; your child is told.")
art("confidence", "How sure are you?", "student parent", "Mark each answer Sure, Not sure or Guess; the portal shows where you were sure but wrong.",
    "Under each question in a test, choose Sure, Not sure or Guess (you don't have to). After marking, My progress lists 'Sure, but not right': these show a misunderstanding, the most useful thing to fix. "
    "'How sure, and how right' compares your confidence with your marks: if Sure answers are often wrong, slow down and check; if Guesses are often right, trust yourself more.")
art("mastery-map", "My topics: green, amber and red", "student parent", "Every topic coloured by how it's going, from the last 30 marked answers in it, with a Practise button.",
    "My progress (and a child's Progress page for parents) shows each subject's topics: green at 75% or more, amber from 50%, red below 50%, grey if not tried yet. "
    "Students press Practise for a short test on that topic; parents press Set practice to set one, due in 3 days. Groupings in the question bank, such as Mixed topics and Practice tests, aren't shown as topics.")
art("exam-technique", "Exam technique: command words and pace", "student", "Tips under each question on what the command word asks for, and a pace guide in timed tests.",
    "When a question starts with a command word, a tip says what it asks for, for example Explain: say what happens and why, using 'because'; Describe: say what happens, no 'why' needed; Calculate: show your working and give the unit. "
    "In timed tests a pace guide shows whether you're on track at about a minute a mark. After marking, 'Where the time went' points out questions that took far longer than their marks.")
art("revision-plan", "Exam dates and the revision plan", "student parent", "Add an exam date and the portal plans short daily revision sessions until then, weak topics first.",
    "On My timetable (students) or a child's Progress page (parents), add the exam's name, date and subject (or All subjects). The plan gives one 20-minute session a day until the exam, "
    "weakest topics first and more often, mixed with the others, and a mixed review the day before. Today's session is on the desk with a Start button. Exam dates and sessions also appear in your calendar app with the calendar link.")
art("flashcards", "Flashcards", "student", "Cards made from your own marked work, starting with what you got wrong.",
    "Open Flashcards from the menu. Say the answer, press Turn the card, then Got it or Not yet (Not yet puts it back at the end). Cards come from your marked work, mistakes first. "
    "They need answers to be shown on this portal; if they're switched off, ask a parent.")
art("display-reading", "Text size, colours, easier reading and read aloud", "student parent admin", "Make the portal bigger, darker, easier to read, or read questions aloud.",
    "Settings > My account > Display and reading: text size (Normal, Large, Larger), mode (same as your device, Light or Dark), colour scheme (six to choose from), letters (Standard, or Easier to read: wider spacing that helps many people with dyslexia), "
    "and Read aloud buttons on questions (on for students unless switched off). Your choices are kept for your account on every device.")
art("week-summary", "This week in 2 minutes", "parent", "A short weekly summary on your home page: what went well, one thing to practise, and something to talk about.",
    "Your home page shows, for the child you're looking at: what went well this week, one thing to practise (with Set a practice on it), and a conversation starter, such as a question they answered well to explain to you. "
    "Once a practice is set, the button reads 'Practice set' with its due date until that practice has been evaluated, so it isn't set twice; the topic's Set practice button on Progress does the same. "
    "Worth a gentle look lists anything unusual: answers given very fast, many blanks, or work late at night. Your child sees the same notes on their own progress page, so it supports rather than spies.")
art("quick-marking", "Marking one answer at a time", "parent", "Mark answers one by one with big buttons: easy on a phone.",
    "Evaluate work > Evaluate one answer at a time shows one answer, the mark scheme and a button for each mark. Choose the mark, add feedback if you like (and, under Where the marks went, "
    "the deductions and a model answer: what a full-mark answer looks like), and press Save and next. "
    "Skip (or swipe left on a phone) leaves it for later. When the last answer of a test is marked, the whole test is marked and your child is told.")
art("claude-limit", "Claude: your family's monthly limit", "parent admin", "Each family can set how many Claude uses a month it allows; parents are warned at 80%.",
    "Settings > Claude API key shows your family's Claude use this month (marking and Ask Claude). Set a monthly limit (0 means none). At 80% your family's parents get a notice; at the limit Claude stops until next month, "
    "and work can still be marked with the spreadsheet. Admins see every family's use on the same page.")
art("calendar-link", "The calendar link", "student parent", "See exam dates, due dates and revision sessions in Google, Apple or Outlook calendar.",
    "Settings > My account > Calendar link > Make my calendar link. Copy the link at once (it's shown only once) and add it to your calendar app as a calendar 'from URL' or 'subscribe'. "
    "Parents get every linked child's dates. Anyone with the link can see these dates, so keep it private; Make a new link or Stop the link turns the old one off.")
art("admin-navigation", "Finding admin pages", "admin", "Admin pages are grouped: Overview, People, Settings, Security and Data.",
    "At the top of every admin page, choose a group (Overview, People, Settings, Security or Data), then a page in that group: for example Security > Error log, or Data > Off-site backups. "
    "The group you're in is highlighted, and on a phone both rows scroll sideways.")
art("health", "Health", "admin", "One page saying what's fine and what needs a look: green, amber or red.",
    "Admin > Health checks backups on this laptop, each off-site destination, the weekly restore test, disk space, the HTTPS certificate, time, email, new problems in the error log and the database. "
    "Each line has an Open button. The Dashboard shows the overall colour. Auditors can see it; only admins can run the restore test from it.")
art("restore-test", "The weekly restore test", "admin", "Once a week the newest backup is opened, as a restore would, and checked.",
    "The portal opens the newest backup in a scratch folder, checks the database (SQLite's own integrity check, accounts and settings) and the keys, and records the result; nothing in the portal changes. "
    "Run it any time from Admin > Backups or Health. If it fails, the error log records why and admins get an urgent notice: make a new backup and check the disk.")
art("error-groups", "Grouping, acknowledging and resolving errors", "admin", "See one line per error code, and mark codes Acknowledged or Resolved.",
    "Admin > Error log > Grouped by error code shows each code once, with how many times it happened, first and last time and the latest message. "
    "Acknowledge a code you know about: it stays listed but no longer counts as new on Health and the Dashboard. Resolve it once fixed: if it happens again it shows as Back again. Auditors can look but not change these.")
art("test-connection", "Testing an off-site destination", "admin", "Check a destination's sign-in and folder without making a backup.",
    "Each set-up destination on Admin > Off-site backups has Test connection. It signs in, opens the folder and counts the portal's backups there. A failure is explained plainly and recorded in the error log.")
art("daily-summary", "The daily summary email", "student parent admin", "One email a day with the day's urgent and important notices, if you choose it.",
    "Settings > My account > Display and reading > Email me one summary of the day's important notices. At 6 pm you get one email listing the urgent and important notices meant for you that day (none if there weren't any). "
    "Security alerts still arrive straight away.")
art("log-retention", "How long the audit log and error log are kept", "admin", "Audit log and error log are kept 182 days (about 6 months) by default, then deleted automatically.",
    "Admin > Security > Sign-in, sessions and alerts > Audit log and error log: 'Keep them for this many days' (30 to 3650; default 182, about 6 months). "
    "Every day, anything older is deleted automatically: whole days of the audit log, so its tamper check still passes, and old error-log entries. Saving a shorter time deletes the older ones at once. "
    "Backups made earlier keep their own copies, so an older log can still be found by restoring a backup on another laptop.")
art("when-things-go-wrong", "When something goes wrong", "student parent admin", "What the portal's messages mean, and what to do next.",
    "If something you typed isn't right, the message says what to change; nothing is saved until it's fixed. If a form was open too long, go back, refresh the page and try again. "
    "If a page says it isn't available to your account, it belongs to someone else or needs other rights: use the menu to go back. "
    "Every message has a × to close it. If something goes wrong on the portal's side, nothing you didn't finish is saved. Students: try again, and tell a parent if it keeps happening. Parents: the admin is told automatically. "
    "Admins: the message points to Admin > Error log, where the technical details are kept.")

SECTIONS = [("Getting started", "shared-information test-ids headings-help colour-schemes student-desk signing-in notices getting-started search when-things-go-wrong form-limits daily-summary browsers signin emailcode twostep codes timezone passwords-who".split()),
            ("For students", "corrections-when work-list due-reminders same-test-again review-today fix-it confidence mastery-map exam-technique revision-plan flashcards display-reading calendar-link tables session-expired who-sees action-needed breadcrumbs notifications idle-signout settings own-email desk my-progress maketest flags rough-work end-early timer exam-mode repeat surprise-student timetable findtests".split()),
            ("For parents", "question-search question-edit upload-checks question-pictures excel-round-trip time-idle upload-confirm tests-in-use progress-analytics scheduled-work evaluate-work child-tabs set-work week-summary quick-marking claude-limit getting-started-parent claude-now timetable-excel find-set-test claude-keys progress-parent marking timers download-claude integrity marks-per-test children settest surprise evaluate progress timetable-parent years years-onoff undo upload time-parent upgrades user-types".split()),
            ("For admins", "portal-general getting-started-admin admin-navigation health restore-test error-log error-groups test-connection delete-backups log-retention backups-contents offsite-onedrive offsite-gdrive backup-plan account-notices offsite-box offsite-remote security-alerts uninstall admin-backups-dr admin-server admin-database admin-rollback admin-users admin-accounts admin-roles admin-passwords admin-blocks admin-audit admin-otp admin-time admin-network admin-firewall admin-email-claude admin-offsite admin-backups admin-upgrades admin-upgrade admin-install admin-autostart".split())]

def section_of(aid):
    return next((name for name, ids in SECTIONS if aid in ids), "More help")

def grouped(arts):
    out = {}
    for a in arts: out.setdefault(section_of(a["id"]), []).append(a)
    order = [n for n, _ in SECTIONS] + ["More help"]
    return [(n, out[n]) for n in order if n in out]

EVERYONE = {"student", "parent", "admin"}          # an article for all three main roles is for every signed-in account


def audiences(caps):
    """Which audiences an account reads (38.0, D38-29). Signed out: 'public' only. Students: their own; parents: parents'; view-only relatives:
    articles marked 'viewer' (never parent actions they can't take); auditors: articles marked 'auditor' (read-only pages, never admin-only help);
    admins: everything for admins, parents and students; god mode: everything. Everyone signed in also reads the signed-out articles."""
    caps = set(caps or ())
    if not caps: return {"public"}
    if "god" in caps: return {"public", "student", "parent", "admin", "viewer", "auditor"}
    if "admin" in caps: return {"public", "student", "parent", "admin", "viewer", "auditor"}
    if "viewer" in caps: return {"public", "viewer"}
    if "audit" in caps: return {"public", "auditor"}
    if "parent" in caps: return {"public", "parent"}
    if "student" in caps: return {"public", "student"}
    return {"public"}


def visible(a, aud):
    r = set(a["roles"].split())
    if r & aud: return True
    return EVERYONE <= r and bool(aud - {"public"})          # everyone's articles: any signed-in audience


def for_role(caps):
    aud = audiences(caps)
    return [a for a in A if visible(a, aud)]

def search(caps, q):
    arts = for_role(caps); words = [w for w in re.findall(r"\w+", (q or "").lower()) if len(w) > 1]
    if not words: return arts
    scored = []
    for a in arts:
        t, s, b = a["title"].lower(), a["summary"].lower(), a["body"].lower()
        score = sum(5 * t.count(w) + 3 * s.count(w) + b.count(w) for w in words)
        if score: scored.append((score, a))
    return [a for _, a in sorted(scored, key=lambda x: -x[0])]

def get(id): return next((a for a in A if a["id"] == id), None)

art("admin-offsite", "Off-site backups: which destination to choose", "admin", "Copies of every backup can go to Box, an SFTP/FTP server, a NAS by SMB, Google Drive or OneDrive; each is set up and switched on separately.",
    "Admin > Off-site backups. Each destination has its own section: Box (a Server-to-Server Box app), a NAS or server by SFTP or FTP, a home NAS by SMB (its username and password), Google Drive and OneDrive (both with a one-time sign-in; your password is never given to the portal). "
    "A destination can only be switched on in Destinations and schedule once it's fully set up; until then the table says what it still needs, with a link to its section. "
    "Each section shows that destination's own last backup in plain words: when it worked, or what went wrong and what to do. The technical details of any failure are kept in Admin > Error log. "
    "Encryption (recommended) uses each destination's own passphrase (at least 12 characters, typed twice) with PBKDF2 and AES (Fernet); keep every passphrase safe, as it's needed to restore. "
    "To recover on a new laptop, use Restore from a backup on the set-up page.")
art("admin-upgrades", "Upgrades and backward compatibility", "admin", "Versioned add-only database upgrades with pre-upgrade backup, row-count verification, automatic rollback and downgrade refusal.",
    "The database records its version (PRAGMA user_version). Each new version only adds tables, columns and settings, never removes them, and settings keep their values (new defaults are only inserted). "
    "Before an upgrade the portal saves a full backup; afterwards it compares record counts for every table, and if any fell it restores the backup and refuses to start. "
    "A program older than the data refuses to start rather than risk damage. The test suite upgrades saved databases from every earlier version (1 to 5) and checks that records, settings and passwords survive. "
    "Run run_tests.bat before rolling out an update.")

art("admin-passwords", "How passwords are stored", "admin", "One-way scrypt hashes with a secret pepper kept outside the database; they can't be decrypted.",
    "Passwords are never stored or encrypted (encryption could be reversed). Each is mixed with a secret 'pepper' key (pepper.key in the data folder, not in the database) using HMAC-SHA256 "
    "and then hashed one way with scrypt (32 MB of memory per guess). A stolen database alone can't be used to check guesses, and nothing can turn a hash back into a password. "
    "Hashes from earlier versions keep working and are upgraded at each person's next sign-in. Backups include pepper.key; keep backups safe (or encrypted), and never delete pepper.key, or every password will need resetting.")
art("admin-roles", "Roles and least privilege", "admin", "Each role can do only what it needs: students their own work, parents their own children, admins settings and parents' and students' accounts.",
    "Students: their own desk, tests, progress, account and help. Parents: only their linked children (results, progress, set tests, surprise tests, passwords), the Question bank, and the portal time. "
    "Admins: settings, security, firewall, audit log, backups, time, certificates and parents' and students' accounts; they can't see children's work or edit questions, "
    "and they can't create admins, give admin rights or change other admin accounts: that is reserved for the super admin in god mode. "
    "Auditors (read-only admins) and Relatives (view-only parents) get even less: see Types of account. "
    "Every refused attempt is logged, and repeated attempts block the account until an admin unblocks it. ACCESS_GUIDE.md (with the program) has the full table of who can open which page and do what.")

art("timetable-parent", "Setting and changing timetables", "parent", "Make, copy, upload or photograph a timetable, check it for clashes, and give it to a child.",
    "Open Timetables. Make a new timetable (empty or a copy), add blocks (tick the days, choose the times, activity and type), or upload Excel: either one row per block "
    "(Day, From, To, Activity, Type) or a grid like the printed sheet (From, To, Monday ... Sunday). Every change is checked: blocks must end after they start, can't go past midnight "
    "and can't overlap; if anything is wrong, nothing is saved and the problems are listed. A photo can be kept with the timetable; with a Claude API key the portal can also read the photo into blocks "
    "for you to check before using. Finally, choose the child and press Give this timetable. The built-in timetable from the photo can't be changed; copy it instead.")
art("admin-autostart", "Starting at boot for every Windows user", "admin", "install_autostart.ps1 (as administrator) runs the portal as a background task at boot, with a locked-down shared data folder.",
    "Run start_portal.bat once, close it, then run install_autostart.bat (right-click > Run as administrator). It first moves a data folder from before version 38 (StudyDesk) into StudentDesk and checks it, copies the data to C:\\ProgramData\\StudentDesk, marks it as machine-wide, "
    "re-protects saved secrets with a key file (Windows' per-user protection can't be read by a background task), restricts the data folder to Administrators and SYSTEM, makes the program folder read-only "
    "for ordinary users (so nobody can change code that runs with system rights), registers the task 'Student Desk portal' (replacing 'Study Desk portal' from earlier versions; upgrades find either name) to start at boot and restart if it stops, and opens the firewall for the home network. "
    "After that, don't use start_portal.bat. uninstall_autostart.ps1 removes the task, stops the portal (it says so if the portal is still running) and keeps the data.")

art("admin-database", "Database check and permanent IDs", "admin", "Every subject, topic, test and question has a permanent ID, and the database checks every link.",
    "Subjects (Y7-CHE), topics (Y7-CHE-T002), tests (Y7-CHE-PT-41, or GEN-000123 for tests made by the portal) and questions (Y7-CHE-Q00015) have permanent IDs. A question keeps its ID in every test and across Excel re-uploads "
    "(the Question UID column), even with different marks. The database refuses links to things that don't exist and removes what belongs to something deleted. Admin > Database check (and python manage.py db-check) "
    "shows whether every link, ID and total is consistent; it also runs at every start.")

art("timers", "Default timers", "parent", "Choose the default timer for each kind of test; change it when setting a test or on the Questions page.",
    "Choose from the list: 1 minute per mark (the timer fits each test), No time limit (the clock still counts up), or a number of minutes from 5 to 180. Open Timers. For quizzes, homework, activity sheets, practice tests and surprise tests choose minutes, 'marks' (1 minute per mark) or 'none'. The portal's defaults are 15 minutes for quizzes, "
    "30 for homework and activity sheets, and 1 minute per mark for practice and surprise tests. When you set a test, type other minutes in the Timer box, or leave it empty for the default; on Surprise test the box takes 0 to 300 minutes, and 0 means no time limit. "
    "Tick 'also use it for ... already in the Question bank' to change existing tests too. A test that has already started keeps the timer it started with.")
art("download-claude", "Downloading questions to add more with Claude", "parent", "Download every year and subject, or one of them, with a 'For Claude' sheet; Claude writes new questions without touching existing ones.",
    "On Questions, choose Every year or a year, Every subject or a subject, and press Download. The file has every question, answer, mark and permanent ID, and a 'For Claude' sheet with a summary "
    "of each section and a prompt to paste. Give the file to Claude with the prompt and the sections you want more questions for; upload Claude's file on Questions. New questions go into new tests; "
    "existing tests, past results and progress are never changed.")
art("integrity", "How your data is kept safe", "parent admin", "Uploads and changes are checked; if anything would be lost or changed, the whole change is cancelled.",
    "Every question upload and every marks upload runs as one change. Afterwards the portal checks that no account, attempt, answer or set test was lost, that the questions of every past or set test are unchanged, "
    "that results only change when marks are uploaded, and that the database check is clean. If anything is wrong, the whole change is cancelled (nothing at all is saved), you're told why, and the admins get an error report. "
    "Uploading a test with an existing code makes a new version: the old one and its results are kept.")
art("admin-rollback", "Rolling back the program or questions; the error log", "admin", "Every upgrade keeps the old program; any test can go back to an earlier version of its questions; problems are recorded in the error log.",
    "Admin > Versions lists saved program versions and every test with more than one version of its questions. 'Use this version' switches a test back (nothing is deleted, results don't change). "
    "To roll back the program, run rollback_portal as administrator on the laptop: it asks for a portal admin's sign-in, puts that program back and restores the data backup made at that upgrade. "
    "Admin > Error log lists every problem with its technical details: server errors, failed off-site backups and sign-ins, uploads cancelled by the integrity check, rollbacks. "
    "Every admin is alerted about serious ones. Reports are deleted automatically after the number of days set on Security (182 by default).")

art("marking", "Marking work with Claude", "parent", "Evaluate > Evaluate work: download the handed-in work as one Excel file, let Claude mark it, upload it back.",
    "Open Marking. Step 1: tick the work to mark (everything waiting is ticked) and press Download: one Excel file with every answer, rough work, the marks available and the mark scheme. "
    "Step 2: upload that file to Claude with the prompt shown (Copy the prompt). Step 3: upload Claude's marked file. Your child sees the marks and feedback, Progress is updated, and the upload is checked: "
    "if anything looks wrong it's cancelled and nothing changes. Quizzes and multiple-choice questions are marked automatically. You can also open any single test from Evaluate > All results to evaluate it on screen.")

art("my-progress", "Seeing your progress", "student", "My progress shows what's waiting, how each subject is going, and what to revise next.",
    "Open My progress. The numbers at the top show what's to do, in progress and waiting for evaluation, and your average. My topics shows every topic in green, amber or red, with a Practise button; "
    "'Sure, but not right' lists answers you were sure of but lost marks on.  The pie shows where all your work is; tap To do or In progress to see that work. "
    "The bars show your average in each subject: green is going well (70% or more), amber is nearly there, red needs more work; tap a bar to open the subject. "
    "Under What's waiting for me, use the buttons All, To do, In progress or Scheduled, then Start or Continue. Under Needs more work, Quiz me on this makes a short quiz on a weak topic, "
    "and Practise my mistakes gives you the questions you got wrong.")
art("progress-parent", "Your child's progress in detail", "parent", "Progress shows where the work is, how your child is doing (with filters), their topics, exam plans and more detail.",
    "Open Progress; with more than one child, choose their tab at the top. The numbers show what's to do, in progress, waiting for evaluation and marked, and the average score: tap a number, "
    "or a slice of 'Where the work is', to list that work. By subject and By kind of test show average scores. 'How your child is doing' has one set of filters (subject, section or topic, dates) "
    "for Strengths and gaps, Marks over time, Recent scores, Subject and section mastery and the Marks breakdown (see 'Reading the progress charts'). 'Evaluate the waiting work' opens Evaluate work; "
    "'Set a surprise test on the weak topics' opens Surprise test. Below: the topics map with Set practice, anything worth a gentle look, exam dates and the revision plan, and in More detail the study calendar, "
    "every topic, the questions where most marks were lost and every section. Overview shows the essentials at a glance.")
art("admin-server", "Starting and stopping the portal", "admin", "start_portal runs the portal in the background; stop_portal stops it (after confirming).",
    "Double-click start_portal.bat. The portal starts in the background, as a web server that phones, tablets and laptops at home can reach. A window shows the addresses for 90 seconds and then closes by itself: "
    "closing it does NOT stop the portal, so nobody can stop it by accident. Starting it again doesn't start a second copy; it just shows the addresses, or says when the portal running is still an older version "
    "than the one installed (then stop it and start it again). To stop the portal, double-click stop_portal.bat and type yes; if it says Windows didn't let it stop the portal "
    "(the portal was started as administrator), right-click stop_portal.bat and choose Run as administrator. "
    "If the portal was installed to start at boot for every Windows user (install_autostart), it runs as a Windows task instead: stop that task as administrator, or run stop_portal.bat as administrator (it stops the task's portal too, once it has checked that the program on the portal's port really is this portal). Stopping the task stops the whole portal. The server's messages go to logs/server.log in the data folder.")

art("settings", "Settings (the gear icon)", "student parent admin", "The gear icon at the top opens one page with every setting you can change.",
    "Press Settings (⚙) at the top of any page. Me: your account, password, 2-step sign-in, sign-in codes and your own email account. Parents also get Family: Claude API key, My children, Timers and the time zone. "
    "Admins also get the portal's settings.")
art("own-email", "Your own email account", "student parent admin", "Emails for you can come from your own Gmail, using a Google App Password that only you know.",
    "Settings > My email account. Enter your Gmail address and a Google App Password (turn on 2-Step Verification in your Google Account, then make one at myaccount.google.com/apppasswords: 16 letters). "
    "The portal then sends your emails (sign-in codes, notices, results) through your own mailbox. The password is stored encrypted and is never shown again, even to admins. "
    "Emails a parent's action causes (for example a test set for a child without their own mailbox) go through that parent's mailbox. Without any of these, the shared portal mailbox is used. "
    "An admin can set up a mailbox for someone who asks (Settings > Email accounts for others).")
art("claude-keys", "Claude API keys for each family", "parent admin", "Each parent uses their own Claude key (or one per child); keys are never shared between families.",
    "Parents: Settings > Claude API key. Save your key (from console.anthropic.com); optionally a different key for one child. Marking with Claude, Ask Claude and reading timetable photos then use your key for your children. "
    "Admins: Settings > Claude keys for parents sets a parent's key on their behalf. The shared portal key is used for a family without its own key only if an admin ticks 'Let families without their own key use the shared portal key'. "
    "Portals upgraded from an earlier version keep using the shared key until each family has its own.")

art("find-set-test", "Finding a test and setting it for a child", "parent", "Find tests shows how often your child did each test; Set this test sends it straight to Set a test.",
    "Open Tests > All tests. Each test shows how many times the chosen child has done it (Times done); use Not tried yet to see what's left. Press Set this test: Set a test opens with that test chosen and shows "
    "how often each of your children did it, when, and the best score. Choose the child (when you have more than one), the timer, practice or exam mode and the dates, then Set the test.")
art("notifications", "Notifications (the bell)", "student parent admin", "The bell at the top shows how many notices you haven't read; urgent and important ones also appear on your home page.",
    "Press the bell at the top of any page; its number is your unread notices, and Mark all as read clears it. Clear all empties your own list (nobody else's). Notices are Urgent (for example a blocked account or a problem), Important (work handed in, tests set, marks ready, backups, upgrades) or Information. "
    "Use the buttons to show one kind, and Mark all as read. Your home page shows only urgent and important notices you haven't read, under Needs your attention. Parents see what their children did on Progress > Activity.")
art("idle-signout", "Signing out after a while", "student parent admin", "If nothing happens for a while you're signed out, with a warning a minute before.",
    "To keep accounts safe on shared devices, the portal signs you out after a period without activity: 30 minutes unless an admin changes it under Admin > Security (god mode is never longer than 10 minutes). "
    "If your session ends for any reason, the page takes you to sign-in and says the session has expired. "
    "A minute before, a message appears: press Stay signed in to carry on. Test answers are saved as you go, so nothing is lost.")
art("admin-backups-dr", "Backups, disaster recovery and upgrades", "admin", "The Dashboard shows backups and which off-site destinations are on; upgrades keep all data.",
    "Dashboard > Backups and disaster recovery shows the local backups, which off-site destinations are switched on, and a warning if the last off-site backup didn't reach one of them. "
    "Off-site backups opens Admin > Off-site backups, where each destination (Box, SFTP/FTP, NAS by SMB, Google Drive, OneDrive) is set up in its own section, then switched on. "
    "To recover on a new laptop, install the portal and use 'Restore from a backup' on the set-up page. "
    "Upgrades never delete settings, progress, questions or answers: a backup is made first, the data is only added to and checked, and the previous program is kept so it can be rolled back.")

art("action-needed", "Action needed", "student parent admin", "What you need to do now is listed first, on your home page, in Notifications and on the bell.",
    "Students see tests to start or finish (urgent when due). Parents see work waiting to be marked and tests a child hasn't handed in by the due date. Admins see the temporary failsafe admin to delete, "
    "blocked accounts and problems in the error log. Each item has a Go button. Notices about upgrades and the database are shown to admins only.")
art("claude-now", "Marking with Claude straight away", "parent", "Mark with Claude now sends the answers to Claude and saves the marks at once.",
    "On a test's page, or on Evaluate > Evaluate work (tick the work), choose the Claude key and press Mark with Claude now. Automatic uses the child's own key if you saved one, else your key "
    "(and the shared key only if an admin allows it). Claude marks every answer against the mark scheme; the marks, feedback and model answers are saved straight away and Progress is updated.")
art("uninstall", "Uninstalling and deleting everything", "admin", "uninstall_portal (as administrator) removes the portal and permanently deletes all its data.",
    "Right-click uninstall_portal.bat > Run as administrator. It asks for a portal admin's username and password and for the word PURGE, then stops the portal (if it's still running after that, nothing is deleted and it tells you how to stop it), removes the start-up task and firewall rule, "
    "deletes all data (accounts, results, questions, backups, settings) and finally the program folder. If anything couldn't be deleted, it lists what's left instead of saying everything was removed. Nothing can be recovered afterwards, except off-site copies you made yourself.")
art("breadcrumbs", "Finding your way: breadcrumbs", "student parent admin", "The line under the top bar shows where you are, for example Home › Tests › Timers.",
    "Click any part of it to go back up. The top bar's left side has your work; the right side has the bell, Settings, Help, your name and Sign out.")
art("timetable-excel", "Downloading a timetable as Excel", "parent", "Download as Excel (with colours) gives the printable weekly grid plus a list you can edit and upload.",
    "On Timetables, press Download as Excel (with colours). The Timetable sheet looks like the printed sheet, with the same colours; the Blocks sheet has one row per block. "
    "To change the timetable, edit the Blocks sheet and upload the file on Timetables.")

art("security-alerts", "Who gets security alerts", "admin", "Alerts go to every parent and admin who has an email address on their account.",
    "Switch alerts on under Admin > Security > Alerts. There's nothing else to add: every active parent and admin with an email address on their account receives them, through their own mailbox if they set one up, otherwise the shared one. "
    "Every email the portal sends starts with the subject prefix set in Shared email and Claude (normally [Student Desk]).")

art("who-sees", "Which notifications you see", "student parent admin", "Everyone sees only the notifications meant for them, sorted by importance.",
    "Students see notices about their own work. Parents see notices about their own children and their family. Admins see the portal's own notices (upgrades, backups, security, errors) but not children's work. "
    "Each notice is marked Urgent, Important or Information, and labelled Your work, About a child, Family or Portal. Mark all as read clears the bell for you only.")

art("session-expired", "When your session expires", "student parent admin", "After a while without activity, or if your session ends for another reason, you're taken to the sign-in page.",
    "The sign-in page then says your session has expired; sign in again to carry on. Answers are saved as you go. Admins set how long people can be inactive under Admin > Security (Idle sign-out); the default is 30 minutes.")
art("offsite-remote", "Off-site backups to a NAS by SFTP or FTP", "admin", "Copies can go to a NAS or server by SFTP or FTP, with a username, password and port.",
    "Admin > Off-site backups > SFTP / FTP. Choose SFTP (secure, recommended) or FTP, enter the server name or address, the port (22 for SFTP and 21 for FTP unless your NAS uses another), "
    "the username and password (stored encrypted) and the folder. Tick FTP over TLS if your NAS supports it. Saving switches it on once everything is filled in; press 'Back up off-site now' to test it.")

art("offsite-box", "Off-site backups to Box", "admin", "Backups can go to a Box folder through a Server-to-Server Box app, alongside any other destination.",
    "1. In the Box Developer Console (app.box.com/developers/console) choose Create Platform App > Custom App > Server Authentication (Client Credentials Grant). "
    "2. Under Configuration set App Access Level to App Access Only, tick the scope 'Write all files and folders stored in Box', and save. Copy the Client ID and Client Secret. "
    "3. Ask your Box admin to authorise the app (Admin Console > Integrations > Platform Apps Manager > Add App, using the Client ID); the Enterprise ID is under General Settings. "
    "4. In Box, create a folder for the backups, open Share > Invite people and invite the app's service account (its address is under General Settings > Service Account Info, like AutomationUser_..._@boxdevedition.com) as Editor. "
    "The folder ID is the number at the end of the folder's web address (app.box.com/folder/123456789). "
    "5. In the portal: Admin > Off-site backups > Box. Enter the Client ID, Client Secret (stored encrypted), Enterprise ID and folder ID and press Save settings: Box is then switched on, alongside any other destination. Press Back up off-site now to test. "
    "Every destination keeps the backups made within your off-site retention period (182 days by default); older ones are removed automatically. Encrypted backups stay encrypted in Box.")

art("backup-plan", "Backup destinations and schedule", "admin", "Backups stay on the laptop and can also go to several off-site places at once, each with its own passphrase.",
    "Admin > Off-site backups > Destinations and schedule. Backups on this laptop are always on: by default one a day, deleted after 90 days (about 3 months), in the data folder's 'backups' folder unless you give another full Windows path (for example D:\\StudentDesk backups). "
    "Off-site: set each destination up in its own section first (Box, SFTP/FTP, NAS by SMB, Google Drive, OneDrive). A destination that isn't fully set up can't be switched on: the table says what it still needs and links to its section. "
    "Once it's set up, tick it; each backup then goes to every destination that's switched on. Give a destination a passphrase (at least 12 characters, typed twice) to encrypt its copies; each can have its own, so keep them all safe. "
    "Off-site copies run daily from 02:00 by default and are deleted after 182 days (about 6 months); admins change all of these. Press Back up off-site now to test every switched-on destination at once: each section then shows its own result. "
    "If a destination stops working, its section says what went wrong in plain words and what to do; the technical details are in Admin > Error log. Manual backups and the newest three are never deleted automatically.")
art("account-notices", "Telling people about changes to their account", "admin", "People are told by email and text when their account is created or changed (never their password).",
    "When an admin creates, changes, renames, switches off or unlocks an account, or a parent changes a child's details, password or year, the person gets an email (and a message on their sign-in code channel, if they set one up). "
    "Admins switch this on or off at the top of Admin > Users.")

art("tables", "Sorting and resizing tables", "student parent admin", "Click a column heading to sort a table; drag its edge to make it wider.",
    "Click any column heading (for example on Results or Find tests) to sort by it; click again to reverse the order. Numbers, dates and words sort correctly. Drag the right edge of a heading to resize that column. "
    "Dates and times show the year, month, day, time and the portal's time zone (for example GMT or BST).")

art("offsite-onedrive", "Off-site backups to OneDrive", "admin", "Backups can be uploaded straight to OneDrive with Microsoft Graph, after a one-time sign-in.",
    "1. Sign in at entra.microsoft.com (or portal.azure.com) with the Microsoft account that owns the OneDrive, open App registrations > New registration, name it Student Desk, choose 'Personal Microsoft accounts' (or your account type) and register. "
    "2. Under Authentication, set 'Allow public client flows' to Yes and save. Under API permissions, add Microsoft Graph > Delegated > Files.ReadWrite and offline_access. 3. Copy the Application (client) ID. "
    "4. In the portal: Admin > Off-site backups > OneDrive. Paste the ID, choose the account type and folder, press Save settings, then Sign in to Microsoft. Go to the address shown, enter the code, sign in and allow access, then press I've signed in. "
    "OneDrive is then switched on in Destinations and schedule; press Back up off-site now to test. The portal never sees your Microsoft password, uploads large backups in pieces, and removes copies older than your retention period.")
art("offsite-gdrive", "Off-site backups to Google Drive", "admin", "Google Drive needs a Google OAuth client, then a one-time sign-in, both in the one Google Drive section.",
    "In the Google Cloud console create a project, switch on the Google Drive API, set up the OAuth consent screen and create an OAuth client of type 'TVs and Limited Input devices'. "
    "On Admin > Off-site backups > Google Drive, step 1: enter the client ID and secret and press Save settings. Step 2: press Sign in to Google Drive, open the address shown on another device, enter the code, allow access, and press I've approved it. "
    "Google Drive is then switched on in Destinations and schedule. Until the client ID and secret are saved, the sign-in button is greyed out. 'Sign out and switch off' removes the sign-in and stops backups to Google Drive.")
art("backups-contents", "What a backup contains", "admin", "Every backup holds the database, pictures, certificates, the keys, the audit log and error reports.",
    "Each backup zip contains the database (accounts, questions, tests, answers, marks, timetables, notifications, settings), pictures, HTTPS certificates, the keys that unlock stored secrets, "
    "the tamper-evident audit log (sign-ins, security events, changes) and the error log. The server log is left out. Treat backups like passwords; off-site copies with a passphrase are encrypted.")


# ---------------------------------------------------------------- version 36: articles rewritten for today's rules, and new ones
def _put(id, title, roles, summary, body):
    for a_ in A:
        if a_["id"] == id: a_.update(title=title, roles=roles, summary=summary, body=body); return
    art(id, title, roles, summary, body)


def _more(id, extra):
    for a_ in A:
        if a_["id"] == id: a_["body"] = a_["body"].rstrip() + " " + extra; return


_put("signin", "Signing in and passwords", "student parent admin", "Sign in with your username and password. Forgotten it? Reset it by email, or ask an adult or the admin.",
    "Sign in with the username and password you were given. To change your password, open My account and press Change my password: you always type your current password first. "
    "Forgotten it? On the sign-in page choose 'Forgot your password? Reset it by email': you get a link and a 6-digit code, and can then choose a new password without the old one. "
    "A parent can also set a new password for a child (My children), and an admin for parents and students. "
    "A new account may first need activating with the link and code in its activation email. After too many wrong passwords the account locks for a few minutes.")
_put("twostep", "2-step sign-in (authenticator app)", "student parent admin", "A code from an app on your phone as well as your password. Always needed away from home; at home only if an admin chose it.",
    "2-step sign-in means a thief who learns your password still can't get in without your phone. "
    "Away from home (from the internet) it's required: you can't sign in from outside without it, and once it's on you always type the code there. "
    "At home (on the home network) the code isn't asked for by default, even when 2-step sign-in is on. An admin can choose 'Ask at home too' for you or for everyone. "
    "To set it up: My account > 2-step sign-in > Set up 2-step sign-in. Open Authy, Google Authenticator, Microsoft Authenticator or another authenticator app, add an account, "
    "scan the QR code on the page (or type the key instead), then type the 6-digit code the app shows. Save the recovery codes somewhere safe: each one works once if you lose your phone.")
_put("twostep-home", "2-step sign-in at home and away (admins)", "admin", "Admins choose, for each person or for everyone, whether the 2-step code is asked for on the home network.",
    "Away from home the code is always needed once a person has 2-step sign-in, and people without it can't sign in from the internet at all. "
    "At home the portal skips the code by default. Admin > Users > 2-step sign-in at home sets the portal default (don't ask, or ask at home too); tick 'Apply to every account' to clear individual choices. "
    "Each person's own section on Admin > Users has the same choice: Portal default, Don't ask at home, or Ask at home too. Every change is in the audit log. "
    "'Home' means a private home-network address. A request that reaches the laptop through a proxy the portal wasn't told to trust counts as the internet, so the code is asked for.")
_put("emailcode", "Signing in with a code sent by email", "student parent admin", "No password to hand? Get a 5-digit code by email instead.",
    "On the sign-in page, choose 'Email me a sign-in code', type your username or email address, and type the 5-digit code from the email (it lasts 10 minutes, works once, and stops after 5 wrong tries). "
    "From outside the home you also need the code from your authenticator app. Signing in this way doesn't let you change your password without the old one: "
    "to replace a forgotten password, use 'Reset it by email' instead. If the portal's email isn't set up, the page says so and asks you to contact the administrator.")
_put("forgot-password", "Forgotten password: reset it by email", "student parent admin", "A link and a 6-digit code by email let you choose a new password without the old one.",
    "On the sign-in page choose 'Forgot your password? Reset it by email' and type your username or email address. Whether or not an account matches, you see the same message, so nobody can use the page to find accounts. "
    "If it matches an active account with an email address, an email arrives from the portal with a link and a 6-digit code. Open the link, type the code and your new password twice. "
    "The link and code work once, for 30 minutes; after 5 wrong codes they stop working. Asking again makes the older email stop working. "
    "Every other device signed in to your account is signed out. If the portal's email isn't set up, the page asks you to contact the administrator, who can set a new password and tell you it in person. "
    "If the account was blocked or switched off after the email was sent, the link says 'This account can't be used right now' and your code isn't used up: once a parent or the admin unblocks it, the same email works until it runs out.")
_put("account-activation", "Activating a new account", "student parent admin", "New accounts get an activation email: open the link, type the code, choose your own password.",
    "When an admin creates an account and the portal's email works, the person gets an activation email with a link and a one-time 6-digit code. "
    "Until it's activated, the account can't sign in. Open the link, type the code, then choose your own password: you don't need the password the admin typed. "
    "That last step works once and only for 10 minutes. The link and code last 48 hours; 'New account? Get a new activation email' on the sign-in page (or the admin, on Admin > Users) sends a new one, and the old one stops working. "
    "If the account is blocked or switched off before you finish, the link says 'This account can't be used right now' and nothing is saved. "
    "When the portal's email isn't set up, the admin gives you your username and password in person instead. If they ticked 'Ask them to choose their own', "
    "the portal asks for a new password straight after you sign in with it (you don't type it a second time).")
_put("passwords-who", "Who can change whose password", "student parent admin", "You change your own (typing the current one); parents reset their children's; admins reset parents' and students'. Nobody can see a password.",
    "Everyone can change their own password under My account, typing the current one first (forgotten it? use 'Reset it by email'). Parents can set or reset the password of their own linked children (My children). "
    "Admins can set or reset parents' and students' passwords (Admin > Users), but not other admins'. Only the super admin, in god mode, can reset an admin's password. "
    "There are two ways. 'Set this password' sets the one you type; tell the person it in a safe way. 'Set a random password' sets a strong one that nobody ever sees, including you: "
    "it is never shown, emailed, logged or kept anywhere except as a hash, so it needs the person's email address and the portal's email. "
    "Either way, if the person has an email address, they get an email with a link and a one-time code (never the password) so they can choose their own without knowing the current one. "
    "The link and code work once, for 24 hours, and stop working as soon as a new password is saved or anyone sets another one. "
    "'Ask them to choose their own at the next sign-in': when ticked, signing in with the password you set goes straight to choosing a new one, without typing the old one again; "
    "when not ticked, they can keep using it. "
    "Passwords are stored only as one-way, salted and peppered hashes. No page, export, log or god-mode screen can show a password or its hash.")
_put("password-set-link", "Choosing your own password after someone set one for you", "student parent admin", "Open the emailed link, type the 6-digit code, then choose your own password. You don't need the current one.",
    "When a parent or the admin sets a new password for you, an email arrives with a link and a 6-digit code. The email never contains a password. "
    "Open the link, type the code, then type your new password twice. It must be different from the one that was set for you. "
    "The link and code work once, for 24 hours; after 5 wrong codes they stop working, and they also stop working once you choose a password another way or someone sets a newer one. "
    "After you type the code you have 10 minutes to choose the password; if that runs out, type the code again. Choosing your password signs out every other device. "
    "No email? Sign in with the password you were given. If you're asked to choose your own straight away, you don't need to type the old one again.")
_put("password-security", "How passwords are protected", "admin", "One-way hashes only; no way for anyone, including god mode, to read a password or its hash.",
    "Passwords are hashed one way (scrypt, salted, with a secret pepper kept outside the database). They can't be turned back into the password. "
    "No page, download, CSV, Excel file, audit or error log shows a password or a hash, and that includes god mode. Values typed into password boxes are removed from the audit log, the error log and the server log. "
    "Backups contain the hashes and the keys that guard them, so downloading a backup always encrypts it with a passphrase you choose (.sdbk).")
_put("own-email", "Your own email account", "student parent admin", "Your own mailbox settings and app password, kept private. The portal's automatic emails never use it.",
    "Settings > My email account keeps your own mailbox: its address, server, sender name and an app password (for Gmail, a 16-letter Google App Password from myaccount.google.com/apppasswords). "
    "The app password is stored encrypted and is never shown again. Leave the password box empty when you save to keep the saved one. 'Send a test email through this mailbox' checks it works. "
    "Emails the portal sends by itself (activation, sign-in codes, password resets, alerts, notices and results) always come from the portal's own mailbox that an admin sets up, never from yours. "
    "Children: when you change your email settings, your parents get an email listing what changed (never the values).")
_put("email-permissions", "Whose email settings you can change", "student parent admin", "Your own; parents also their linked children's; admins parents' and students' settings but never their app password.",
    "Everyone can change their own email settings and app password. Parents can change their own and their linked children's, app password included, but not other children's, other parents' or admins'. "
    "Students can change only their own. Admins can change parents' and students' address, server, port, security and sender name, but can't see, add, replace or remove their app password; saving keeps it as it is. "
    "Each admin's own email settings and app password are private to that admin: other admins are refused (403) and don't see them listed. Every refusal is in the audit log.")
_put("generic-email", "The portal's own mailbox (admins)", "admin", "One portal-wide mailbox sends every automatic email. Any admin can set it up, test it and replace its app password.",
    "Admin > Shared email and Claude holds the portal's own mailbox: mail server, port, security (SSL/TLS or STARTTLS; no encryption only for a relay on this laptop), username, sender address, sender name and app password. "
    "Any admin can change it, test it, or replace the app password (it's write-only: never shown again). Each change is recorded in the audit log with the names of the fields changed, never their values. "
    "Every automatic email comes from here: activation, sign-in codes, password resets, children's email-change alerts, notices, results and security alerts. Nobody's personal mailbox is ever used instead. "
    "Until it's complete, the page says what's missing, and people who ask for a code or a reset are told to contact the administrator.")
_put("error-review", "Reviewing the error log", "admin", "Mark one entry resolved, or resolve every entry matching your filters at once, after seeing the exact number.",
    "Admin > Error log > Review queue lists failed operations and system errors from the last 7 days that nobody has resolved: the same number the Dashboard and Health show. "
    "Press Mark resolved on an entry to resolve just that one (the count drops by one). 'Resolve all' resolves every open entry matching the filters you've chosen, or the review queue if you haven't chosen any: "
    "a confirmation shows the exact number first, and if the list changed meanwhile nothing happens until you confirm again. Each resolved entry records who resolved it and when, and a batch adds one summary line to the audit log. "
    "Filter by Review (open or resolved) to see either. Resolving a whole error code in 'Grouped by error code' resolves each of its entries; if it happens again it shows as back again. Auditors can look but not resolve.")
_put("log-search", "Searching the audit log and the error log", "admin", "Type any words; combine with dates, account, type and review status; Clear filters starts again.",
    "Both logs have a Search box. It finds the words anywhere in the message, technical summary, page, account, type of action and code, ignoring capitals. "
    "Characters such as %, _, quotes and backslashes are matched exactly as typed. Combine it with dates, account, type, address or review status, then press Show. "
    "Moving between pages, downloading the CSV and resolving entries all keep your filters. 'Clear filters' goes back to the default view.")
_put("offsite-remove", "Switching off or removing an off-site destination", "admin", "Unticking a destination, or Remove, deletes everything it stored; its status becomes Not set up.",
    "Admin > Off-site backups. Unticking a destination that was on and pressing Save settings switches it off and deletes everything the portal stored for it: IDs, encrypted secrets, sign-ins and tokens, folder, account, passphrase, last result and last error. "
    "Each destination's section also has 'Remove ... and clear its settings'. Copies already at the destination aren't touched; keep their passphrase if they were encrypted. "
    "Only destinations that are switched on and fully set up show Ready and appear in Copies off-site; the portal refuses any other."
)
_more("offsite-onedrive", "If signing in or testing doesn't work, the reason and Microsoft's error code (for example AADSTS70000) stay in a red box in the OneDrive section, with secrets removed, until a sign-in or test works or you press Dismiss.")
_more("offsite-gdrive", "If signing in or testing doesn't work, the reason and Google's error code (for example invalid_grant) stay in a red box in the Google Drive section, with secrets removed, until a sign-in or test works or you press Dismiss.")
_more("question-search", "It's the 'Search question bank' tab of Question bank; the breadcrumb at the top shows Parent portal > Question bank > Search question bank.")
_more("error-log", "See also: Reviewing the error log, and Searching the audit log and the error log.")
_more("admin-audit", "The Search box looks through account, type, action, details, page and address; results come 100 to a page, and Clear filters starts again.")
_more("backup-plan", "Unticking a destination that's on removes its settings too (see Switching off or removing an off-site destination).")
_more("backups-contents", "Downloading a backup from Admin > Backups always encrypts it with a passphrase you choose (.sdbk).")


# version 36: the new articles sit in the sections people look in
for _name, _ids in SECTIONS:
    if _name == "Getting started": _ids += ["forgot-password", "account-activation", "email-permissions"]
    if _name == "For admins": _ids += ["twostep-home", "password-security", "generic-email", "error-review", "log-search", "offsite-remove"]
    if _name == "Getting started": _ids += ["password-set-link"]          # version 37: choosing your own password after someone set one for you


# version 38 (R1): reasons for lost marks, model answers, one review page for every way of marking, past attempts and the confidence choices
_put("deductions", "Where the marks went", "student parent", "Each mark lost can have its own reason, so it's clear what to do differently next time.",
    "When work is marked, each mark lost can come with a short reason, such as '-1: no units given'. Students see them on their results under each question, in a box called Where the marks went, "
    "with the feedback and, once you've tried Fix it (or got full marks), the model answer. "
    "Parents type them on the review page, one line for each mark lost, like -1: no units given (−1, 1 mark - … and -0.5 | … work too). Together they should come to the marks lost; "
    "if they come to more than the question is worth they aren't saved and the page says why, and if they don't match the marks lost you're warned. "
    "Claude adds them too, whether it marks straight away or through the Excel file. Changing a mark without giving new reasons sets the old ones aside; they stay in the marking history.")
_put("review-page", "The review page: one place for every marking", "parent", "Every way of marking ends up on the same page, where you can check it, change it and see its history.",
    "Evaluate > All results > open any piece of work. Whether it was marked automatically (multiple choice), by Claude straight away, from Claude's uploaded Excel file, one answer at a time or by you, "
    "the marks, feedback, reasons for lost marks and model answers are all here, with a label on each answer saying how it was marked and how sure your child said they were. "
    "Change anything and press Save marks and feedback: only what you changed is saved, marked as yours, and your child sees the newest marking (if nothing changed, nothing is saved). "
    "Marking history lists each marking with when, how, by whom and the score; open 'Marks then' to see each question's marks and reasons at that time. Earlier markings are kept, never overwritten. "
    "'Attempt 2 of 3' counts only work handed in; unfinished work shows as Unfinished. View-only relatives see the same page without the boxes and buttons.")
_put("past-attempts", "Past attempts", "student", "Find and look back at every piece of work you've handed in.",
    "Past attempts (in the menu) lists everything you've handed in, newest first: the date, the work, the subject, which attempt it was (for example 2 of 3: only handed-in work counts), your mark and its status. "
    "Search for words in a title, an ID such as ATT-20261214-M9P4, a question or your answer; when your results are shown to you, the search also looks through feedback, model answers and the reasons for lost marks. "
    "Filter by subject, type, status and dates. Open any row to see your answers, marks, feedback and where the marks went, whichever way the work was marked. Only your own work is ever listed.")
_put("confidence-admin", "Changing the 'How sure are you?' choices", "admin", "Admin > General settings: rename the choices, add your own (up to 8) or hide one.",
    "Admin > General settings > 'How sure are you?' choices. Each row is one choice students see under every question. Type a new name to rename it, use an empty row to add one, or tick Hide to stop offering it. "
    "Choices are never deleted: a hidden one isn't offered or accepted any more, but answers that used it still show its name, and the progress charts keep counting them. At least one choice must stay visible. "
    "Names can be up to 30 characters, without commas or colons. Every change is in the audit log.")
_more("confidence", "The choices are Sure, Not sure and Guess unless an admin has renamed them or added others (Admin > General settings). Whoever marks your work sees what you chose, so they can see where you were unsure.")
_put("excel-round-trip", "Evaluating offline with Claude (Excel)", "parent", "Download the work as Excel, let Claude mark it at claude.ai, and upload the file back.",
    "A single attempt downloads as <test ID>_<attempt ID>_<subject>_<type>.xlsx (types: TST practice test, QUZ quiz, HWK homework, ACT activity, SUR surprise test). The How to use sheet has the prompt for Claude; "
    "the Details sheet lists the IDs. On the Evaluation sheet every row carries the test ID, attempt ID, student ID and question ID, the question, the mark scheme, the answer, the rough work, whether there's a drawing "
    "(open the work in Student Desk to see it), how sure your child was and whether they flagged it. Claude fills the yellow columns: Marks awarded, Feedback, Model answer and Mark deductions "
    "(one line for each mark lost, like -1: no units given). When you upload it, every row is checked first: if an ID doesn't match one of your children's attempts, a mark isn't a number or is more than Max marks, "
    "the reasons add up to more than the question is worth, or a question is marked twice, nothing is changed and each problem is listed with its row. Otherwise everything is saved together as one marking. "
    "Rows with no mark are left unmarked, and an empty Feedback, Model answer or Mark deductions cell keeps what's already there. Files downloaded before version 38 can still be uploaded.")
_more("evaluate", "Claude's reasons for each lost mark go in the Mark deductions column; after uploading, check or change anything on the work's review page (see The review page).")
_more("marking", "The file also has a column for Claude's reasons for each lost mark (Mark deductions), and your child's rough work and confidence are in their own columns, so Claude can use them.")
_more("claude-now", "Claude also gives a reason for each mark lost; reasons that add up to more than the question is worth are left out. Check or change anything afterwards on the work's review page.")
_put("quick-marking", "Marking one answer at a time", "parent", "Mark answers one by one with big buttons: easy on a phone.",
    "Evaluate work > Evaluate one answer at a time shows one answer, the mark scheme and a button for each mark. Choose the mark, add feedback if you like, and, under 'Where the marks went, and a model answer', "
    "the reason for each mark lost (like -1: no units given) and what a full-mark answer looks like. Press Save and next. Reasons that add up to more than the question is worth aren't saved, and the page says why. "
    "Skip (or swipe left on a phone) leaves it for later. When the last answer of a test is marked, the whole test is marked and your child (and only their own parents) are told.")
_more("rough-work", "Rough work has its own column in the Excel file for Claude, and a drawing is noted there too; whoever marks the work sees both on the review page.")
_more("fix-it", "Under the feedback, Where the marks went lists the reason for each mark lost, which helps you write a better answer.")
for _name, _ids in SECTIONS:
    if _name == "For students": _ids += ["past-attempts", "deductions"]
    if _name == "For parents": _ids += ["review-page"]
    if _name == "For admins": _ids += ["confidence-admin"]


# version 38 (R2): where requests come from, access modes, the browser check, rate limits, detectors, security feed, Under attack, recovery
_put("access-modes", "Where each account can be used", "parent admin", "Each account is either for the home network only, or for home and the internet (with 2-step sign-in).",
    "Every account has an access mode. Home network only: it works on the laptop and on devices inside the home network range, and is refused from the internet and through the Cloudflare Tunnel. "
    "At home and from the internet: it also works from outside, but only with 2-step sign-in (an authenticator app). New accounts are home only unless an admin chose otherwise on Admin > Firewall (New accounts can be used). "
    "Admins change any student, parent or admin on Admin > Users; parents change their own children on My children. A sign-in to a home-only account from the internet is refused with the same message as a wrong password, "
    "so an attacker can't tell which accounts exist, and repeated tries block that address for a while. A device already signed in that moves outside the home network is signed out.")
_put("home-range", "The home network range", "admin", "Admin > Network > Home network: which addresses count as home (192.168.0.0/16 unless you change it).",
    "Addresses inside the home network range count as home: no authenticator code is needed there and home-only accounts work. Everything else counts as the internet, and so does everything that arrives through the Cloudflare Tunnel, "
    "whatever it claims. Give one or more private ranges, for example 192.168.4.0/24 (the page suggests the laptop's own network). A narrower range keeps out other devices on big shared networks. "
    "The portal refuses a range that would put your own address outside it, so you can't lock yourself out, and the laptop itself (http://127.0.0.1) always works. Public addresses can't be added. "
    "Forwarding headers such as X-Forwarded-For are never trusted on the home-network port, so nobody on the internet can pretend to be at home.")
_put("cloudflare-tunnel", "Cloudflare Tunnel set-up", "admin", "The safest way to use the portal from outside: no open router ports, and the portal knows every visitor is on the internet.",
    "1. On Admin > Network, choose Cloudflare Tunnel and note the tunnel port (5081 unless you change it). The portal listens there on this laptop only (127.0.0.1), separately from the home-network port, and treats everything arriving there as the internet. "
    "2. In the Cloudflare dashboard (Zero Trust > Networks > Tunnels), create a tunnel, install cloudflared on this laptop with the command Cloudflare shows, and add a public hostname whose service is http://127.0.0.1:<tunnel port>, never the home-network port. "
    "3. Visitors get HTTPS from Cloudflare, and the portal marks its cookies Secure on the tunnel. To encrypt the hop from cloudflared to the portal too, get the internet certificate and tick 'HTTPS to cloudflared' on Admin > Network: "
    "the service is then https://127.0.0.1:<tunnel port>, with the origin server name set to your domain. 4. In Cloudflare, switch on Bot Fight Mode, add a rate-limiting rule for /login (for example 20 requests a minute per address), "
    "and consider Cloudflare Access for adults' accounts. 5. Give every account that should work outside the home the 'At home and from the internet' access mode and 2-step sign-in. "
    "If cloudflared still points at the home-network port, Admin > Network shows a warning and those requests are treated as the internet, not as home.")
_put("browser-check", "The quick browser check", "student parent admin", "From the internet, sign-in, code and reset forms do a short calculation in your browser first.",
    "When you sign in, ask for a code or reset a password from outside the home, your browser solves a small puzzle before the form is sent. It takes under a second on a phone and needs JavaScript; you don't have to do anything. "
    "It makes guessing passwords slow and expensive for computers trying thousands of times. On the home network it isn't asked for, unless there have been several wrong passwords from your device or an admin switched it on. "
    "If you see 'The quick browser check didn't finish', wait a moment and press the button again.")
_put("rate-limits", "Slow down: too many tries", "student parent admin", "Pages for sign-in, codes, search, uploads, downloads and Claude have a limit on how often they can be used.",
    "If one device uses the sign-in, code, search, upload, download or Claude pages much faster than a person would, the portal answers 'Slow down' and says how many seconds to wait. Normal use never reaches the limits. "
    "Admins can see and change these on Admin > Security > Under attack; the laptop itself is never limited.")
_put("under-attack", "Under attack", "admin", "Admin > Security > Under attack: live numbers, strict mode, maintenance mode, the detectors, signing everyone out and blocks.",
    "The portal protects itself automatically: it asks for the browser check, slows down floods, and blocks an address for 15 minutes, then 1 hour, then 24 hours if it keeps coming back within a week. "
    "During credential stuffing (many wrong sign-ins from many addresses) it switches strict mode on for 30 minutes. On Under attack you can: see failed sign-ins and blocks in the last 10 minutes; switch strict mode on "
    "(rate limits halved, a harder browser check for everyone from the internet) for a time or until you switch it off; switch maintenance mode on (only admins and the laptop can use the portal); switch any detector or the "
    "browser check off or on; sign out every other device; block an address or range (for a time, or until removed), make an automatic block permanent, or lift a block. Auditors see this page without the buttons. "
    "Nothing automatic ever blocks the laptop, blocks a home address because of an internet-only rule, or locks a family member out at home.")
_put("security-feed", "The security feed", "admin", "Admin > Security > Security feed: everything the portal did to protect itself, and what admins changed.",
    "Each row is one event: when, the kind (sign-in attacks, scanner probes, blocks, rate limits, strict mode, configuration warnings and more), how serious it is, what happened, the address, the account and whether the portal "
    "did it automatically or an admin did. The same event within 10 minutes is counted on one row (x5) instead of repeated. Filter by kind, severity, automatic or manual, not reviewed yet, or search. "
    "Tick rows and mark them as reviewed (with an optional note), or as a false positive, which also lifts the automatic block they caused, for example when a family phone was blocked by mistake.")
_put("security-recovery", "Recovering after an attack", "admin", "Admin > Security > Recovery: a checklist to put things back to normal, and the incident timeline.",
    "Work down the checklist: review the security feed; lift automatic blocks (those more than an hour old first, or all); end strict mode and maintenance mode; unlock accounts locked by wrong passwords from the internet; "
    "if an account may have been used by someone else, change its password and sign everyone out; if a backup copy or the data folder may have been seen by someone else, rotate the session key (type ROTATE): every other device is "
    "signed out and old sign-in cookies stop working. Finally check the audit log and make a fresh backup. The incident timeline shows automatic and manual actions together for the last 1 to 90 days.")
_put("admin-blocks", "Security blocks and alerts", "admin", "Suspicious activity blocks an address for a while (longer each time); admins are emailed once, not flooded.",
    "The portal blocks an address after repeated wrong passwords, probes by hacking tools, floods of requests, repeated forged forms or repeated sign-ins to home-only accounts from the internet, and blocks an account after repeated "
    "attempts to open pages it isn't allowed to (such as another family's child) or repeated wrong 2-step codes. Address blocks last 15 minutes, then 1 hour, then 24 hours for an address that comes back within a week; "
    "only an admin makes one permanent (Admin > Security > Under attack). Lift blocks on Under attack, Recovery or Firewall; unblock accounts on Admin > Users. "
    "Alerts go to admins (and, for an attack on one account, to that account's owner), at most once every 10 minutes for the same thing; repeats are counted in the security feed. "
    "The laptop itself (localhost) is never blocked, and manage.py unban-all on the laptop clears address blocks in an emergency.")
_put("security-alerts", "Who gets security alerts", "admin", "Alerts go to admins with an email address; an alert about one account also goes to its owner.",
    "Switch alerts on under Admin > Security > Alerts. Every active admin (and parent with admin rights) with an email address receives them; auditors and other parents don't. "
    "When one account is being attacked or locked, its owner is told too. The same alert isn't sent again within 10 minutes (change this on Under attack): repeats are counted in the security feed instead. "
    "Every email the portal sends starts with the subject prefix set in Shared email and Claude (normally [Student Desk]).")
_put("admin-network", "Network, portal name and HTTPS", "admin", "Address and ports, the home network range, portal name (FQDN), HTTPS at home and from the internet, Cloudflare Tunnel or direct access.",
    "Network: choose the address and the home HTTP port (then Restart), set the home network range (see The home network range), and set a portal name such as study.home.arpa pointed at the laptop in your router's local DNS. "
    "HTTPS on the home network: switch it on, and give it its own HTTPS port (the HTTP port keeps working) or leave the port empty (HTTPS replaces HTTP). 'Send HTTP to HTTPS' is off unless you switch it on; the laptop itself can always use http://127.0.0.1. "
    "Internet access: off, Cloudflare Tunnel (safest), direct (the router forwards the internet HTTPS port, usually 443, and HTTP port, usually 80, to the laptop) or both. HTTPS from the internet is always on; "
    "plain HTTP from the internet is sent to HTTPS unless you choose otherwise (see Plain HTTP from the internet). Certificates are on Admin > HTTPS certificates (see HTTPS at home and HTTPS from the internet). "
    "Ports must all differ; the page refuses a port another listener uses. Run the firewall file as administrator after changing ports.")
_put("https-home", "HTTPS at home: the portal's own certificate authority", "admin", "Admin > HTTPS certificates > Home: a certificate browsers trust once each device has the portal's CA certificate.",
    "The portal makes its own certificate authority (CA) and, from it, the home certificate. The certificate names the laptop's home addresses, 127.0.0.1, localhost and the portal name; never port numbers. "
    "It lasts 397 days; the portal renews it 30 days before it expires, and remakes it when the laptop's address or the portal name changes, and starts using it without a restart. "
    "Download the CA certificate (admins only; it's the public part, never the key) and install it once on each device: the page lists the steps for Windows, Mac, iPhone and iPad, Android and Chromebooks. "
    "Check the fingerprint the device shows matches the page. The CA can only vouch for home names (.home.arpa, .local, .lan, .internal, localhost, and the portal name) and private addresses, so even a copy of it "
    "couldn't be used to impersonate a real website. Its key is stored encrypted. You can also upload your own certificate, make a self-signed one (browsers warn), or go back to the previous certificate.")
_put("https-internet", "HTTPS from the internet", "admin", "Admin > HTTPS certificates > Internet: Let's Encrypt (DuckDNS, Cloudflare DNS or port 80) or your own certificate, renewed and applied automatically.",
    "The internet certificate is used on the internet HTTPS port (direct access) and, when 'HTTPS to cloudflared' is on, between cloudflared and the portal. Without one, nothing is served on the internet HTTPS port. "
    "Let's Encrypt is free: prove the name is yours with the DuckDNS record, a Cloudflare DNS record (make an API token limited to 'Edit zone DNS' for that one zone; it's stored encrypted), or the web check on port 80 "
    "(the portal's internet HTTP port answers it). Try a test certificate first. The portal renews it 30 days before it expires and starts using it without a restart. "
    "You can upload your own certificate instead: it must cover the public name, with the server certificate first and then any intermediates, and a key without a password. "
    "Certificates the portal can't renew itself get warnings 30, 14 and 7 days before they expire and on the day. Every renewal, upload, undo and failure is in the audit log and on the page.")
_put("https-plain-http", "Plain HTTP from the internet", "admin", "Admin > Network: send it to HTTPS (recommended), refuse it, or allow it (not safe).",
    "Send to HTTPS: a page opened with http:// from the internet is sent to the same page on https://; forms sent over plain HTTP are refused, not acted on. Off: the internet HTTP port isn't opened and plain HTTP is refused. "
    "Allow: the portal answers plain HTTP from the internet. Passwords, sign-in codes and children's work sent that way can be read and changed on the way, so the portal asks you to confirm, tells every admin, "
    "records it in the audit log, and shows a warning on Admin pages until it's changed back. Let's Encrypt's checks are always answered. HSTS (browsers remembering to use HTTPS) is sent only on the internet name, and not while HTTP is allowed. "
    "Portals set up before this change that used router port forwarding without HTTPS were set to Allow so they keep working; admins are told how to move to HTTPS.")
for _name, _ids in SECTIONS:           # HTTPS work: the three HTTPS articles sit with the other admin network articles
    if _name == "For admins": _ids += ["https-home", "https-internet", "https-plain-http"]
_put("admin-firewall", "Firewall", "admin", "Who may connect, block and allow lists, traps, study hours, the access mode for new accounts, Windows Firewall rule.",
    "Firewall modes: anyone except blocked, home network only, or allow list only. Traps block devices that probe for weaknesses; the host check refuses requests for unknown names. "
    "Student study hours are set here, and so is where new accounts can be used (home only, or home and internet); change existing accounts on Admin > Users. Rate limits and the detectors are on Under attack. "
    "Download the Windows Firewall rule and run it as administrator.")
_more("signin", "From the internet, your browser does a quick check before signing in (see The quick browser check), and some accounts can only be used on the home network (see Where each account can be used).")
_more("twostep", "An authenticator code works once: if someone sees it over your shoulder, they can't use it again. Turning 2-step sign-in on or off signs out your other devices.")
_more("offsite-remote", "The first copy or test remembers the SFTP server's identity (its host key); after that the password is only sent once the identity matches, so another machine can't pose as your NAS. "
    "After replacing or reinstalling the server, tick 'Forget the server's identity' and save.")
_more("admin-offsite", "Every copy that leaves the laptop must be encrypted with its destination's passphrase (a backup holds the portal's keys); an admin can switch this rule off on the Destinations table, which is strongly discouraged. "
    "A NAS share is only used when its address is inside the home network range.")
_more("passwords-who", "A new password is also checked against passwords known from data breaches. Only the first 5 characters of a scrambled form of it (SHA-1) leave the laptop; without the internet, a built-in list of very common passwords is used.")
for _name, _ids in SECTIONS:
    if _name == "Getting started": _ids += ["browser-check", "rate-limits"]
    if _name == "For parents": _ids += ["access-modes"]
    if _name == "For admins": _ids += ["home-range", "cloudflare-tunnel", "under-attack", "security-feed", "security-recovery"]

# version 38 (R3): the four notification channels, notification groups and parent locks, the shared senders, sign-in codes by message
_put("notifications-channels", "Getting notices on your phone or by email", "student parent admin", "Connect Telegram, email, the ntfy app or text messages under My account > Notifications.",
    "Every notice always appears in Student Desk. You can also get notices outside the portal in four ways: Telegram, email, the ntfy app and text messages. Open My account > Notifications, connect the ways you'd like "
    "and confirm each one, then choose which notices you get under What I get. Every notice you choose goes to every way you've connected and switched on. Telegram and email are on once connected; the ntfy app and text "
    "messages are off until you switch them on. Send a test to check a way works, switch one off for a while, or disconnect it. Only the end of an address or number is ever shown; the portal stores where to send "
    "messages encrypted, and nobody else, not even an admin, can see or change your channels.")
_put("channel-telegram", "Notices by Telegram", "student parent admin", "Press Connect Telegram and open the one-time link or QR code: no chat IDs to type.",
    "On My account > Notifications, press Connect Telegram. Open the link (or scan the QR code with your phone) where you use Telegram, and press Start in the chat with the portal's bot. The link works once, for 15 minutes; "
    "when Telegram says you're connected, refresh the page. Messages are sent with forwarding and saving turned off. To stop, press Disconnect, or send /stop to the bot. The bot only answers private chats, never groups.")
_put("channel-email", "Notices by email", "student parent admin", "Notices go to your account's email address once you've confirmed it.",
    "Email uses the address on My account. A new or changed address must be confirmed before notices are sent to it: on My account > Notifications press Send a confirmation email, then open the link in the email "
    "(and press Confirm) or type its code on the page. The link lasts 48 hours and works once. Addresses saved before version 38 count as confirmed. Some notices aren't sent by email because the portal already "
    "emails you about them (for example security alerts and marks for students), so you never get the same thing twice.")
_put("channel-ntfy", "Notices in the ntfy app", "student parent admin", "Install the free ntfy app and subscribe to the private topic the portal makes for you.",
    "On My account > Notifications, press Connect the ntfy app. Install the free ntfy app (Google Play, App Store or F-Droid), tap + and subscribe to the topic shown (copy it, or scan the QR code), then type the code "
    "shown on the page to confirm. The portal makes the topic: 32 random characters that nobody can guess. Keep it to yourself. Pushes only say that there's something new in Student Desk; the details stay in the portal.")
_put("channel-textbelt", "Notices by text message", "student parent admin", "Choose your country, type your mobile number and confirm it with the code we text you.",
    "On My account > Notifications, choose the country (the United Kingdom, +44, unless you change it), type your mobile number and press Send me a code, then type the code from the text message. "
    "Text messages are sent through Textbelt. With Textbelt's free key the whole portal can send only one text a day, so texts are kept for the most urgent security alerts to admins and your other ways are used instead. "
    "If an admin adds a paid key, texts are sent for every notice you choose.")
_put("notification-groups", "Choosing which notices you get", "student parent admin", "Each kind of notice belongs to a group; tick the groups you want sent to your phone or email.",
    "Under What I get on My account > Notifications, each group says what it covers. Students: Work set and due reminders, Marks and feedback ready, and Account and security. Parents: Work handed in or ended early, "
    "Marking and corrections, Tests and timetables set, and Your account and Claude use. Admins: Security alerts, Problems and errors, Backups and off-site copies, Accounts and temporary admins, Upgrades, certificates and "
    "restarts, and Restored versions. Security and account groups are always on. A group a parent has locked on says who kept it on. Critical alerts reach a connected Telegram or email even when you've switched every "
    "way off. Notices only go to people who would see them in the portal: never another family, and auditors don't get admin notices.")
_put("notification-locks", "Locking a child's notifications on", "parent", "Parents can lock a child's Work set and Marks groups on, so they can't be switched off.",
    "On My account > Notifications, under My children, open a child to see which groups they get and which ways they've connected (never where messages go). Press Lock on next to Work set and due reminders or "
    "Marks and feedback ready, and the child can't switch it off; press Unlock to let them choose again. You can also disconnect one of the child's ways, for example a lost phone. View-only relatives can see this page "
    "but can't lock, unlock or disconnect anything. Only a child's own linked parents can open it.")
_put("admin-senders", "Setting up the shared senders", "admin", "Admin > Sign-in codes and senders: the Telegram bot, the shared mailbox, the ntfy server and the Textbelt key, with health checks.",
    "Telegram: message @BotFather, send /newbot, paste the token and press Save and check; the portal finds the bot's name, and receives updates by webhook through the Cloudflare Tunnel, or by asking Telegram itself "
    "(long polling) when the portal isn't on the internet. Email uses the shared mailbox (Admin > Shared email and Claude). ntfy: the server (https://ntfy.sh unless you run your own) and an optional access token. "
    "Textbelt: the free key sends one text a day for the whole portal (kept for critical security alerts to admins); paste a paid key to lift that. Choose which ways people can connect, or switch sending outside the portal off "
    "altogether. Check all four now shows whether each sender works, and Sent today counts what was sent and what failed. Paid SMS through Twilio or a gateway, and personal mailboxes, are no longer offered; their old settings are kept.")
_put("codes", "Getting a sign-in code by message", "student parent admin", "At home you can get your sign-in code by Telegram, the ntfy app or a text message you've connected.",
    "On My account, under Sign-in code by message, choose a way and press Send me a code, then type the code to confirm. Telegram and the ntfy app use the ones you connected under My account > Notifications; "
    "for a text message, type your mobile number. After that, at home you'll get a code when you sign in (if the admin chose to ask at home). Each code works once, for 5 minutes, and five wrong tries cancel it. "
    "If the code can't be sent, you aren't signed in with your password alone: send it again, use your authenticator app, or sign in with an email code. Codes never go to a public ntfy topic (an admin must set up "
    "their own ntfy server with an access token) or by Textbelt's free key. From outside the home you always need the authenticator app.")
_put("admin-otp", "Sign-in codes by message (admins)", "admin", "Choose which ways people can use for sign-in codes at home: Telegram, the ntfy app or text messages.",
    "On Admin > Sign-in codes and senders, under Sign-in codes by message, tick Telegram, the ntfy app or text messages. Telegram needs the bot set up; the ntfy app needs your own server's access token, because codes "
    "never go to a public topic; text messages need a paid Textbelt key, because the free key's one text a day is kept for alerts. Codes by message only count at home: from the internet the authenticator app is "
    "always required. Email isn't offered as a second step: anyone with an email address can sign in with an email code instead.")
_put("account-notices", "Telling people about changes to their account", "admin", "People are told by email (and their sign-in code channel) when their account is created or changed, never their password.",
    "When an admin creates, changes, renames, switches off or unlocks an account, or a parent changes a child's details, password or year, the person gets an email and, if they get sign-in codes by message, a short "
    "message there. Admins switch this on or off at the top of Admin > Users.")
_put("own-email", "Personal mailboxes (no longer offered)", "student parent admin", "Version 38 no longer offers a personal mailbox: every email comes from the portal's own mailbox.",
    "Earlier versions let people save their own mailbox and app password under Settings. That page is no longer offered, and nothing was ever sent through it; saved settings are kept but not used. "
    "Every email the portal sends comes from its own mailbox, which an admin sets up on Admin > Shared email and Claude. To get notices by email, confirm your address under My account > Notifications.")
_put("email-permissions", "Whose email address you can change", "student parent admin", "Your own; parents also their linked children's; admins parents' and students'.",
    "Everyone can change the email address on their own account (entering their current password to change one that's already set). Parents can change their linked children's, and admins parents' and students'. "
    "A new or changed address must be confirmed by its owner before notices are sent to it. Every refusal is in the audit log.")
_more("security-alerts", "Admins also get security alerts on their connected Telegram, ntfy app or text messages (My account > Notifications > Security alerts, always on); with the free Textbelt key, one text a day at most.")
_more("notifications", "To get notices on your phone or by email as well, see Getting notices on your phone or by email.")
_more("who-sees", "The same rules decide who gets a notice by Telegram, email, the ntfy app or text message.")
for _name, _ids in SECTIONS:
    if _name == "Getting started": _ids += ["notifications-channels", "channel-telegram", "channel-email", "channel-ntfy", "channel-textbelt", "notification-groups"]
    if _name == "For parents": _ids += ["notification-locks"]
    if _name == "For admins": _ids += ["admin-senders"]

# version 38 (R4, D38-29): audiences for view-only relatives, auditors and signed-out visitors
def _aud(tokens, ids):
    for a_ in A:
        if a_["id"] in ids and tokens not in a_["roles"].split(): a_["roles"] = a_["roles"] + " " + tokens


_put("getting-started-viewer", "Getting started: what a view-only relative can see", "viewer", "You can follow your linked children's progress, results and timetable; you can't change anything.",
    "A view-only account (for example for a grandparent) sees, for each child linked to it: the home page summary, progress and the charts behind it, results and the review page for each piece of marked work (read only), "
    "time spent, the timetable and notices about those children. You can change your own password, email address, display, calendar link, 2-step sign-in and notifications. You can't set or mark work, change "
    "timetables, children's settings or passwords, lock a child's notifications, or open the question bank; those buttons aren't shown. Ask a parent or the admin if you need something changed.")
_put("getting-started-auditor", "Getting started: what an auditor can see", "auditor", "A read-only admin: security, the audit log, users, the database check, versions and error reports, without the buttons.",
    "An auditor account reads the admin dashboard, Users, Security, the security feed, Under attack and Recovery (without the buttons), the audit log and its search, the error log, the database check, "
    "versions and Health. It can't change any setting, account, block or backup, and it doesn't get admin notices on Telegram, email, the ntfy app or text messages. Every page an auditor opens is in the audit log.")
_put("blocked-from-internet", "When you can't sign in from outside the home", "student parent admin public", "Some accounts only work at home, and from outside every account needs 2-step sign-in.",
    "If signing in works at home but not from outside: your account may be for the home network only (ask a parent or the admin to allow it from the internet), or it needs 2-step sign-in with an authenticator app, "
    "which you set up at home. The message is the same as for a wrong password on purpose, and it takes just as long to come, so strangers can't tell which accounts exist. After several wrong tries from one place, that address is blocked for "
    "15 minutes (longer if it keeps happening); wait and try again, or sign in at home. 'Slow down' means too many tries in a short time: wait the seconds it says. The quick browser check needs JavaScript switched on.")
_aud("public", {"signin", "signing-in", "forgot-password", "account-activation", "password-set-link", "emailcode", "browser-check", "rate-limits", "browsers",
                "session-expired", "twostep", "when-things-go-wrong", "form-limits", "blocked-from-internet"})
_aud("viewer", {"timetable", "test-ids", "work-list", "due-reminders", "mastery-map", "deductions", "calendar-link", "revision-plan", "review-today", "corrections-when",
                "confidence", "fix-it", "repeat", "exam-mode", "progress", "progress-analytics", "progress-parent", "week-summary", "child-tabs", "time-idle", "review-page",
                "notification-locks", "user-types", "integrity", "getting-started-viewer"})
_aud("auditor", {"admin-navigation", "admin-audit", "log-retention", "log-search", "security-feed", "under-attack", "security-recovery", "admin-database", "error-log",
                 "error-groups", "health", "user-types", "admin-roles", "admin-users", "admin-blocks", "security-alerts", "admin-passwords", "password-security", "getting-started-auditor"})
for _name, _ids in SECTIONS:
    if _name == "Getting started": _ids += ["blocked-from-internet", "getting-started-viewer", "getting-started-auditor"]

# version 38 (R6): the new name, and the data folder's one-time move into StudentDesk (D38-51 to D38-57)
_put("data-folder", "Where the data is kept (the data folder)", "admin", "Version 38 keeps the data in a folder called StudentDesk; the folder from earlier versions is copied once, checked and kept as a spare copy.",
    "Everything the portal stores (accounts, questions, answers, marks, settings, backups, logs and pictures) is in one data folder, separate from the program: %LOCALAPPDATA%\\StudentDesk, "
    "or C:\\ProgramData\\StudentDesk once it starts at boot for every Windows user (on a Mac ~/Library/Application Support/StudentDesk, on Linux ~/.local/share/StudentDesk). "
    "Earlier versions used a folder called StudyDesk. The first time version 38 starts, it copies that folder into StudentDesk, checks every file and every database row, and only then uses it. "
    "The old folder is left exactly as it was, with a note in it saying where the data went, so nothing can be lost. If the copy can't be finished (for example, the disk is full), nothing changes: "
    "the portal goes on using the old folder and tries again at the next start. Admin > Health shows the folder in use and how the move went, and warns if the old folder has changed since then "
    "(an older copy of the portal may still be using it). An admin can also run python manage.py data-folder (add --migrate to move it now, with the portal stopped). "
    "Rolling back to a version before 38 renames the StudentDesk folder (it's kept), so the older version uses its own folder again; the next upgrade moves it again, with any work done in the meantime. "
    "Backups are now named StudentDesk-backup-... and off-site copies StudentDesk-offsite-...; older StudyDesk-... files are still listed, restored and tidied away, oldest first by their date. "
    "If you chose a folder yourself with STUDENTDESK_DATA (or the older STUDYDESK_DATA), that folder is used and never moved. Once you're happy, you can delete the old StudyDesk folder yourself.")
_aud("auditor", {"data-folder"})
for _name, _ids in SECTIONS:
    if _name == "For admins": _ids += ["data-folder"]
