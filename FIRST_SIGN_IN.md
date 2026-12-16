# Student Desk: first sign-in for the admin

A **new portal** starts with a **default admin**. The same account is added to an existing portal that somehow has no admin. If an admin already exists, no default admin is added.

| | |
|---|---|
| Username | `admin` (or `admin-default` if the name `admin` is already taken) |
| Password | `StudentDesk-Admin-2026!` |

A default admin added by a version before 38.0 still has the password it was given then, `StudyDesk-Admin-2026!`, until someone changes it.

**This password is printed in this guide, so treat it as known to everyone. Change it straight away.**

1. On the laptop, or a device on the home network, open the portal and sign in with the details above. The default admin can't be used from the internet.
2. The portal asks for your email address and a short description, then makes you choose a new password: at least 10 characters, mixing letters, numbers and symbols.
3. Recommended: My account > 2-step sign-in with an authenticator app.

Alternatively, on a new portal you can use the **set-up page** (the link on the sign-in page) to create your own admin, parent and student. That removes the default admin.

## After an upgrade: the temporary failsafe admin

Each upgrade also creates a **temporary failsafe admin**, such as `upgrade-admin-20261213`, in case nobody can sign in afterwards. Its password is random. It is:
* shown at the end of `upgrade_portal`;
* saved in `UPGRADE_ADMIN.txt` in the data folder, which only administrators can open.

It works only from the home network and stops working after 7 days. Every admin sees a banner until someone deletes it: press **Delete** once you know you can sign in normally.

## Version 36.0: email, activation and 2-step sign-in

* **Set up the portal's own mailbox first** (Admin > Shared email and Claude): mail server, port, SSL/TLS or STARTTLS, sender address and app password. Until it's complete, nobody can get sign-in codes, activation or password-reset emails: they're told to contact you.
* **New accounts:** with the portal's email working, each new account gets an activation email (link and one-time code) and chooses its own password. Without it, give the person their username and password yourself, safely. If you tick "Ask them to choose their own password at the first sign-in", they choose their own straight after signing in with it (version 37: without typing it a second time).
* **Setting a password later (version 37):** on Admin > Users or My children, "Set this password" sets the one you type, and "Set a random password" sets one nobody ever sees. If the person has an email address, they get a link and a one-time code (never the password) to choose their own.
* **2-step sign-in** is always needed from the internet. At home it's skipped by default; change that on Admin > Users > 2-step sign-in at home, for one person or for everyone.
