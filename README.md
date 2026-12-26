# lost-in-compaction

[По-русски](#по-русски)

When a chat gets long, Hermes replaces the old part with a summary. The agent then works from that summary, and nobody tells you what didn't make it in.

This plugin tells you. Type `/lost`:

```
Lost in the compaction of Dec 10, 02:53: 2 of 2 of your messages, 3 of 5 exact values.

Your messages, mostly gone:
- Never promise delivery dates to the Lisbon client without asking me first
- We ship the spring catalogue on 14.03.2027, printing house needs files a week earlier

Exact values you gave:
- 14.03.2027
- ~/catalogue/brief-v3.md

Exact values the agent had:
- 2027-118

Send back whatever still matters: the agent no longer sees it.
```

(Example chat, real output.)

## Why it exists

My agent kept forgetting things in long chats, and once made up a folder path. The log said "compression done" every time. We ran this over her history: 23 compactions, 494 messages with something to lose, 49 of them mostly gone. The worst single compaction dropped 17 of 70. She runs a customised setup, so your numbers will differ. That is the point of measuring.

## Install

```bash
hermes plugins install jaksoncompany888-stack/lost-in-compaction
```

Needs Hermes 0.23.0 or newer. It works on compactions that already happened, so try `/lost` in your longest chat right away.

## Use

- `/lost` shows the last compaction in this chat
- `/lost 2` shows the one before it, and so on
- `/lost all` lists every compaction with its counts

After a compaction that lost something you said, you also get one line in the chat. To turn it off:

```bash
hermes config set plugins.entries.lost-in-compaction.settings.notice false
```

## How it decides

Hermes keeps the original rows after a compaction. The plugin compares what the model could see before with the summary plus the recent messages that were kept.

- **Messages.** A message of yours is "mostly gone" when less than half of its distinctive words are left. Word endings are ignored, so it works for inflected languages too. Very short messages are skipped.
- **Exact values.** Links, paths, file names, dates, amounts, commit ids and `code` have to survive letter for letter.
- **Tool output** is not listed. It is bulk, and Hermes shortens it on purpose.

It counts words, it does not understand them. A good paraphrase can show up as lost, and a message can keep its words but lose its point.

## What it touches

- Reads the session database of the current profile through Hermes's own read-only reader, and only the chat you are in, including the earlier sessions it was compacted from
- Prints your own old messages back into that chat. In a group, everyone there sees them. Hermes's redaction runs first. It hides the common shapes of keys and passwords, not every password written in a plain sentence
- Stores nothing, sends nothing over the network, makes no model calls and never edits the summary

## Related plugins

[constraint-vault](https://github.com/jusst01/constraint-vault) keeps facts you pinned in advance. [fine-print](https://github.com/Joko-F/hermes-fine-print) shows which Hermes limits were hit and by how much. This one names the things that vanished, including those you never thought to pin.

## Tests

```bash
python3 -m unittest discover -s tests
```

With the Hermes source on `PYTHONPATH`, the same command also runs the plugin against a real session store.

## По-русски

Когда разговор становится длинным, Hermes заменяет старую часть сводкой. Что в нее не попало, агент больше не видит, и вам об этом никто не говорит.

Плагин показывает потери. Команда `/lost` перечисляет ваши сообщения, от которых почти ничего не осталось, и точные данные: ссылки, пути, даты, суммы. `/lost 2` покажет сжатие до этого, `/lost all` покажет все.

Он появился после того, как мой агент раз за разом терял нить, а в журнале стояло «сжатие выполнено». Проверили историю: 23 сжатия, пропали 49 сообщений из 494, в худшем случае 17 из 70 за один раз.

Плагин только читает, ничего не хранит, никуда не отправляет и не тратит токены. Он считает слова, а не смысл, поэтому удачный пересказ иногда тоже попадет в список. В группе ответ увидят все участники.

## License

MIT. Built by Yakov Koshelev with two AI agents, Klava and Claude.
