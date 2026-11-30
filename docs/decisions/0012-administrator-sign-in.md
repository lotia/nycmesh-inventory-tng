# 0012 — How administrators sign in

**Status:** accepted · 2026-11-02 · amends 0004 (TOTP may be optional in
production) · amended 2026-11-09 and 2026-11-12 (rate limits), 2026-11-10
(retiring removes the sign-in; nobody is deleted; a recent code for each
change to another administrator, and everyone told; new recovery codes
need an authenticator's code), 2026-11-10 by 0018 (the operator's
commands; a code asked for while recovery codes remain), 2026-11-29 and
2026-11-30, New York time (password links opened once, their words, time
and mail, and mailed from their page; finished secrets' hashes cleared;
activity mail opt-in, and changes counted since you last looked; the
shortest new password a setting: the amendments below)

## Context

Administrators change the catalogue, register devices and manage each other
(0004). They have no shell, server or code access, so everything about their
accounts, from the first one onwards, happens in the browser. Some will be
on shared machines, such as a hub laptop. The main users have not yet been
asked whether TOTP should be required, so the policy must be changeable
without a deployment.

## Decision

### Accounts

- **An administrator signs in with a username**, unique ignoring case. An
  email address is optional, and is only used for password resets and
  notices. Passwords are hashed with argon2-cffi; TOTP uses pyotp.
- **The first administrator comes from a setup page.** While no administrator
  exists, `/setup` asks for the setup token the operator put in the deployment
  settings (`SETUP_TOKEN`), then a username, a password and, unless TOTP is
  optional, an authenticator. Once any administrator exists, the page is
  gone for good. Later administrators are invited by existing ones.

### Signing in

- **One form: username, password and code.** The code field also takes a
  recovery code. Every refusal says the same thing, whichever part was
  wrong, and the code field is shown to everyone, so the page never reveals
  that a password was right or which accounts use TOTP. An unknown username
  is checked against a dummy hash, so it takes as long as a known one.
- **Attempts are rate limited**, as registration is (0009), in the
  database, shared by every instance (Amendment):
  every attempt per address, and codes per administrator, counted only once
  the password was right. Without the password, nobody can lock an
  administrator out by their username.
- **Requests from another site's page are refused**, on every route that
  changes something, using the browser's `Sec-Fetch-Site` header, or
  `Origin` where that is missing, instead of CSRF tokens.

### TOTP

- **The policy is `required` (the default) or `optional`.** While it is
  optional, each administrator may turn TOTP on or off for themselves. When
  it becomes required, an administrator without TOTP who signs in can only
  set it up until they have.
- **Setting up shows a QR code** (segno) and the same key as text, and saves
  the authenticator only once a code from it is typed back. Each
  authenticator has a name and refuses a code from a time step it has
  already accepted, or an earlier one.
- **An administrator may have several authenticators.** To change phones,
  add the new one, confirm it, then remove the old. While the setup page is
  open, the key may go into as many apps as wanted. A saved key is never
  shown again: anyone in a signed-in session could copy it.
- **Ten recovery codes** are shown once, when TOTP is first set up. Each works
  once in place of a code. Making new ones voids the old. Each is 20
  characters, about 98 bits, so the SHA-256 kept of it cannot be guessed
  back from a stolen database, as a shorter code's could. The ten-character
  codes made at first were voided (migration 0008, since squashed into
  the initial migration: Ali, 2026-11-17).
- **Making new recovery codes needs a code from an authenticator, each
  time**, never a recovery code, and the owner is mailed: new codes void
  the old, so one who signed in with a stolen recovery code cannot lock
  the owner's printed ones out directly. They could still add an
  authenticator of their own first, as an owner who lost their phone must
  be able to; so adding or removing one is mailed to the owner too, and that
  mail is what catches it. With three or fewer left, the account page
  says so; signing in with one then lands there, saying how few are left,
  as does the mail sent when one is used. Nothing shows the count before
  sign-in is complete.

### Sessions

- **Sessions are kept on the server**, behind a cookie whose SHA-256 hash is
  stored, as devices are (0009). They last a week by default, used or not,
  with no idle limit.
- **Sensitive actions need a recent code** (or the password, without TOTP):
  within 24 hours, and within an hour of the last sensitive action done
  (viewing a page does not count). When the window has closed, the page
  asks for a code and carries on; it never signs anyone out. Sensitive
  actions are anything about administrators, one's own password, email,
  authenticators and recovery codes, the sign-in settings, registration
  codes and revoking devices.
- **An administrator can see their sessions** and end any or all of them.
  Changing their password ends their other sessions; a reset, or being
  retired, ends them all. Changing the password or email also voids any
  unused password link, and an email change is told to the old address.

### Settings and resets

- **The TOTP policy and the four times live in the database**, in one row
  that administrators change from a page. Changing them is a sensitive
  action, is recorded in the history and in the activity list with its old
  and new values, and is emailed to the administrators who asked (see the
  amendment on activity mail).
- **Another administrator can reset an account's sign-in.** At once, its
  password goes, its authenticators are retired, its recovery codes and
  other links are voided and its sessions end, so nothing a thief may hold
  works, even if the link is never used. They are shown a link that sets a
  new password, which works once, lasts 24 hours, and is passed on however
  they like; TOTP is set up again at sign-in. It always resets both: the one
  acting rarely knows which factor leaked, and someone who only forgot their
  password can reset it by mail. Asking by mail is a separate flow that
  changes nothing until its link is used, as anyone may ask, and makes no
  link while the account has no password: otherwise a mailbox alone would
  undo the reset. One who never set a password has nothing to reset and
  gets a new invite instead.
- **Administrators are retired, never deleted**, and can always be brought
  back. Their counts, adjustments, links and history keep pointing at the
  account, and the administrators page lists retired ones apart. We
  rejected deleting them: the ledger names who counted, and a deleted
  account would leave those rows pointing nowhere.
- **Retiring removes everything they sign in with**, as a reset does, and
  voids their links, so a retired account holds no password hash to crack
  and no TOTP key, even in a backup. They are mailed, in case it was not
  agreed. Bringing them back makes a link that
  works as an invite: they set a new password and set up TOTP again,
  whatever they were retired for. We rejected keeping the password until
  they come back: nothing could use it meanwhile, but a leaked database
  would still hold it.
- **Inviting, resetting, retiring or bringing back another administrator
  needs a code typed recently**: within a number of minutes set on the
  Settings page (0 to 60, 30 by default; 0 asks each time), counted from
  the code, not the last action, and only while the window above is open.
  Only a code typed for such a change counts, not the one typed to sign in
  or for another sensitive action, so the first in a session always asks.
  A stolen session gets at most those minutes, and an honest administrator
  retiring several malicious ones types one code. The form is sent once:
  sent again, it is answered so before a code is asked for, so none is
  spent on it. We rejected a code each time: an authenticator gives a new
  one only every 30 seconds, so honest administrators racing malicious ones
  could change about two a minute. We rejected a limit per hour on these
  too: it held back the administrators trying to retire a malicious one as
  much as it slowed the attacker, and cannot stop an administrator with
  their own code at all. That is the operator's to stop.
- **Every administrator is told of these changes**, of an invite, of a
  link made with the recovery token and of a change to the sign-in
  settings: shown on the administrators page ("Recent changes"), and,
  for what others did that they have not seen there, counted on every
  other admin page and listed on the home page. Those who asked are mailed
  too (the one who did it as well, in case it was not them; not the one it
  was done to, who gets their own mail), as the amendment on activity mail
  says. Each is kept in
  `activity`, which the app may only add to, by kind, who did it and to
  whom, for good. A new kind is a name, its words (activity.py) and its
  migration's check.
- **Only an administrator who can still sign in changes another.** A
  request already waiting when its session was cut off, by a reset or by
  retiring, changes nothing. So two resetting each other at once leave one
  who can sign in, and as nobody acts on themselves, someone who can sign
  in always remains: there is no separate check for the last one.
- **Nothing already under way undoes a reset, retire or restore.** Every
  sensitive form takes the same lock they do, every administrator's row in
  one order, so it waits for one in progress; then it reads its session,
  the account and the settings again, and goes to sign-in, or asks for a
  code, if they changed. Checking a password is done with nothing locked,
  then the account is locked and the same password must still be there.
  Every path locks the account's own row before anything else of it, so
  no two of them deadlock. Sensitive forms therefore run one at a time;
  with a handful of administrators, nobody waits long. A page view or an
  ordinary change already under way still finishes.
- **The operator can let a locked-out administrator back in** by setting
  `RECOVERY_TOKEN` in the deployment settings, for when nobody else can: a
  lone administrator with no email, say. While it is set, `/recover` takes
  it and a username and makes a password link for the password and
  authenticators, which lasts an hour. Each token works once: its hash is
  kept on the link. It is rate limited, recorded in the history and logs,
  and mailed to the administrator if they have an address. It needs no
  `kubectl exec`; other recoveries do (0018).
- **An administrator with an email can reset their own password** from the
  sign-in page. The page answers the same whether or not a mail was sent.
  At most three are sent an hour per account, and asking never voids a link
  another administrator or the recovery token made.
  The link works once, lasts an hour and resets the password only: TOTP is
  still asked for. Mail is sent after the reply, so its timing reveals
  nothing.
- **Mail goes over authenticated SMTP** to a provider (Mailgun or Gmail, for
  example), with the standard library's `smtplib`, set in the deployment
  settings. Without them, emailed resets and notices are off. Locally,
  Mailpit catches every message.
- **Only hashes of tokens and codes are stored.** TOTP keys cannot be hashed,
  so they are stored as they are, and wiped when an authenticator is
  removed. No secret goes into the history.
- **A finished secret keeps its row but not its hash** (Ali, 2026-11-29,
  New York time). A password link used, voided, or past its time and its
  handle's loses its token and handle hashes, and `cleared_at` is set; the
  row stays as the record of who let whom in, and when. A recovery code
  used or voided, and a session ended, lose theirs in the same write;
  `used_at` keeps a code to one use. Links and sessions past their time
  are cleared by sweeps, so no job is needed (the amendment on finished
  secrets). A recovery link keeps its recovery token's hash, whose
  uniqueness is what makes each token work once. Check constraints refuse
  a finished row that still holds a hash. We rejected deleting finished
  rows: they are the only record of an invite or reset.

We rejected email as the sign-in name (more personal data, and no mail to
rely on), a two-step sign-in (it tells a guesser the password was right),
showing a saved TOTP key again, and putting the TOTP policy in the
deployment settings, where administrators could not change it.

## Consequences

- With TOTP optional, an account is protected only by its password until its
  administrator turns TOTP on.
- A week-long session is longer than NIST SP 800-63B-4 suggests for two
  factors (24 hours); the 24-hour window for sensitive actions is what keeps
  to it. Those are the defaults: administrators can raise both from the
  Settings page, to 400 days and a week. A session left open on a shared
  machine can still change the catalogue for a week, unless ended from the
  account page.
- Any administrator can take over another's account with a password link. The
  history shows who made it, and every administrator sees it listed.
- Anyone who reads the database can copy the TOTP keys, until they are
  encrypted at rest (inventory-tng-8i4.48).
- The page's words never reveal that a password was right, but its timing
  can: a right password goes on to a few more database queries. What that
  tells an attacker is worth at most ten code guesses every 15 minutes.
- An administrator who could change the TOTP policy could weaken it; the
  history and the activity list, counted on every admin page, are what
  make that visible.

## Amendment: limits shared by every instance (2026-11-09)

Kept per process, the limits allowed each pod and worker its own attempts:
with P processes, P times as many guesses at a code an administrator's
password already unlocks (inventory-tng-8i4.124). They are now kept in
PostgreSQL, through the `limits` library's moving window over a storage of
our own (rate_limits.py): one statement per attempt, atomic across
instances, timed by the database's clock, committed apart from the request
so a refused attempt still counts, and deleted once its window passes.

We rejected Valkey (a new service to run, and sign-in down whenever it is),
PyrateLimiter's PostgreSQL bucket (a table per key, made at runtime, and a
table lock that refuses attempts under the limit when instances meet), and
a counter of our own without `limits` (it would change every call site and
lose the moving window for about 50 fewer lines).

## Amendment: the limits are settings (2026-11-12)

The limit per address and the limit on codes per administrator are
settings, `RATE_LIMIT_PER_ADDRESS` and `RATE_LIMIT_PER_ACCOUNT`, at 10 as
before unless set (inventory-tng-1e3). The browser tests raise them: they
sign in, confirm and use links from one address, many times over when
repeated, and the shared administrator confirms for them all. A limit they
set is plainer than one they get around, and is not waited for to break in
some run: we rejected sending each test's administrator a made-up
`X-Forwarded-For` address, which worked only while the server trusted the
tests' own address, and did nothing for the limit on codes.

## Amendment: a password link opened once, on one device (2026-11-29)

A password link carried its token in its address until the password was
set, so the token reached browser history and any proxy's log, and stayed
usable: whoever read a copy first could set that administrator's password
(inventory-tng-6i06). Ali decided on 2026-11-29, New York time:

- **Opening a link trades its token for a handle in a cookie.** The link's
  address shows only what it is for and a Continue button. The button's
  post marks the token used and sends the browser on to the plain
  `/admin/password`, with a new random handle in an `HttpOnly`,
  `SameSite=Strict` cookie kept to that page, which works for 30 minutes,
  or less if the link runs out first. The address then says the link was
  opened already, so a second tab or a forwarded copy is refused. The
  next amendment changed the cookie, its time and the second tab.
- **A button, not the address itself, opens it**, so a mail scanner that
  follows links before the person does uses nothing up, at the cost of
  one tap.
- **Recovery opens its link at once**, so its token is never in an
  address.
- **The page is named for what it does in every case**: every link, an
  invite, a reset, an emailed reset, bringing an administrator back or
  recovery, opens `/admin/password` and chooses a password, with a heading
  for its kind. Bringing an administrator back is a kind of its own,
  `restore`.

The first request still carries the token past any proxy in front of the
app; that copy is useless once the link is opened. Only a fragment
(`#token`) would keep it from the proxy, and that needs JavaScript, which
the pages work without. We rejected opening the link on the address's
`GET` (one tap fewer, but a scanner would use it up).

## Amendment: a password link's words, its time after Continue, and its mails (2026-11-29)

The amendment above had pages say a link was "opened" on "this device", and
gave its form 30 minutes, cut short by the link's own time
(inventory-tng-i2ut). Ali decided on 2026-11-29, New York time:

- **Pages say "set" a password.** An invite's heading is "Set a password";
  every other kind's, "Set a new password". The Continue page says what
  the link is, then only its deadline ("Press Continue by 14:30
  tomorrow."), with no hint below.
- **After Continue, the form works for a sign-in setting**,
  `password_link_minutes` on the Site settings page (2 to 30, 5 by
  default), which asks for a fresh code like the others. It runs its full
  time even past the link's own; nobody presses Continue after that. The
  form says when it ends ("Save by 14:37."). Its end is kept on the link
  as it opens, as its cookie's expiry is, so changing the setting moves
  no opened link's end.
- **The link opened again in the browser that pressed Continue goes back
  to its form.** The handle's cookie is therefore `SameSite=Lax`, not
  `Strict`: a link followed from webmail is another site's, which a
  `Strict` cookie is never sent with. A `GET` changes nothing, the cookie
  is still kept to `/admin/password` and never sent with another site's
  frames or `POST`, which is refused anyway. We rejected keeping `Strict`
  behind a page that sends the browser on again from this site: a page
  more for the same answer. In any other browser
  (another profile, a private window), the page says the link has already
  been used, warns in an alert to ask for a reset at once if that wasn't
  them, and offers no way to carry on.
- **Times on pages are in the browser's own zone**, by a small script;
  without it, in the site's zone, named.
- **"Show passwords"** shows both new-password boxes at once, on the
  password form, the setup page and the account page, and so on the
  confirm page that asks for them again. Without scripts the boxes stay
  hidden.
- **Mails count from sending** ("for a day after this mail was sent"), with
  no clock time or zone. An invite, a reset or bringing back names the
  administrator who made it, by username, which never changes; an invite
  adds "If you don't know alex, ignore this mail."

## Amendment: every finished secret's hash cleared (2026-11-29)

A password link's hashes were cleared only when that administrator's
links were next touched, and a used recovery code or an ended session
kept its hash for good (inventory-tng-5aiv). Ali decided on 2026-11-29,
New York time:

- **Making any link sweeps every administrator's run-out links.** It
  locks only those links, in id order, skipping any another request
  holds, and no administrator's row, so it waits for nothing and
  deadlocks with no reset or sign-in. Each is cleared through the ORM, so
  history records it, as done by nobody (`accounts.EXPIRY_ACTOR`) rather
  than by whoever's request came by.
- **Sign-in sweeps every run-out session**, ending it as of its time and
  clearing its hash, skipping any another request holds.
- **A session's hash is now a secret too**, cleared as it ends, as a used
  or voided recovery code's is.
- **The database refuses a finished row that keeps one**, by plain
  check constraints. A time running out can't be a check, so links and
  sessions past their time are left to the sweep and to sign-in, and no
  lookup matches them meanwhile.

## Amendment: activity mail is opt-in (2026-11-29)

Every change to administrators and the sign-in settings was mailed to
every administrator with an address, which spams them
(inventory-tng-ru40). Ali decided on 2026-11-29, New York time:

- **Activity mail is opt-in per administrator, off by default**: "Mail me
  when an administrator account or the sign-in settings change", on Your
  account, offered only when the server can send mail. Choosing it asks
  for no code: it is off by default, so turning it off hides nothing an
  account left as it was would see.
- **Mail about one's own account always comes**: the mail to the one a
  change was done to, and every notice of their own (a reset, a password
  changed, a recovery code used). A lockdown tells each administrator it
  retires.
- **The activity list stays complete, and is the record.**
- **Admin pages say "N changes to administrators since you last looked.
  See them."** (these words, Ali, 2026-11-30, New York time), linking to
  the list: counted per administrator, from
  the newest change they were shown there, and cleared once they open it.
  The list then shows every change they had not seen, however many, and
  one made while it opens stays counted. Changes they made themselves are
  not counted.
- **Home lists those changes instead** (Ali, 2026-11-30, New York time):
  its section "Since you last looked" (once "Since you last signed in")
  lists exactly the changes the line counts, and Home shows no line. It
  too clears once they open the list.

## Amendment: the shortest new password is a sign-in setting (2026-11-29)

A new password had to be at least 15 characters, NIST SP 800-63B-4's
least for a password used alone, fixed in the code (inventory-tng-0iix).
Ali decided on 2026-11-29, New York time:

- **One value, a sign-in setting**: `password_min_characters` on the Site
  settings page, 10 by default, never below 8, and at most the longest
  password taken. The page says both. Changing it is like changing the
  other sign-in settings.
- **The same whether an authenticator is required or not.** We rejected
  15 while TOTP is optional and 10 while it is required: a minimum that
  drops with TOTP confuses, and more so once TOTP is turned off or an
  administrator retires every authenticator. With TOTP optional, a
  10-character password may be an account's only factor; Ali accepts
  that.
- **It applies when a password is saved.** A password already set keeps
  working when the setting is raised, until it is changed.

## Amendment: an invite's or bring-back's link mailed from its page (2026-11-29)

A link made for another administrator was only shown, to pass on however
its maker liked; the mail to its owner said only that one was coming
(inventory-tng-kznu). Ali decided on 2026-11-29, New York time:

- **The link's page offers "Mail it to \<address\>"** beside "Copy the
  link", for an invite or a bring-back whose account has an address,
  and only when the server can send mail. The link stays on the page,
  to copy, whatever.
- **A reset stays copy-only.** One is often made because the account,
  and its mailbox, may be compromised.
- **The mail carries the link** and "It works once, for a day after this
  mail was sent.", and names its maker as the other link mails do.

How it works, settled while building it (2026-11-30, New York time):

- **The page sends the token it shows.** Only the token's hash is kept,
  so nothing else could mail it. It goes in the form's body, never an
  address or a log, and the mail is the only place it goes on to. The
  form names the link by id too, so one used, replaced or run out is
  said so rather than not found. We rejected keeping the token, sealed
  or not, until it is mailed: a database read would then hold live
  links.
- **It is guarded as making the link is**: the code for changing another
  administrator, a form sent once, and the same-site check. Asked for a
  code there, the confirm page carries the token as the link's page
  showed it: this form's confirmation (`guards.MAIL_LINK`) is the only
  one that may carry a secret field.
- **Only its maker can mail it**, only while unopened and within its
  time, and once (`password_link.mailed_at`): a form sent again is said
  so and mails nothing.
- **Its day starts again as it is mailed**, so the mail's words are true
  however long the page stayed open. As it is mailed once, a link lasts
  two days at most. We rejected keeping its first day and wording the
  mail with the time left: the words Ali chose would then be untrue.
- **A reset never offers it**, even one that makes an invite for someone
  who never set a password, and the server refuses a form sent by hand
  for one. Such a link is an invite, but never its account's first link:
  inviting someone makes the account and its link together. We rejected
  a column saying which links came from a reset: the order of the links
  already says it.
- **The activity list records it** ("ada mailed grace the link they made
  for them"), and those who asked are mailed that.
