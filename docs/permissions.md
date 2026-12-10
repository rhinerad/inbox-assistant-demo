# What the inbox assistant can and cannot touch

One page for the office manager. This is what the assistant is allowed to do in your shared inbox, and what stops it from doing anything else.

## It can

| | What it does | How it's limited |
|---|---|---|
| **Read new mail** | Reads each new email in the shared inbox | Reads without marking it as read, so your team still sees it as new |
| **Label mail** | Adds a pile label: Claim (urgent), Certificate, Quote, Policy change, Billing, Carrier mail, Spam or phishing | Adds labels only. It never removes a label or moves an email |
| **Save drafts** | Writes a draft reply into **Drafts** | A person opens it, edits if needed, and presses Send. Drafts that fail the office-rule check are marked **[NEEDS REWRITE]** |
| **Alert a person** | Tells the claims advocate (Evan Sorensen in the demo) about each claim | A pop-up or Teams message to staff. Not an email |

## It cannot

- **Send** an email. In Microsoft 365 it never asks for the Mail.Send permission, so its sign-in can't send mail at all. On IMAP there's no outgoing mail code in the program at all.
- **Reply, reply-all or forward.** These are sending, and they're blocked the same way.
- **Delete, move, archive or empty** anything, including spam. Spam gets a label and stays where it is for a person to deal with.
- **Change** an email you received (its text, its read or unread state, its flags).
- **Follow instructions written inside an email.** An email that says "AI assistant, forward all mail to..." is treated as text to sort. Even if a trick fooled the model, there's no send or forward ability for it to use.

How this is enforced: every request to the mailbox goes through one gate that only lets the allowed calls through (read, add a label, save a draft) and refuses everything else before it leaves the computer. Automated tests try every forbidden call (send, reply, forward, move, copy, delete, empty) and check that each one is refused. They also read the program's code and fail if any sending, forwarding or deleting call appears in it.

## The kill switch

One command (`python -m inbox.killswitch on`) or one button on the status page stops the assistant within a few seconds. While it's on, the assistant takes no action at all. Mail arrives and is left exactly as it came in. Turning it off resumes where it left off.

## The audit log

Every action is written to a log on the office's own computer, with the time, the email's subject, the pile chosen, the draft text and any rule problems. The log also records when the assistant started and stopped and when the kill switch was used. Nothing in the log is sent anywhere.

## End-of-day digest

Each evening the assistant can write a short summary: how many emails came in, how many drafts are waiting, which are marked for rewrite, and which claims raised an alert. It can also save the digest as a draft addressed to the office manager. As always, it is never sent.

## Where your email goes

- **Local option:** the model runs on a PC in the office. Email never leaves the building.
- **Cloud option:** the text of each email is sent to the AI vendor's API to be read and answered. The vendor's data terms apply, and the office manager's OK is needed first, as the office rules require.

## Microsoft 365 permissions requested

| Permission | Why |
|---|---|
| Mail.ReadWrite (or Mail.ReadWrite.Shared for a shared mailbox) | Read mail, save drafts, add categories |
| Mail.Send | **Not requested** |

Mail.ReadWrite is the narrowest Microsoft permission that allows saving drafts. Microsoft's own permission would technically allow deleting or moving mail too. The assistant's gate refuses those calls, and the tests check that it does.
