"""Render ranked Enfusion API search results and class hierarchies."""

from collections.abc import Callable

from mcp import ClientSession, types

from .results import text_result, worker_data


PRIVATE_SEARCH_TOOL = "__enfusion_search"
SEPARATOR = "\n\n---\n\n"
MEMBERS = {
    "method": ("methodResult", "method"),
    "enum": ("enumResult", "enumInfo"),
    "property": ("propertyResult", "property"),
}


def source_label(source: str, *, abbreviated: bool = False) -> str:
    """Format the origin of an API record."""
    if source == "enfusion":
        return "Enfusion" if abbreviated else "Enfusion Engine"
    return "Arma Reforger"


def description(record: dict) -> str:
    """Add an optional description to a signature."""
    return f" -- {record['description']}" if record.get("description") else ""


def _suffix(values: list, limit: int) -> str:
    extra = len(values) - limit
    return f" ... and {extra} more" if extra > 0 else ""


def _value(record: dict) -> str:
    value = f" = {record['value']}" if record.get("value") else ""
    return f"{record['name']}{value}{description(record)}"


def _signature(method: dict) -> str:
    return method["signature"] + description(method)


def _property(record: dict) -> str:
    return f"{record['type']} **{record['name']}**" + description(record)


def append_members(
    lines: list[str], title: str, records: list[dict],
    render: Callable[[dict], str], limit: int | None = None,
) -> None:
    """Append a section with an optional preview limit."""
    if not records:
        return
    lines.extend(("", f"### {title} ({len(records)})"))
    lines.extend(f"- {render(record)}" for record in records[:limit])
    if limit is not None and len(records) > limit:
        lines.append(f"  ... and {len(records) - limit} more")


def _inherited(lines: list[str], data: dict) -> None:
    inherited = data.get("inherited") or {}
    methods = inherited.get("methods", [])
    properties = inherited.get("properties", [])
    enums = inherited.get("enums", [])
    if not (methods or properties or enums):
        return
    parents = inherited["parentClassNames"]
    total = data["ancestorCount"]
    suffix = f" (showing {len(parents)} of {total} ancestor classes)"
    if total <= len(parents):
        suffix = ""
    lines.extend(("", f"### Inherited Members{suffix}",
                  f"From: {', '.join(parents)}"))
    for parent in parents:
        signatures = [entry["method"]["signature"] for entry in methods
                      if entry["className"] == parent]
        if signatures:
            lines.extend(("", f"#### {parent}"))
            lines.extend(f"- {item}" for item in signatures)
    if properties:
        lines.extend(("", "#### Inherited Properties"))
        for entry in properties[:20]:
            prop = entry["property"]
            lines.append(f"- {prop['type']} **{prop['name']}** "
                         f"*(from {entry['className']})*")
        if len(properties) > 20:
            lines.append(f"  ... and {len(properties) - 20} more")
    if enums:
        lines.extend(("", "#### Inherited Enums"))
        for entry in enums:
            lines.append(f"- **{entry['enumInfo']['name']}** "
                         f"*(from {entry['className']})*")


def _class_result(cls: dict, detailed: bool, data: dict) -> str:
    lines = [f"## {cls['name']}", f"Source: {source_label(cls['source'])} API"]
    if group := cls.get("group"):
        lines.append(f"Group: {group}")
    if parents := cls.get("parents"):
        lines.append(f"Inherits from: {', '.join(parents)}")
    if children := cls.get("children"):
        lines.append(f"Direct subclasses: {', '.join(children[:10])}"
                     + _suffix(children, 10))
    if brief := cls.get("brief"):
        lines.extend(("", brief))
    if detailed and cls.get("description") not in {None, "", brief}:
        lines.extend(("", cls["description"]))
    if enums := cls.get("enums"):
        lines.extend(("", f"### Enums ({len(enums)})"))
        for enum in enums:
            lines.append(f"- **{enum['name']}**" + description(enum))
            values = enum.get("values", [])
            if detailed:
                lines.extend(f"  - {_value(value)}" for value in values[:20])
                if len(values) > 20:
                    lines.append(f"  - ... and {len(values) - 20} more values")
    limit = None if detailed else 10
    append_members(lines, "Static Methods", cls.get("staticMethods", []),
                   _signature, limit)
    append_members(lines, "Public Methods", cls.get("methods", []),
                   _signature, limit)
    if detailed:
        append_members(lines, "Protected Methods",
                       cls.get("protectedMethods", []), _signature)
    append_members(lines, "Properties", cls.get("properties", []),
                   _property, limit)
    if detailed:
        append_members(lines, "Protected Properties",
                       cls.get("protectedProperties", []), _property)
        _inherited(lines, data)
        if siblings := data.get("siblings"):
            lines.extend(("", "### Related Classes in Group"))
            lines.extend(f"- {name}" for name in siblings[:15])
            if len(siblings) > 15:
                lines.append(f"  ... and {len(siblings) - 15} more")
    if file := cls.get("sourceFile"):
        lines.extend(("", f"Source file: {file}"))
    if url := cls.get("docsUrl"):
        lines.append(f"Docs: {url}")
    return "\n".join(lines)


def _tree_node(name: str, cls: dict | None, target: bool = False) -> str:
    marker = "  ◀ TARGET" if target else ""
    if not cls:
        return f"{name} (?){marker}"
    methods = sum(len(cls.get(key) or []) for key in (
        "methods", "protectedMethods", "staticMethods",
    ))
    props = sum(len(cls.get(key) or []) for key in (
        "properties", "protectedProperties",
    ))
    brief = cls.get("brief") or ""
    if len(brief) > 60:
        brief = brief[:57] + "..."
    description_text = f" — {brief}" if brief else ""
    return f"{cls['name']} ({methods}m, {props}p){description_text}{marker}"


def _tree(cls: dict, data: dict) -> str:
    name, chain, nodes = cls["name"], data["chain"], data["nodes"]
    lines = [f"Class Hierarchy: {name}", ""]
    for level, parent in enumerate(chain):
        prefix = "    " * (level - 1) + "└── " if level else ""
        lines.append(prefix + _tree_node(parent, nodes.get(parent),
                                         target=parent == name))
    children = cls.get("children", [])
    indent = "    " * (len(chain) - 1)
    for index, child in enumerate(children[:20], start=1):
        branch = "└── " if index == len(children) else "├── "
        lines.append(indent + branch + _tree_node(child, nodes.get(child)))
    if len(children) > 20:
        lines.append(f"{indent}└── ... and {len(children) - 20} more")
    if len(cls["parents"]) > 1:
        lines.extend(
            ("", f"Also inherits from: {', '.join(cls['parents'][1:])}"))
    lines.extend(("", f"Source: {source_label(cls['source'])} API"))
    if url := cls.get("docsUrl"):
        lines.append(f"Docs: {url}")
    return "\n".join(lines)


def _source(record: dict, abbreviated: bool = False) -> str:
    label = source_label(record["classSource"], abbreviated=abbreviated)
    group = record.get("classGroup")
    return f"{label} > {group}" if group else label


def _specific(records: list[dict], kind: str) -> str:
    plural = "match" if len(records) == 1 else "matches"
    lines = [f"Found {len(records)} {kind} {plural}:\n"]
    for index, record in enumerate(records, start=1):
        cls = record["className"]
        member = record[MEMBERS[kind][1]]
        brief = member.get("description") or ""
        if kind == "enum":
            label = ("enum-like class" if brief.startswith("[Enum-like class]")
                     else f"in {cls}")
            lines.append(f"{index}. **{member['name']}** ({label})")
        elif kind == "method":
            lines.append(f"{index}. {cls}.{member['signature']}")
        else:
            lines.append(f"{index}. {cls}.{member['name']} : {member['type']}")
        if brief:
            lines.append(f"   {brief}")
        source = _source(record)
        if kind == "enum":
            lines.append(f"   Source: {source}")
            if values := member.get("values"):
                lines.append("   Values:")
                lines.extend(f"   - {_value(item)}" for item in values[:20])
                if len(values) > 20:
                    lines.append(
                        f"   - ... and {len(values) - 20} more values")
        else:
            lines.append(f"   Class: {cls} ({source})")
        lines.append("")
    return "\n".join(lines)


def _mixed_member(record: dict) -> str:
    kind = record["type"]
    outer, key = MEMBERS[kind]
    item = record[outer]
    member = item[key]
    prefix = f"**{kind.capitalize()}:** {item['className']}."
    if kind == "method":
        title = member["signature"]
    elif kind == "property":
        title = f"{member['name']} : {member['type']}"
    else:
        values = member.get("values", [])
        names = ", ".join(entry["name"] for entry in values[:5])
        if len(values) > 5:
            names += ", ..."
        title = f"{member['name']} {{ {names} }}"
    brief = member.get("description") or ""
    return f"{prefix}{title}\n{brief}\n({_source(item, abbreviated=True)})"


def _other_match(record: dict, class_only: bool) -> str:
    kind = record["type"]
    if kind == "class":
        suffix = "" if class_only else " (class)"
        return f"- {record['classInfo']['name']}{suffix}"
    outer, key = MEMBERS[kind]
    item = record[outer]
    name = item[key]["name"]
    if kind != "enum":
        name = f"{item['className']}.{name}"
    return f"- {name} ({kind})"


async def api_search(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    """Search API classes and members in the selected output format."""
    kind = args.get("type", "any")
    query = args["query"]
    params = {"limit": 10, **args, "type": kind}
    data = await worker_data(worker, PRIVATE_SEARCH_TOOL, params)
    results = data["results"]
    if not results:
        if kind == "any":
            return text_result(f'No results found for "{query}".')
        plural = {"class": "classes", "property": "properties"}.get(
            kind, kind + "s"
        )
        return text_result(f'No {plural} found matching "{query}".')
    if kind in MEMBERS:
        return text_result(_specific(results, kind))
    if "chain" in data:
        text = _tree(results[0]["classInfo"], data)
        if len(results) > 1:
            others = (_other_match(item, kind == "class")
                      for item in results[1:5])
            text += "\n\n---\nOther matches:\n" + "\n".join(others)
            if len(results) > 5:
                text += f"\n... and {len(results) - 5} more"
        return text_result(text)
    parts = []
    for record in results:
        if record["type"] == "class":
            parts.append(_class_result(record["classInfo"], len(results) == 1,
                                       data))
        else:
            parts.append(_mixed_member(record))
    return text_result(SEPARATOR.join(parts))
