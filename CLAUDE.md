# Lucid OS — rules for every change

- **Every Lucid update gets a What's New entry.** Before dispatching a build that changes anything people can see or use,
  add a new entry at the top of `overlay/usr/share/lucid/whats-new.json` (`id` = previous id + 1, date, short title,
  plain-word items). Welcome shows it after the update, plus the two updates before it and the full log.
- If the update adds a new part of Lucid, also add it to the `features` list in the same file ("Everything Lucid has").
- Never dispatch a build while another one is running (each build replaces the release files).
- **Everything must be searchable.** The Lucid Spaces search and the Settings search read `overlay/usr/share/lucid/search.json`,
  which `tools/make-search-index.py` builds (build.sh runs it). New Settings pages/rows, Welcome pages, looks and features
  are picked up on their own; if you add something somewhere else, add it to that script.
- **Add on, don't take away.** Keep approved looks and features; offer new options alongside them.
- **Claude can reach it.** The Lucid MCP server (`overlay/usr/lib/lucid/mcp/lucid-mcp`) gives Claude look tools and
  change tools. Every change tool must call `confirm()` (the on-screen OK box). When you add a Lucid setting people
  would ask Claude to change, add it to `lucid_set_setting` too.
