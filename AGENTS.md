# Autoposter — instructions for AI agents

- User setup lives in `AI-SETUP.md`: take one step at a time and never request secrets in chat.
- Code targets Python 3.10+ and uses only the standard library plus `certifi`; run `bash check` before a commit.
- Publishing always requires both `approved: yes` on the note and `post_send: yes` in the config.
- Do not enable dangerous settings without the owner's explicit decision. Never retry an unknown outcome blindly.
- The public repository is `cookiespooky/autoposter`: a push to `main` publishes, so push only on the owner's word.
