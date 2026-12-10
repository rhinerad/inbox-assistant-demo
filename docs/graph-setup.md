# Connecting to Microsoft 365 (Outlook)

**Status: not yet verified.** The Microsoft 365 connection is written and tested against a fake Graph service ([tests/test_graph_adapter.py](../tests/test_graph_adapter.py)), but it has not been run against a real mailbox yet. Everything in the demo runs on the local test mail server (IMAP).

## What the mailbox owner does (only they can)

1. Get a Microsoft 365 test mailbox, for example a Business Basic trial. Creating the account and accepting Microsoft's terms is the owner's step.
2. In the Microsoft Entra admin center, register an app:
   - Name: anything, for example "Inbox assistant test"
   - Supported account types: this organization only
   - Authentication: turn on **Allow public client flows** (this is needed for the device-code sign-in)
   - API permissions: Microsoft Graph, **delegated**, `Mail.ReadWrite` (add `Mail.ReadWrite.Shared` for a shared mailbox). Do **not** add `Mail.Send`.
3. Put the app's client ID and tenant ID in `.env` as `GRAPH_CLIENT_ID` and `GRAPH_TENANT`. For a shared mailbox, also set `GRAPH_MAILBOX=service@yourdomain`. None of these is a secret, but `.env` stays out of git anyway.
4. Run `python -m inbox.assistant --graph --once`. It prints a short code. Open `https://microsoft.com/devicelogin` in your own browser, enter the code, and sign in there. The program never sees the password. The sign-in token is cached in `.assistant/graph_token.json` (not committed).

## Checking it

Send a few test emails to the mailbox from another account, then run the assistant once. Expected:

- Each email gets an `AI-...` category plus `AI-Processed`, and stays in the inbox, still unread.
- A draft reply appears in Drafts for each client email, threaded to the original.
- Nothing appears in Sent Items.

When that works, set `GraphMailbox.verified = True` in `inbox/mailbox/graph.py` and record the date in the README.
