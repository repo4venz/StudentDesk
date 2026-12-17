"""A short, plain-English explanation for every section and card heading in the portal, shown as a '?' beside the heading.
Headings that come from the data (a child's name, a topic, a subject) are matched by pattern, sometimes depending on the page."""
import re

H = {
    "2-step sign-in": "Adds a code from your phone to your password, so a stolen password alone can't get in. Needed to use the portal from outside the home.",
    # 38.0 (V38-K8): notifications on a phone or by email, the senders, and the security pages
    "Connect Telegram": "Open the link where you use Telegram and press Start: the portal's bot then knows it's you. The link works once, for 15 minutes.",
    "Connect the ntfy app": "Subscribe to your own topic in the free ntfy app, then type the code it receives, so notices reach your phone.",
    "Ways to reach me": "The ways notices can reach you outside Student Desk: Telegram, email, the ntfy app or a text message. Connect the ones you'd like.",
    "My children": "Your children's notifications: see what each child gets, and lock a group on so it can't be switched off.",
    "What they get": "Which notices your child gets, and how. A group a parent has locked on stays on until a parent unlocks it.",
    "Ways they're reached": "The ways your child has connected for notices. A parent can disconnect one.",
    "Check the senders": "Checks that each way of sending works, and shows how many messages went out today.",
    "Which ways people can choose": "The ways of sending notices that people can connect on My account > Notifications. Only ways that are set up can be offered.",
    "Telegram": "Notices and codes sent by the portal's own Telegram bot. Each person connects it with a one-time link.",
    "Email": "Notices sent from the portal's shared mailbox. Each person's address is confirmed before anything is sent to it.",
    "ntfy app": "Push notices to the free ntfy app. Each person gets their own topic that nobody can guess.",
    "Text messages (Textbelt)": "Text messages through Textbelt. The free key sends one text a day, kept for urgent security alerts to admins.",
    "Try it on yourself": "Send yourself a test by each way you've connected, to see what people will get.",
    "Home network": "The addresses that count as home. Everything else, including everything through the Cloudflare Tunnel, counts as the internet.",
    "Right now": "Failed sign-ins, addresses trying and blocks in the last few minutes, and whether strict or maintenance mode is on.",
    "Addresses with the most failed sign-ins in the last hour": "Where most of the wrong passwords are coming from. Block one below if it keeps going.",
    "Strict mode": "Halves every rate limit and asks for the browser check on every sign-in from the internet, until it ends or you switch it off.",
    "Maintenance mode": "Only admins and this laptop can use the portal while it's on; everyone else sees a short 'back soon' page.",
    "Sign everyone out": "Every device except this one has to sign in again.",
    "Protection": "How many tries are allowed before the portal slows down, asks for a browser check or blocks an address.",
    "Block an address or range": "Stops an address, or a whole range, using the portal. The block can last a set time or until an admin lifts it.",
    "Blocked now": "Addresses and ranges that are blocked at the moment, why, and when each block ends.",
    "Latest security events": "The newest entries in the security feed: what the portal did to protect itself, and what admins changed.",
    "Recovery checklist": "Steps to put the portal back to normal after an attack. Each step is recorded in the audit log and the security feed.",
    "Incident timeline": "Everything that happened during an attack, oldest last: what the portal did by itself and what admins did.",
    "Accounts": "Everyone who can sign in, by role. Manage them on Admin > Users.",
    "Add an account": "Creates a sign-in for a student, parent, relative or admin. The person gets a one-time password and chooses their own the first time.",
    "Add questions from Excel": "Upload a filled-in question template (also files made by Claude). You see exactly what will be added before anything changes.",
    "All sections": "Every section of every evaluated test, with the marks scored and the percentage.",
    "Allow list": "Devices and addresses that are never blocked by the portal's own firewall.",
    "Apply the changes": "Saves the network settings and tells you whether the portal needs restarting for them to take effect.",
    "Areas to practise": "Sections where your marks are lowest, with a button to practise each one.",
    "Areas to revise": "Topics where your child's marks are lowest: tick the ones the surprise test should cover.",
    "Areas to work on": "The sections where your child's marks are lowest, weakest first, so you know what to practise.",
    "Backups and disaster recovery": "Whether backups are working, when the last one was made and where copies are kept.",
    "Blocked": "Addresses the portal's firewall is blocking now, and why. Unblock one if it's a device you trust.",
    "Blocked today": "Requests the firewall refused today. A few are normal on a home network.",
    "Score breakdown by test format": "The average percentage for each type of work (activity sheets, homework, quizzes and tests), across all evaluated attempts.",
    "Performance by subject": "The average percentage in each subject, across all evaluated attempts. Green is going well, amber nearly there, red needs more work.",
    "Performance by topic": "Each topic's tests: how many were tried, the average and best scores, and the time spent.",
    "Calendar link": "A private link that puts exam dates, due dates and revision sessions in your phone's or computer's calendar.",
    "Choose a subject": "Pick a subject to see its topics and start any test in it.",
    "Claude marking (optional)": "Lets Claude mark handed-in work straight away with an API key. Without a key, use the Excel download and claude.ai.",
    "Claude use this month, by family": "How many times each family used Claude this month, against their monthly limit.",
    "Clocks": "The portal's time and the time in the zones you chose, so dates and deadlines are right.",
    "Colour scheme for everyone": "The colour scheme people see until they choose their own in Settings > My account > Display and reading. Their Mode (light, dark or same as their device) still applies.",
    "Copies off-site": "Backups stored away from this laptop (Box, Google Drive, OneDrive or a NAS), so a fire or theft doesn't lose everything.",
    "Details": "Your name, email address, description and time zone.",
    "Details and weekly goals": "Your child's details and the number of pieces of work and minutes to aim for each week.",
    "Devices signed in": "Every browser signed in to your account. Sign one out if you don't recognise it.",
    "Display and reading": "Text size, Mode (light, dark or same as your device), colour scheme, easier-to-read letters, Read aloud and the daily summary email. These are your own settings.",
    "Email notifications": "The mail server the portal uses to send notices, sign-in codes and handed-in work.",
    "Exam dates": "Upcoming exams. The revision plan works back from each date with short daily sessions.",
    "Family": "Settings that are shared by everyone in your family.",
    "Free HTTPS certificate (optional)": "Gets a free certificate so the portal uses HTTPS (the padlock) when used over the internet.",
    "HTTPS (optional)": "Encrypts the connection. Needed when the portal is used from outside the home.",
    # HTTPS work: Admin > HTTPS certificates and the home HTTPS section of Network
    "HTTPS on this portal": "Which ports the portal listens on, and which use HTTPS with which certificate.",
    "HTTPS on the home network": "Switches HTTPS on at home, on its own port or instead of HTTP, and can send devices from the HTTP port to HTTPS.",
    "Home network certificate": "The certificate used on the home HTTPS port. The portal makes it with its own certificate authority and renews it by itself.",
    "The portal's certificate authority": "Vouches for the home certificate. Install its certificate once on each device so browsers trust the portal; it can only vouch for home names and addresses.",
    "Or use your own certificate": "Upload a certificate and its key instead (PEM files). The portal checks them before using them and keeps the previous one for Undo.",
    "Internet certificate": "The certificate used on the internet HTTPS port and between cloudflared and the portal. HTTPS from the internet can't be switched off.",
    "Free certificate from Let's Encrypt": "Gets a free 90-day certificate for your public name and renews it 30 days before it expires, with no restart.",
    "Recent certificate events": "Renewals, uploads, downloads of the CA certificate and failures from the last 90 days. They are in the audit log too.",
    "How sure, and how right": "Compares how sure you said you were with whether the answer was right, so you can see where you're over- or under-confident.",
    "Keys for parents and admins": "Each person's own Claude key, if they have one, used instead of the shared key.",
    "Last 24 hours": "Sign-ins, refusals and security events from the last day.",
    "Make a new timetable": "Creates a weekly timetable for a child, or for everyone.",
    "Marked work": "Work that has been evaluated, newest first, with the score.",
    "Marks over time": "One point per evaluated piece of work, as a percentage: a rising line means things are improving.",
    "Marks over time (overall)": "One point per evaluated piece of work, as a percentage: a rising line means things are improving.",          # 38.0 R5
    "Marks over time (subject wise)": "The percentage of marks scored in each subject, month by month, for the last six months. On a computer, point to a bar for its marks; Show as a table lists them all.",
    "Questions by subject": "How many of the test's questions come from each subject. It changes as you change the topics, the length or the picked questions.",
    "Or pick individual questions": "Tick questions to use exactly those instead of a length. They come from the topics ticked in step 1.",
    "Mixed topics": "Tests that cover several topics of the subject at once.",
    "Monday to Friday": "The timetable for school days.",
    "More detail": "Tables with every topic, section and question, for a closer look.",
    "My strongest areas": "The sections where your marks are highest. Well done!",
    "My study calendar": "Each day of the last weeks, darker when you studied for longer.",
    "My subjects": "Your average in each subject. Tap a bar to open the subject.",
    "Needs more work": "Topics below 50%, with buttons to make a short quiz or practise your mistakes.",
    "Not tried yet": "Topics your child hasn't been tested on yet.",
    "Nothing on the timetable right now": "There's nothing timetabled now; the next item is shown underneath.",
    "On your home network": "How devices at home reach the portal, and its address.",
    "Password": "Set a password you type, or a random one nobody sees. With an email address, your child gets a link and a one-time code to choose their own.",
    "Portal": "The portal's name, shown in the header, page titles and emails.",
    "Portal (admins)": "Settings that apply to the whole portal: only admins can change them.",
    "Portal firewall": "The portal's own protection: it blocks addresses that keep failing to sign in or probing for pages.",
    "Portal name (FQDN)": "The full address people type to reach the portal, for example studentdesk.example.com.",
    "Practice tests": "Full tests across a subject, to practise for exams.",
    "Practise my mistakes": "A test made from every question you've lost marks on.",
    "Program versions": "Earlier versions of the program kept on this laptop. Roll back to one if an upgrade causes trouble.",
    "Question versions": "Earlier versions of the question bank. Roll back if an import went wrong.",
    "Questions where most marks were lost": "The individual questions that cost the most marks: good ones to go through together.",
    "Recent security events": "Sign-ins, lock-outs and refusals, newest first.",
    "Recovering from a disaster": "How to bring the portal back on a new laptop from an off-site copy.",
    "Restore from a file": "Puts a backup back. The current data is backed up first, so this can be undone.",
    "Restore test": "Opens the newest backup in a scratch folder and checks it, as a real restore would. Nothing in the portal changes.",
    "Saturday and Sunday": "The timetable for weekends.",
    "Saved backups": "Backups on this laptop, newest first. Copy one somewhere safe, or delete old ones.",
    "Scheduled work": "Everything set for your children: reschedule or cancel what hasn't been started.",
    "School year": "Your child's school year, which decides the subjects and tests they see.",
    "Security checklist": "The protections that are on and anything that needs attention.",
    "Set the Windows clock to the same servers (optional)": "Makes the laptop's own clock agree with the portal's time servers.",
    "Set up someone else's mailbox": "Sends notices from another email account, for example a family address.",
    "Settings": "The time zone and time servers the portal uses.",
    "Sign-in codes by text message (optional)": "Sends sign-in codes by SMS through a paid service.",
    "Sign-in, sessions and alerts": "How long people stay signed in, lock-outs after failed passwords, and who gets security alerts.",
    "Status": "A quick check of the portal: version, uptime, backups and security.",
    "Strengths": "The sections where your child's marks are highest.",
    "Students": "Students' accounts are created and linked on Users. Parents set goals and work on My children.",
    "Study calendar": "Each day of the last weeks, darker when more time was spent studying.",
    "System": "Program version, database and disk space.",
    "Templates for Claude": "Downloads that brief Claude to write new questions in the right format.",
    "This week": "Work finished and minutes studied since Monday, against the weekly goals.",
    "Time servers": "Internet clocks the portal checks its time against.",
    "Timetables": "Weekly timetables. Each child follows one; the desk shows what to do now.",
    "Upload from Excel": "Upload a timetable made in Excel, using the downloadable template.",
    "Use the portal over the internet (optional)": "Ways to reach the portal from outside the home, safely.",
    "What's waiting for me": "Work to do, in progress or scheduled. Use the buttons to filter, then Start or Continue.",
    "Where my work is": "How your work divides between to do, in progress, waiting for evaluation and marked. Tap a slice to list it.",
    "Who follows which timetable": "Which timetable each child follows.",
    "Who may use what, and when": "Rules for which devices and times the portal accepts.",
    "Windows Firewall on the laptop": "Whether Windows lets other devices on the home network reach the portal.",
    "Your data is kept safe between updates": "Upgrades keep every result, question and setting; a backup is made first.",
    "Duration, active and idle time per attempt": "For each piece of work: the overall time, the time spent actively working and the idle time (nothing typed, clicked or scrolled for a while). Open a bar to see its sections, then its questions.",
    "Average time per question, by section, slowest first": "The sections where each question took longest, on average, across these attempts. Open one to see the individual questions.",
    "Review today": "Questions you got wrong, coming back after 1, 3, 7 and 21 days until you know them.",
    "Revision for exams": "Today's short revision session from your exam plan.",
    "What to do next": "Suggestions for what to work on now.",
    "Set by your parent": "Work your parent has set for you, with its due date.",
    "Other work set by your parent": "The rest of the work your parent has set (work due soon is in the box above).",
    "Due soon": "Work due in the next two days.",
    "Needs your attention": "Things that need doing and important notices. They clear themselves once done.",
    "Action needed": "Things that need doing now. They disappear once they're done.",
    "Notices": "Important notices that haven't been dealt with yet.",
    "This week in 2 minutes": "What went well, one thing to practise and something to talk about with your child.",
    "Worth a gentle look": "Unusual patterns, such as very fast answers or many blanks. Your child sees the same notes.",
    "Exam dates and revision plan": "Upcoming exams and the daily revision sessions planned for them.",
    "Strengths and gaps": "The top strength, the weakest section and what to revise next, from the filters above.",
    "Recent scores": "The last eight pieces of evaluated work, with raw marks, percentage and a status badge.",
    "Subject and section mastery": "Marks scored as a share of the marks available, weakest first.",
    "Marks breakdown": "Every answer in the last ten pieces of work: full marks, part marks, no marks and not answered.",
    "My topics": "Every topic in green, amber or red by how it's going, with a Practise button.",
    "Sure, but not right": "Answers you were sure of but lost marks on: the most useful ones to fix.",
}

PATTERNS = [
    (r"(?i)time ?table", None, "This timetable: what to do at each time of the week. The desk shows what's on now."),
    (r"^How .+ is doing$", None, "Strengths and gaps, marks over time, recent scores, mastery and a breakdown, all following the filters."),
    (r"^Where .+'s work is$", None, "How the work divides between to do, in progress, waiting for evaluation and marked. Tap a slice to list it."),
    (r"^Where .+ can use the portal$", None, "On the home network only, or at home and from the internet. From the internet, 2-step sign-in is always needed."),   # 38.0 (V38-K8)
    (r"^.+ at a glance$", None, "The essentials for this child: what's to do, recent results and anything that needs you."),
    (r"^.+'s topics$", None, "Every topic in green, amber or red by how it's going, with a button to set practice."),
    (r"^Tests set for ", None, "Work you've set for this child and its status."),
    (r"^Tests .+ starts$", None, "Tests this child started on their own."),
    (r"^Surprise tests for ", None, "Surprise tests set for this child and how they went."),
    (r"^.+ \((admin|parent|student|relative|auditor)\)$", None, "This account's role, and what it can see and do."),
    (r"^.+, .+: .+$", "admin_users", "An account: its role and description. Change its details, password or links below."),
    (r"^(Me|Prangshu|Dad)$", None, "Your own settings and details."),
    (r"^.+ Year \d+$", None, "Topics in this subject for this school year."),
    (r"^Year \d+(: .+)?", "parent_years", "Switch this year, subject or topic on or off. Children only see what's switched on; tests in use stay until they're evaluated."),
    (r"^\d+\.? ", "admin_offsite", "A set-up step: do these in order."),
    (r"^\d+\.? ", "parent_marking", "A step in evaluating work with Claude: do these in order."),
    (r"^\d+\.? ", "parent_surprise", "A step in making the surprise test."),
    (r"^\d+\.? ", None, "A topic: its tests, or how it's going, depending on the page."),
]
PAGE_DEFAULT = {"parent_preview": "A topic in this test: its questions and marks.", "student_subject": "A topic in this subject: start a test on it, or practise it.",
                "parent_content": "A topic: the tests and questions in it.", "account_2fa": "A step in setting up 2-step sign-in."}


def explain(text, endpoint="", attrs=""):
    t = re.sub(r"\s+", " ", (text or "")).strip()
    if "nowtitle" in attrs: return "What the timetable says to do right now. The next item is shown underneath."
    if endpoint == "jump" and t: return "The work this ID belongs to. Start it here when it's open."
    if not t: return None
    if t in H: return H[t]
    for rx, ep, msg in PATTERNS:
        if (ep is None or ep == endpoint) and re.search(rx, t): return msg
    return PAGE_DEFAULT.get(endpoint)


_H = re.compile(r"<h([23])\b([^>]*)>(.*?)</h\1>", re.S)


def add_help(page, endpoint):
    """Adds a '?' explanation to every section heading in the page's main part that doesn't already have one."""
    import html as _html
    i = page.find("<main"); j = page.rfind("</main>")
    if i < 0 or j < 0: return page
    def fix(m):
        inner = m.group(3)
        if "helppop" in inner or 'class="tip"' in inner or "/help#" in inner: return m.group(0)
        text = _html.unescape(re.sub(r"<[^>]+>", " ", inner))
        msg = explain(text, endpoint, m.group(2))
        if not msg: return m.group(0)
        return (f'<h{m.group(1)}{m.group(2)}>{inner} <details class="helppop"><summary aria-label="What is this?">?</summary>'
                f'<div>{_html.escape(msg)}</div></details></h{m.group(1)}>')
    return page[:i] + _H.sub(fix, page[i:j]) + page[j:]
