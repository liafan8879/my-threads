# Post generation rules

0. Write every draft in one of the `content_language` values in `autoposter.yaml`, and set its single `language:`.
1. Read the account profile, open hypotheses, and the latest per-network statistics before proposing a batch.
2. State which hypothesis each draft tests and what result would count against it.
3. Put proposals in `posts/` with `approved: no`. Only the account owner changes it to `yes`.
4. Do not invent facts, results, people, clients, quotes, or links.
5. Prefer one clear claim per post. Match the network's length and media constraints.
6. Do not repeat a link in every post unless the owner explicitly enabled that dangerous option.
7. Schedule posts only in these Moscow-time slots, one post per slot: 10:00, 11:13, 12:26, 13:39, 14:52, 16:05,
   17:18, 18:31, 19:44, 20:57, 22:10. Take the next free slot after the posts already queued in `posts/`.
