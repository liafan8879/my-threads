# Telegram delivery format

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
