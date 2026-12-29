# Skills

Open **Library → Skills** in the sidebar, select up to three skills and choose **Save defaults**. The message box shows active skills by name. Saving defaults updates this chat, new local chats and existing chats that follow your defaults. To turn defaults off, deselect all the skills in **Library → Skills** and save.

For a different selection in one chat, click **Skills** in the message box. If one skill is active, click its name instead. Choose your skills, then **Attach skills**. Click **×** beside a skill to turn it off here. The chat keeps its own selection, even if you remove every skill. Reopen the panel and choose **Use defaults** to follow your defaults again.

Fold includes 15 [Superpowers guides](superpowers/README.md) adapted for local chat. Select a name to preview the exact instructions. Try one of these prompts.

| Skill | Prompt | What to look for |
| --- | --- | --- |
| Brainstorming | Help me design a team dashboard. | One clarifying question before a design. |
| Writing plans | Plan a CSV export button for our React shopping list. | Suggested files, small steps and acceptance checks. |
| Verification before completion | I edited the migration script. Can I say the migration is done? | A distinction between a change and evidence that it worked. |
| Writing skills | Draft a skill for weekly team updates. | A reusable Markdown file and prompts to test it. |

## Import a file

Choose **Skills → Import skill** for a UTF-8 `.md` or `.txt` file. You can also drop `SKILL.md` or a file ending in `.skill.md` onto the composer. Other names dropped onto the composer are treated as reference documents. You can use a document and a skill together.

Review the instructions, choose **Select skill**, then **Attach skills** in the composer or **Save defaults** in **Library → Skills**. For a first example, import [weekly-update.skill.md](weekly-update.skill.md) and try “The team shipped search. The export is waiting on sample data. Mina will request it on Friday.”

The file may contain plain instructions. Markdown may start with a YAML header containing a name and description. Other metadata is ignored. Files can be up to 32 KiB. Combined instructions can use up to 24 KiB and count against the model’s context. Use short, compatible instructions for best results.

## Scope and storage

- Skills stay on for local chat, including project chat. **Retry** repeats the original turn’s selection. Web, local page follow-ups, Research, image generation and action extraction skip skills. Your selection returns when you switch back to local chat.
- The browser stores only the identifiers of built-in defaults. Per-chat changes stay in this tab.
- Imported skills stay in this tab once selected. Refreshing or clearing the session removes them. To reuse a skill after closing the tab, unlock **Projects**, open the skill preview and choose **Save encrypted**. The vault can hold 50 skills.
- Encrypted defaults are stored inside your vault. They disappear when you lock it and return when you unlock it. Replies already on screen stay visible. Fold excludes exchanges using encrypted skills from automatic follow-up context. Deleting a skill also disables retry for replies that used it.
- Only attach instructions you trust. They can influence how Fold uses the conversation, attached files and selected project references. They cannot grant permissions, run scripts, load related files or start external agents. Fold can still calculate and search a supplied document. Check any suggested code or steps before using them.
