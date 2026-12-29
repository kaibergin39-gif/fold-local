# Superpowers in Fold

Fold ships 15 chat adaptations of Jesse Vincent’s [Superpowers v7.1.0](https://github.com/obra/superpowers/tree/v7.1.0) at commit [522986dabe61](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195). The original [MIT license](LICENSE) is included here.

The [bundled instructions](../../assistant/superpowers.json) condense each workflow to fit the local model’s context window. Each entry keeps the original skill identifier under `superpowers/`. Fold uses the bundled text locally. The source links below are for reference.

The adaptations turn steps that need a development environment into task briefs, checklists and reviews of evidence supplied in chat. Attaching a skill grants no extra permissions. For example, the parallel work skill drafts assignments and the verification skill checks supplied results. Neither starts background agents or runs commands.

## Original skill files

- [Brainstorming](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/brainstorming/SKILL.md)
- [Writing plans](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/writing-plans/SKILL.md)
- [Systematic debugging](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/systematic-debugging/SKILL.md)
- [Test-driven development](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/test-driven-development/SKILL.md)
- [Verification before completion](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/verification-before-completion/SKILL.md)
- [Receiving code review](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/receiving-code-review/SKILL.md)
- [Requesting code review](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/requesting-code-review/SKILL.md)
- [Executing plans](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/executing-plans/SKILL.md)
- [Subagent-driven development](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/subagent-driven-development/SKILL.md)
- [Dispatching parallel agents](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/dispatching-parallel-agents/SKILL.md)
- [Using Git worktrees](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/using-git-worktrees/SKILL.md)
- [Finishing a development branch](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/finishing-a-development-branch/SKILL.md)
- [Using Superpowers](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/using-superpowers/SKILL.md)
- [Diagnosing Superpowers](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/diagnosing-superpowers/SKILL.md)
- [Writing skills](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/writing-skills/SKILL.md)
