# The seat's own GitHub

The seat can work in a GitHub account made just for it: clone, change, push its own branch, open a pull
request, read issues and test results. It is off until the operator connects an account in the chat window, or
passes `--seat-github FILE`.

Grandpa's word (2026-12-24): "I want to give it access to GitHub. Maybe we'll start a new GitHub just for
this specifically" (run plan v11, item 42).

**Status.** Integration-tested against a stand-in for GitHub on loopback (TLS, the REST calls, Git's own HTTP
service) with a made-up token. The real GitHub is **Unverified**: no Opie has a token, and none will. In the
solid room it is **Missing**: `--seat-github` with `--seat-room` is refused.

## Setting it up (your hand only)

1. Make the new GitHub account.
2. In that account: Settings, Developer settings, Personal access tokens, Fine-grained tokens, Generate new
   token. Resource owner: the new account. Repository access: all repositories. Permissions:

   | Permission | Level | What it is for |
   | --- | --- | --- |
   | Contents | read and write | clone and push; merge |
   | Pull requests | read and write | open and read pull requests |
   | Issues | read | read issues and comments |
   | Actions | read | test results and logs |
   | Administration | read and write | create a repository, make one public (leave it out to do those yourself) |

3. In the chat window, press **GitHub**, type the account's name, paste the token and press **Test and save**. GitHub
   is asked whose token it is; a wrong one is said at once and nothing is saved. No restart. Never paste the token
   into a chat, with any Opie or in this window's own conversations: only into that box.

**Remove** on the same screen forgets the account and its token here; it changes nothing on GitHub.

Without the chat window: put the token in your private key file (docs/HOSTED_SEATS.md, "The key file") under a name
such as `github`, write a settings file outside every workspace (`{"account": "the-new-account", "key_name":
"github"}`), and start with `--seat-github THAT_FILE` (and `--hosted-keys FILE` for another key file).

The token must belong to the account the settings name. If you paste a token of another account by mistake, the
runtime asks GitHub whose it is, sees the difference and does nothing with it.

## What the seat can do

| Tool | What it does | Asks |
| --- | --- | --- |
| `github.repositories` | lists the account's repositories | each time, except in tryout mode; scope `github:work` |
| `github.clone` | clones the account's repository, or any public one, to `.worktrees/NAME` on branch `seat/NAME` | same |
| `github.push` | pushes `seat/NAME`, never forced, only to the account's own repository | same |
| `github.pull_request` | pushes `seat/NAME` and opens a pull request | same |
| `github.issues` | open issues, or one with its comments | same |
| `github.tests` | the newest commit's GitHub Actions jobs on a branch, with the end of each failed job's log | same |
| `github.merge` | merges a pull request at the head commit read just before | always; scope `github:gate` |
| `github.publish` | makes one of its repositories public | always; scope `github:gate` |
| `github.create` | creates a private repository | always; scope `github:gate` |
| `git.commit` | commits in the clone, only for a seat with no terminal; one with a terminal uses its own Git there | no |

Tryout mode (docs/TRYOUT.md) lets an open seat use `github:work` without asking and never frees `github:gate`: those
three show in the chat window as a question with "No" and "Allow once". Nothing else exists: no deleting, no releases, no settings, no comments, no push to another branch.

## How the token stays out of the seat's reach

- It lives in the private key file and in the runtime's own process: never in the workspace,
  the record, a message, a command line or an environment. An answer from GitHub that contains it is not used.
- The seat's terminal can change a clone's `.git` at any moment, and Git runs programs its configuration names. So
  this machine's Git never runs in a clone at all. It works in a private temporary folder outside the workspace: a
  clone is finished there and then laid into the workspace file by file, and a push first copies the clone's objects,
  its branch's commit id and two settings out as plain data. Whatever the seat sets up in its own Git stays its own
  business, and no setting of its makes a push fail.
- Git reads the token from a memory file handed to that one process, through a credential helper that answers
  only for `https://github.com`. It is not handed over at all when another owner's repository is cloned.
- The bench connects only to `github.com` and `api.github.com`, port 443, certificate checked, at an address
  checked to be public. Redirects are refused. One exception: a job's log is a short-lived address on another
  host, fetched once without the token.
- Issues, comments and logs are marked untrusted. They can never approve anything.
- A hold stops the request or the Git process. A change whose answer never came is recorded as unknown and waits
  for signed review.

## What was read, and what is not certain

Read on 2026-12-25 (UTC) from docs.github.com, REST API version 2026-03-10 (listed there as the latest); the copies
read were stored between 2026-10-09 and 2026-11-01:

- "REST API endpoints for pull requests": merge read word for word (`sha`, 200, 405, 409; "Contents" write);
  create and get only as summaries.
- "REST API endpoints for repositories": create for the authenticated user read word for word (`name`,
  `description`, `private`, `auto_init`, 201; "Administration" or "Repository creation" write); get, update and
  list only as summaries. The unit of `size` is not stated there.
- "REST API endpoints for users" (`GET /user`, needs no permission), "workflow runs", "workflow jobs" (a job's log
  answers 302 and its address "expires after 1 minute").
- "Managing your personal access tokens": the token is the password for HTTPS Git and the user name does not
  matter; a fine-grained token always reads public repositories and cannot call the Checks API, which is why
  `github.tests` reads GitHub Actions instead.
- Git's own `http.*` documentation: it says not to pass credentials in `http.extraHeader`, so a credential helper
  is used.

Not certain until the first real run: which permission the merge needs (the endpoint's page says Contents, the
permissions list as summarized says Pull requests; the table above asks for both); whether pushing a workflow file
needs one more permission (not read); GitHub Actions minutes on private repositories (not read: look at the
account's billing page before letting the seat add workflows).
