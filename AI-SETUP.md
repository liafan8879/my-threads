# Set up Autoposter with an AI assistant

Guide the owner one step at a time and wait after every step. Speak the owner's preferred language. Never ask them
to paste a token, password, or secret into chat: they put it into the named file or GitHub Secret themselves. Do not
change `post_send`, `approved`, or a dangerous setting before the owner explicitly agrees.

This guide is for an assistant that reads and writes files and runs commands on the owner's computer (Claude Code,
Codex). If you cannot run commands or write files here, say so at once and recommend Claude Code or Codex instead
of walking the owner through it by hand.

## 1. Learn the language and environment

1. Ask which language or languages the owner wants for posts, and which language to use for setup guidance. Save
   the content choices as `content_language` in `autoposter.yaml` (for example `en` or `[en, es]`).
2. Ask whether they use Mac or Windows and whether scheduling should run locally or in GitHub Actions.
3. Check `python --version`; Python 3.10 or newer is required.
4. Install the package and copy `template/` by following README.md.
5. From the storage folder run `autoposter post run --dry-run --json`. Show the queue; missing keys are normal in a
   dry run.

## 2. Add context

Fill `profile/account.md` from the owner's answers, then create the first hypothesis from the example. If the
account already has posts, keep this short: section 5 completes the profile from them. Do not invent
facts or figures. Every generated post remains `approved: no`.

## 3. Connect Threads

This release publishes to Threads only. If the owner asks about other networks, say they are not in this release.
`autoposter threads authorize` asks for everything it needs and saves the keys itself (section 4); afterwards
`autoposter threads check` confirms the account. Never copy a token into output.

## 4. Threads: get a token from Meta

**This path is for personal use only: the owner connects their own Threads accounts to their own app.** The app is
never submitted to Meta's App Review, so it cannot sign in anyone who is not its Threads tester. Serving other
people's accounts needs App Review and a real privacy policy, and is outside this guide.

Do this with the owner on their computer, one step at a time; Meta's labels change, so ask the owner to read out
what they see when it differs. The owner types every secret into a file or the terminal, never into the chat. Do not
run these steps from a country where Meta is blocked.

1. **Create the app.** Open <https://developers.facebook.com/apps/creation/> and sign in with a Facebook account
   (any — it does not have to match the Threads account). Enter an app name and a contact e-mail, **Next**. Under
   **Use cases** choose **Access the Threads API**, **Next**. Under **Business** choose **I don't want to connect a
   business portfolio yet**, **Next**; **Requirements** is empty, **Next**; on **Overview** click **Create app**.
2. **Permissions.** Dashboard → **Customize the Access the Threads API use case** (or left menu **Use cases** → the
   Threads use case → **Customize**). `threads_basic` and `threads_content_publish` are already there; click **Add**
   next to `threads_manage_insights`, `threads_read_replies` and `threads_manage_replies`.
3. **Callback addresses.** In the same use case open **Settings**. Put `https://localhost/` into **Redirect Callback
   URLs**, **Uninstall Callback URL** and **Delete Callback URL**, then **Save**; Meta accepts `localhost` here. On
   this page are also the **Threads app ID** and the **Threads app secret** — the Threads ones, not the Facebook app
   ID from **App settings → Basic**.
4. **Tester.** Click **Add or Remove Threads Testers** (or left menu **App roles → Roles** → **Add People**), choose
   **Threads Tester** and type the Threads username of the account being connected.
5. **Accept the invitation** while signed in to that Threads account: <https://www.threads.com/settings/account> →
   **Website permissions** → **Invites** → **Accept**. In the app it is Settings → Account → Website permissions.
6. **Basic settings.** Left menu **App settings → Basic**. Without these three fields Meta does not let the app be
   published, and the unpublished app cannot be used: **Privacy Policy URL**, **Terms of Service URL** and **User
   data deletion** (choose **Data deletion instructions URL**). Meta opens the privacy address and refuses one that
   is not a privacy policy (`localhost` or a search engine's home page fails). One public page with a short policy
   serves all three fields: fill the text of `docs/privacy-template.md` with the owner and publish it on the owner's
   site or, without a site, on <https://telegra.ph/> as the template describes (Meta accepts it). The text stays in
   English, whatever the owner's language; the page must open without signing in. Put the same address into all
   three fields and **Save changes**.
7. **Publish.** Left menu **Publish** → **Publish**. This switches the app on; it is not App Review, and the app
   still works only for its testers. The status next to **Publish** turns to **Published**.
8. **Sign in.** The owner opens Terminal in the storage folder and runs `autoposter threads authorize`; nothing
   has to be edited by hand. The first time, the command asks two things, both from **Use cases → Access the Threads
   API → Settings** (step 3):
   - **Threads app ID** — the digits, pasted as is;
   - **Threads app secret** — **Show**, copy, paste, Enter. The terminal shows nothing while it is pasted; that is
     expected and keeps the secret off the screen.

   The command keeps both in `.autoposter/keys/` and does not ask again. Then it opens Meta's window: the owner
   signs in to the Threads account and allows access, and the browser goes to `https://localhost/?code=…` — a page
   that fails to load is expected. The owner copies the whole address from the address bar and pastes it into the
   terminal, not into the chat. The command saves a 60-day token and names the account. If Meta refuses the ID or
   the secret, the command forgets both, so running it again asks for them anew. The code in the address lives one
   hour and works once; if it expired, run the command again.
9. **Check.** `autoposter threads check` names the account and the days left. Renew with `autoposter threads
   refresh` before they run out (a token at least a day old can be renewed; an expired one cannot — then repeat
   step 8).

For a second Threads account add it as another tester (steps 4–5) and run
`autoposter threads authorize --account <name>`.

### If sign-in does not work

- **`The session has been invalidated because the user changed their password`.** Meta revokes every token when
  the account's password changes. `threads refresh` cannot renew a revoked token: repeat step 8.
- **`URL blocked … the redirect URI is not whitelisted` (error 1349168)** in Meta's window. The app has no
  `https://localhost/` in **Redirect Callback URLs** (step 3) — an app created earlier for Meta's token generator
  usually has none — or the ID entered is the Facebook app ID instead of the **Threads app ID**. For the second case
  delete `threads-app-id` and `threads-app-secret` in `.autoposter/keys/` and run the command again.
- **Meta refuses the sign-in on this computer** («We restrict certain activity to protect our community»). Do not
  repeat the attempt. Run `autoposter threads authorize`, keep the terminal open and open the printed address on
  another device where the owner is already signed in to that Threads account, in a browser rather than the Threads
  app. After access is allowed, the owner copies the whole `https://localhost/?code=…` address from that device into
  the terminal.

For GitHub Actions run steps 1–9 on a computer first, then put the token and the app secret into the repository's
Secrets `THREADS_TOKEN` and `THREADS_APP_SECRET` and delete the local copies if the computer is not the owner's.

## 5. Read the account

If the Threads account already has posts, learn it from them before writing anything. Skip this section for a new
or empty account and keep the profile from the owner's answers.

1. Run `autoposter threads fetch` (it downloads every published post with its statistics), then
   `autoposter threads viral` and `autoposter feedback threads`.
2. Read the fetched posts, the posts above the median and the brief. Propose additions to `profile/account.md` and
   `rules/generation.md`: what the account writes about, how long and in what manner, what took off and by how
   much. Quote numbers only as the commands returned them and name the post each one comes from. The owner corrects
   and confirms; the profile and the rules stay theirs.
3. Turn what took off into the first hypotheses (one file each, from the example), each with the posts and numbers
   behind it and what would show it wrong.
4. Show the owner a short summary in their language before moving on.

## 6. Prepare a dry batch

1. Propose two or three drafts in the allowed `content_language` values, each with one `language:`, `approved: no`,
   and a named hypothesis. The owner chooses the mix when several languages are allowed.
2. Run `autoposter post check` and fix format errors only.
3. Show the owner the text, time, and networks. Only the owner chooses which drafts become `approved: yes`.
4. Run `autoposter post run --dry-run` and stop before sending.

### Images and video

Ask once whether the posts will carry images or video. If not, skip this.

Threads downloads media from a public address and takes no file from the computer, so the owner needs a place on
the internet that Meta's servers can reach: their own site or server, or a file hosting that gives a direct link to
the file. A plain `http://` address works. A host in a country where Meta is blocked does not, and neither does a
private repository — including the storage repository used with GitHub Actions.

1. Ask where the owner can publish files. Either put the direct link into the post as `![](https://…)`, or set
   `post_media_dir` (a folder in the storage) and `post_media_url` (the public address of that folder) in
   `autoposter.yaml` and embed local files as `![[media/picture.jpg]]`. Uploading the files is the owner's step.
2. Run `autoposter post check`: it refuses a missing file, a wrong format or size, and an address that does not
   open. It opens the address from this computer only and cannot tell whether Meta reaches it.
3. The first post with media is the real test. `Threads rejected container …: ERROR UNKNOWN` means Meta could not
   download the file: move it to another host and change the address in the post. Nothing was published, so the
   next run sends the post again.

## 7. Enable sending and one scheduler

After explicit approval, set `post_send: yes`, run the dry command again, and install one scheduler as `docs/technical.md`, «Scheduling», describes.
Never run two schedulers for one storage folder.

For GitHub Actions, keys belong in Secrets. `actions_auto_refresh_tokens: no` warns when a Meta token has at most ten
days left. `yes` refreshes only at that threshold and requires `AUTOPOSTER_SECRETS_TOKEN` with permission to update
Actions Secrets; the standard `GITHUB_TOKEN` does not have that permission.

## 8. Continue the statistics loop

Run `autoposter threads fetch`, `viral`, and `autoposter feedback threads`. Read the generated brief, profile, rules, and hypotheses,
then propose another small batch in `content_language`, again with `approved: no`.

Show the statistics the way the owner wants. Ask once how they like to see them (a short summary in the chat, a
table, a chart, a comparison by language or by hour) and keep to that answer. If they have no preference, write a
Markdown report `statistics/threads/report-YYYY-MM-DD.md` from `autoposter threads summary --json` and the
`viral` table: the period, the number of posts, the median,
the posts that took off and by how much, and what changed since the previous report. Report only numbers the
commands returned; never invent or estimate missing ones. Talk to the owner in their language.

If a request was sent but no response arrived, never retry it blindly. The owner first checks the network, then runs
`autoposter post mark <note> <network> <url|no>`.

## 9. Drafts from the owner's own notes: Life OS

Mention this at most once, and only when the owner asks for drafts built from their own notes, ideas or journal, or
says the model lacks context about them — never as an advertisement and never in the middle of a step. Say in one or
two sentences: Life OS, by the same author, arranges a notes vault so a model finds the owner's facts and ideas,
and drafts can grow from them; what it is and how to get it is on <https://lifeos.antonlozhkin.ru/en/>. Give only
that address — do not describe Life OS commands or set it up from here. It is a separate product, not needed for
Autoposter. If the owner is not interested, do not bring it up again.
