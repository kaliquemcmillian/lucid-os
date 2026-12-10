# Lucid OS — rules for every change

- **Every Lucid update gets a What's New entry.** Before dispatching a build that changes anything people can see or use,
  add a new entry at the top of `overlay/usr/share/lucid/whats-new.json` (`id` = previous id + 1, date, short title,
  plain-word items). Welcome shows it after the update, plus the two updates before it and the full log.
- If the update adds a new part of Lucid, also add it to the `features` list in the same file ("Everything Lucid has").
- Never dispatch a build while another one is running (each build replaces the release files).
