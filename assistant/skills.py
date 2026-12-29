"""Local, opt-in chat instructions. Imports are data only, never executable plugins."""
import asyncio
import re
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, TypeAdapter, ValidationError, model_validator

from .vault import MAX_SKILL_BYTES, Archive, Record, Skill, SkillId, Vault, VaultSkillId, uid

router = APIRouter(prefix="/api/skills")
MAX_FILE_BYTES = 32 * 1024
MAX_SAVED = 50


@cache
def bundled() -> tuple[Skill, ...]:
    try:
        raw = Path(__file__).with_name("superpowers.json").read_bytes()
        skills = TypeAdapter(list[Skill]).validate_json(raw)
        if (not skills or any(not s.id.startswith("superpowers/") for s in skills)
                or len({s.id for s in skills}) != len(skills)):
            raise ValueError
    except (OSError, ValueError):
        raise HTTPException(503, "Fold could not read the bundled skills.") from None
    return tuple(skills)


TabField = Annotated[str | None, Field(exclude_if=lambda value: value is None)]


class SkillRef(Record):
    """Only unsaved tab skills can bring instructions in the chat request."""
    id: SkillId
    name: TabField = None
    description: TabField = None
    instructions: TabField = None

    @model_validator(mode="after")
    def check_source(self):
        if self.id.startswith("tab/"):
            self.tab_skill()
        elif self.model_fields_set != {"id"}:
            raise ValueError("Reference a library skill by ID only")
        return self

    def tab_skill(self) -> Skill:
        return Skill.model_validate(self.model_dump())


def _find(skills, key: str) -> Skill:
    for skill in skills:
        if skill.id == key:
            return skill
    raise HTTPException(404, "This skill is no longer available. Reopen Skills.")


def resolve(refs: list[SkillRef], vault: Vault, token: str) -> list[Skill]:
    if len({ref.id for ref in refs}) != len(refs):
        raise HTTPException(422, "Attach each skill only once.")
    selected = []
    for ref in refs:
        if ref.id.startswith("superpowers/"):
            selected.append(_find(bundled(), ref.id))
        elif ref.id.startswith("vault/"):
            selected.append(_find(vault.check(token).skills, ref.id))
        else:
            selected.append(ref.tab_skill())
    if sum(len(s.instructions.encode()) for s in selected) > MAX_SKILL_BYTES:
        raise HTTPException(413, "Attached instructions exceed 24 KiB. Remove a skill or shorten the file.")
    return selected


class _HeaderLoader(yaml.BaseLoader):
    # Compose nodes only. No object constructors, file references or alias expansion.
    def compose_node(self, parent, index):
        event = self.peek_event()
        if getattr(event, "anchor", None) or getattr(event, "tag", None):
            raise yaml.YAMLError
        return super().compose_node(parent, index)


def _metadata(header: str) -> dict[str, str]:
    fields = {}
    try:
        root = yaml.compose(header, Loader=_HeaderLoader)
        if root is None:
            return fields
        if not isinstance(root, yaml.MappingNode):
            raise yaml.YAMLError
        for key, value in root.value:
            if not isinstance(key, yaml.ScalarNode):
                raise yaml.YAMLError
            if key.value in ("name", "description"):
                if key.value in fields or not isinstance(value, yaml.ScalarNode):
                    raise yaml.YAMLError
                fields[key.value] = value.value
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):
        raise HTTPException(422, "Check the YAML header. Use plain text for name and description.") from None
    return fields


def preview(filename: str, text: str) -> Skill:
    if not re.fullmatch(r"[^/\\\x00-\x1f]+\.(?:md|txt)", filename, re.IGNORECASE):
        raise HTTPException(422, "Choose a Markdown (.md) or plain text (.txt) skill file.")
    if len(text.encode()) > MAX_FILE_BYTES:
        raise HTTPException(413, "Choose a skill file of 32 KiB or less.")
    body = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    fields = {}
    first, _, rest = body.partition("\n")
    if filename.lower().endswith(".md") and first.rstrip() == "---":
        end = re.search(r"^---[ \t]*$", rest, re.MULTILINE)
        if not end:
            raise HTTPException(422, "Close the YAML header with a line containing --- before the instructions.")
        fields = _metadata(rest[:end.start()])
        body = rest[end.end() + 1:]
    if len(body.encode()) > MAX_SKILL_BYTES:
        raise HTTPException(413, "Shorten the instructions to 24 KiB or less.")
    heading = body.lstrip().partition("\n")[0]
    fallback = heading[2:].strip()[:128] if heading.startswith("# ") else Path(filename).stem
    try:
        return Skill(id=f"tab/{uid()}", name=fields.get("name", fallback),
                     description=fields.get("description", ""), instructions=body)
    except ValidationError:
        raise HTTPException(422, "Use UTF-8 text with instructions, a name up to 128 characters "
                                 "and a description up to 1,024 characters.") from None


class ListSkills(Record):
    op: Literal["list"]
    defaults_only: bool = False


class Preview(Record):
    op: Literal["preview"]
    filename: str = Field(max_length=255)
    text: str


class Save(Record):
    op: Literal["save"]
    skill: Skill


class Delete(Record):
    op: Literal["delete"]
    id: VaultSkillId


class Defaults(Record):
    op: Literal["defaults"]
    ids: list[VaultSkillId] = Field(max_length=3)


COMMAND = TypeAdapter(Annotated[ListSkills | Preview | Save | Delete | Defaults, Field(discriminator="op")])


@router.post("")
async def manage(request: Request):
    from .api import read_body
    try:
        # Allow for JSON escaping while bounding the raw bytes before parsing.
        cmd = COMMAND.validate_json(await read_body(request, 6 * MAX_FILE_BYTES + 4096))
    except ValidationError:
        raise HTTPException(422, "Check the skill file and try again.") from None
    if isinstance(cmd, Preview):
        return {"skill": await asyncio.to_thread(preview, cmd.filename, cmd.text)}

    vault: Vault = request.app.state.vault
    token = request.headers.get("x-fold-session", "")
    if isinstance(cmd, ListSkills):
        if not token:
            return {"skills": list(bundled())}
        data = vault.check(token, touch=False)
        # Restoring the active chips on unlock doesn't require loading unrelated
        # private instructions into the browser.
        saved = [s for s in data.skills if not cmd.defaults_only or s.id in data.skill_defaults]
        result: dict[str, list[Skill] | list[str]] = {"skills": [*bundled(), *saved]}
        if data.skill_defaults:
            result["defaults"] = data.skill_defaults
        return result

    data = vault.check(token)
    if isinstance(cmd, Defaults):
        # Validate in the same order and against the same budget as a chat request.
        resolve([SkillRef(id=key) for key in cmd.ids], vault, token)

        def set_defaults(archive: Archive):
            archive.skill_defaults = cmd.ids

        if cmd.ids != data.skill_defaults:
            vault.commit(set_defaults)
        return {"ok": True}

    saved = data.skills
    if isinstance(cmd, Delete):
        target = _find(saved, cmd.id)

        def remove(archive: Archive):
            archive.skills.remove(target)
            archive.skill_defaults = [key for key in archive.skill_defaults if key != target.id]

        vault.commit(remove)
        return {"ok": True}

    skill = cmd.skill
    if not skill.id.startswith("tab/"):
        raise HTTPException(422, "Only imported files can be saved.")
    if len(saved) >= MAX_SAVED:
        raise HTTPException(422, f"Up to {MAX_SAVED} skills fit in your vault.")
    if any(s.name.casefold() == skill.name.casefold() or s.instructions == skill.instructions for s in saved):
        raise HTTPException(409, "A skill with this name or these instructions is already saved.")
    stored = skill.model_copy(update={"id": f"vault/{uid()}"})
    vault.commit(lambda data: data.skills.insert(0, stored))
    return {"skill": stored}
