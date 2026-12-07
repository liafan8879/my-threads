# Telegram delivery format

Bank: Google Doc «Fashion × Business × AI — банк авторских идей»,
https://docs.google.com/document/d/1mV69MgrMnJM64gWRAeP3q1q1BBSMQ0O1oDPi_a5Hy6k — threads live in the third tab
(«Threads №004 — чулки и бельё») and every later tab. The first tabs are the classification standard.

Daily delivery file: `ideas/YYYY-MM-DD.md`, one Telegram message per block, blocks separated by a line with only `@@@`.
Marks in the doc title line:
- «📤 » before the number (`📤 3. Зеркало-ротонда`) — sent to Telegram, waiting for the owner's decision; never sent again.
- «✅ » instead of «📤 » — approved: the owner reacted 👌 (inbox block «Согласовано 👌») or sent an edit
  (inbox block «Было / Стало»); for an edit the owner's version replaces the old text in the doc first.
Threads marked «ждёт фактов» or containing «[Нужны факты» are skipped.
The bot records every sent message in `sent/*.json`; reactions and replies are collected into `inbox/` four times a
day. The next run applies them and records the processed inbox files in `inbox/.processed`.

Every day at 09:00 Moscow time the owner receives 10 ready threads from the bank in her personal Telegram
(ideas/ → bot). She copies them and publishes by hand when convenient.

- One message per thread. A chain sends one message per part.
- No time and no number in thread messages.
- Each message starts with two lines, then a blank line, then the text exactly as it is published:

```
Формат: <format> · хук: <hook type>
Польза для читателя: <what the reader gets>

<thread text>
```

Example:

```
Формат: Короткий список · хук: Выгода
Польза для читателя: Готовый стек по задачам, можно сохранить

<thread text>
```

For a chain, the first line of each part ends with « · часть 1/2», « · часть 2/2».
