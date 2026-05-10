# astrbot_plugin_command-pro

Search `https://jiupamiao.asia/market`, import prompts into AstrBot personas, and switch the current chat persona directly.

## Features

- Full market index crawling with local cache
- Direct `personas <name>` activation flow
- Search cached personas by keyword
- Preview prompt details before import
- Import prompts into AstrBot persona manager automatically
- Store imported personas in a dedicated `personas` folder

## Commands

- `/personas <local-name>`
- `/personas <market-keyword>`
- `/personas <index>`
- `/personas search <keyword>`
- `/personas preview <index-or-id>`
- `/personas import <index-or-id>`
- `/personas imported`
- `/personas refresh`

## Notes

- The market index refreshes on demand when the cache is older than 20 minutes.
- Prompt detail data is loaded lazily when previewing or importing.
- Imported personas never overwrite existing IDs.
- When a local persona exists, the plugin switches to it directly without re-importing.
