# Skills

Open **Skills** in the sidebar or beside **Attach**. Select up to three skills, choose **Attach skills** and send a message. The chips above the message show what will apply. Use the × to remove one before sending.

Fold includes 15 [Superpowers guides](superpowers/README.md) adapted for local chat. Select a name to preview the exact instructions. Try one of these prompts.

| Skill | Prompt | What to look for |
| --- | --- | --- |
| Brainstorming | Help me design a team dashboard. | One clarifying question before a design. |
| Writing plans | Plan a CSV export button for our React shopping list. | Suggested files, small steps and acceptance checks. |
| Verification before completion | I edited the migration script. Can I say the migration is done? | A distinction between a change and evidence that it worked. |
| Writing skills | Draft a skill for weekly team updates. | A reusable Markdown file and prompts to test it. |

## Import a file

Choose **Skills → Import skill** for a UTF-8 `.md` or `.txt` file. You can also drop `SKILL.md` or a file ending in `.skill.md` onto the composer. Other names dropped onto the composer are treated as reference documents. You can use a document and a skill together.

Review the instructions, choose **Select skill**, then **Attach skills**. For a first example, import [weekly-update.skill.md](weekly-update.skill.md) and try “The team shipped search. The export is waiting on sample data. Mina will request it on Friday.”

The file may contain plain instructions. Markdown may start with a YAML header containing a name and description. Other metadata is ignored. Files can be up to 32 KiB. Combined instructions can use up to 24 KiB and count against the model’s context. Use short, compatible instructions for best results.

## Scope and storage

- Skills apply to one local chat reply, including project chat. **Retry** repeats that selection. Attach skills again to keep using them. Web, Research, image generation and action extraction run separately.
- Imported skills stay in this tab once selected. Refreshing or clearing the session removes them. To reuse a skill after closing the tab, unlock **Projects**, open the skill preview and choose **Save encrypted**. The vault can hold 50 skills.
- Locking the vault clears saved skill selections. Replies already on screen stay visible. Fold excludes exchanges using encrypted skills from automatic follow-up context. Removing a skill also disables retry for replies that used it.
- Only attach instructions you trust. They can influence how Fold uses the conversation, attached files and selected project references. They cannot grant permissions, run scripts, load related files or start external agents. Fold can still calculate and search a supplied document. Check any suggested code or steps before using them.
