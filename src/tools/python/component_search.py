"""Find Enfusion components and describe their script events."""

import re

from mcp import ClientSession, types

from .api_search import (
    PRIVATE_SEARCH_TOOL,
    SEPARATOR,
    append_members,
    description,
    source_label,
)
from .results import text_result, worker_data


EVENT_NAME = re.compile(r"^(EOn|On)[A-Z]")


def _method(record: dict) -> str:
    return record["signature"] + description(record)


def _property(record: dict) -> str:
    return f"{record['type']} **{record['name']}**" + description(record)


def _format(result: dict, verbose: bool) -> str:
    cls = result["component"]
    lines = [f"## {cls['name']}", f"Source: {source_label(cls['source'])} API",
             f"Category: {', '.join(result['categories'])}"]
    if parents := cls.get("parents"):
        lines.append(f"Extends: {', '.join(parents)}")
    if group := cls.get("group"):
        lines.append(f"Group: {group}")
    if brief := cls.get("brief"):
        lines.extend(("", brief))
    if verbose and cls.get("description") not in {None, "", brief}:
        lines.extend(("", cls["description"]))
    methods = cls.get("methods", [])
    protected = cls.get("protectedMethods", [])
    if events := result.get("eventHandlers"):
        signatures = {}
        for item in methods + protected:
            signatures.setdefault(item["name"], _method(item))
        lines.extend(("", f"### Event Handlers ({len(events)})"))
        lines.extend(
            f"- {signatures.get(event, event + '()')}" for event in events)
    if verbose:
        for title, records in (("Public Methods", methods),
                               ("Protected Methods", protected)):
            records = [item for item in records
                       if not EVENT_NAME.match(item["name"])]
            append_members(lines, title, records, _method, 10)
        append_members(lines, "Properties", cls.get("properties", []),
                       _property, 10)
        if children := cls.get("children"):
            label = f"Direct subclasses: {', '.join(children[:10])}"
            if len(children) > 10:
                label += f" ... and {len(children) - 10} more"
            lines.extend(("", label))
    if url := cls.get("docsUrl"):
        lines.extend(("", f"Docs: {url}"))
    return "\n".join(lines)


async def component_search(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    """Search component records using the public filters and limits."""
    data = await worker_data(worker, PRIVATE_SEARCH_TOOL, {
        "limit": 20, "category": "any", **args, "type": "component",
    })
    results = data["results"]
    if not results:
        filters = []
        for key in ("query", "category", "event"):
            value = args.get(key)
            if value and (key != "category" or value != "any"):
                filters.append(f'{key} "{value}"')
        label = f" matching {', '.join(filters)}" if filters else ""
        return text_result(
            f"No components found{label}. Try broadening your search — "
            "use a shorter query, remove the category filter, or search "
            "without an event filter."
        )
    plural = "component" if len(results) == 1 else "components"
    header = f"Found {len(results)} {plural}:\n"
    return text_result(header + SEPARATOR.join(
        _format(record, len(results) == 1) for record in results
    ))
