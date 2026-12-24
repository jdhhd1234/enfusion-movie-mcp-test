"""End-to-end compatibility checks for the Python MCP entry point."""

import asyncio
import io
import json
import os
import struct
import sys
import unittest
import zlib
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import anyio
import numpy as np
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image
from pydantic import AnyUrl


ROOT = Path(__file__).resolve().parents[1]


@asynccontextmanager
async def session(command, arguments, folder, **settings):
    spec = StdioServerParameters(
        command=command,
        args=[str(argument) for argument in arguments],
        cwd=folder,
        env={**os.environ, **settings},
    )
    with anyio.fail_after(30):
        async with stdio_client(spec) as streams:
            async with ClientSession(*streams) as client:
                info = await client.initialize()
                yield client, info


def node(folder, *, worker=False, **settings):
    arguments = [ROOT / "dist" / "index.js"]
    if worker:
        arguments.append("--python-worker")
    return session("node", arguments, folder, **settings)


def python(folder, **settings):
    return session(sys.executable, [ROOT / "enfusion_mcp"], folder, **settings)


def write_pak_fixture(path):
    """Write a PAK containing one compressed text file at its root."""
    name, raw = b"Packed.et", "GenericEntity {} // 패키지".encode()
    compressed = zlib.compress(raw)
    metadata = struct.pack(
        "<IIIIHBBI", 56, len(compressed), len(raw), 0, 0, 1, 6, 0
    )
    tree = b"\x00\x00" + struct.pack("<I", 1)
    tree += bytes((1, len(name))) + name + metadata

    def chunk(kind, data):
        return kind + struct.pack(">I", len(data)) + data

    archive = b"PAC1" + chunk(b"HEAD", bytes(28))
    archive += chunk(b"DATA", compressed) + chunk(b"FILE", tree)
    path.write_bytes(chunk(b"FORM", archive))


class FakeWorkbench:
    def __init__(self):
        self.mode = "edit"
        self.calls = []
        self.fail_capture = False

    async def handle(self, reader, writer):
        request = io.BytesIO(await reader.read())
        request.read(4)

        def read_string():
            (size,) = struct.unpack("<i", request.read(4))
            return request.read(size).decode("utf-8")

        read_string()
        read_string()
        params = json.loads(read_string())
        operation = params.pop("APIFunc")
        self.calls.append((operation, params))
        action = params.get("action")
        if operation == "EMCP_WB_EditorControl":
            if action in {"play", "stop"}:
                self.mode = "play" if action == "play" else "edit"
        response = {
            "status": "ok",
            "mode": self.mode,
            "name": "Stage",
            "entities": [{"name": "Stage"}],
        }
        if operation == "EMCP_WB_Terrain":
            response["height"] = 0
        if operation == "EMCP_WB_ListEntities":
            entities = [
                {"name": "Stage", "position": "10 3 20", "editorIndex": 0},
                {"name": "Outside", "position": "21 3 21"},
                {"name": "", "className": "GenericEntity",
                 "position": "20 8 30", "editorIndex": 4},
                {"name": "Unloaded", "position": "0 0 0", "positionKnown": 0},
            ]
            offset = params["offset"]
            response.update(
                offset=offset, totalCount=len(entities),
                entities=entities[offset:offset + 2],
            )
        if operation == "EMCP_WB_DeleteEntity" and params["name"] == "Missing":
            response.update(status="error", message="Entity missing")
        if operation in {
            "EMCP_WB_Basic_ScreenShot", "EMCP_WB_RAW_ScreenShot",
        }:
            path = params["path"]
            response.update(path=path, success=int(not self.fail_capture))
            if self.fail_capture:
                response.update(status="error", message="Capture failed")
            else:
                bitmap = Image.new("RGB", (2, 1), (21, 34, 55))
                asyncio.get_running_loop().call_later(
                    0.15, bitmap.save, f"{path}.png", "PNG"
                )
        data = json.dumps(response).encode("utf-8")
        writer.write(struct.pack("<i", 2) + b"Ok")
        writer.write(struct.pack("<i", len(data)) + data)
        await writer.drain()
        writer.close()
        await writer.wait_closed()


class PythonMcpTest(unittest.IsolatedAsyncioTestCase):
    async def test_offline_tools_and_mcp_catalog(self):
        with TemporaryDirectory() as folder:
            await self._check_offline(Path(folder))

    async def _check_offline(self, folder):
        project = folder / "addon"
        project.mkdir()
        game = folder / "game"
        assets = game / "addons" / "data"
        assets.mkdir(parents=True)
        (assets / "Demo.et").write_text("GenericEntity {}", encoding="utf-8")
        write_pak_fixture(game / "addons" / "data.pak")
        settings = {
            "ENFUSION_PROJECT_PATH": str(project),
            "ENFUSION_GAME_PATH": str(game),
            "ENFUSION_WORKBENCH_PATH": str(folder / "missing-tools"),
        }
        requests = [
            ("api_search", {"query": "IEntity", "type": "class"}),
            ("api_search", {"query": "IEntity", "format": "tree"}),
            ("api_search", {"query": "GetOrigin", "type": "method"}),
            ("api_search", {"query": "EOnFrame", "type": "any"}),
            ("api_search", {"query": "EPhysics", "type": "enum"}),
            ("api_search", {"query": "m_", "type": "property"}),
            ("component_search", {"category": "vehicle", "limit": 2}),
            ("component_search", {"event": "EOnFrame", "limit": 1}),
            ("wb_knowledge", {"query": "index"}),
            ("wb_knowledge", {"query": "environment", "max_files": 1}),
            ("game_browse", {}),
            ("game_read", {"path": "Demo.et"}),
            ("game_read", {"path": "Packed.et"}),
            ("asset_search", {"query": "Demo"}),
            ("asset_search", {"query": "Packed", "refresh": True}),
            ("mod", {"action": "validate", "checks": ["structure"]}),
            ("mod", {"action": "build", "addonName": "Addon"}),
        ]
        checks = [
            "## IEntity", "Class Hierarchy:", "method match", "EOnFrame",
            "enum", "propert", "component", "component", "Available Topics",
            "## ", "Packed.et", "GenericEntity", "패키지", "Demo.et",
            "Packed.et", "No .gproj file found", "Workbench not found",
        ]
        async with node(folder, worker=True, **settings) as (reference, _):
            worker_tools = {tool.name for tool in (
                await reference.list_tools()
            ).tools}
            prompts = await reference.list_prompts()
            resources = await reference.list_resources()
            templates = await reference.list_resource_templates()

        settings["VIRTUAL_ENV"] = str(Path(sys.executable).parents[1])
        async with node(folder, **settings) as (client, info):
            self.assertEqual(info.serverInfo.name, "enfusion-mcp")
            catalog = {tool.name: tool for tool in (
                await client.list_tools()
            ).tools}
            self.assertNotIn("api_search", worker_tools)
            self.assertNotIn("wb_launch", worker_tools)
            self.assertIn("api_search", catalog)
            self.assertIn("wb_launch", catalog)
            self.assertIn("wb_cleanup", catalog)
            self.assertIn("wb_undo_redo", catalog)
            self.assertIn("wb_entity_select", catalog)
            self.assertTrue(all(not name.startswith("__") for name in catalog))
            project_actions = catalog["project"].inputSchema["properties"]
            self.assertEqual(project_actions["action"]["enum"],
                             ["browse", "read", "write"])
            self.assertEqual(await client.list_prompts(), prompts)
            self.assertEqual(await client.list_resources(), resources)
            self.assertEqual(await client.list_resource_templates(), templates)
            for (name, args), expected in zip(requests, checks, strict=True):
                with self.subTest(tool=name, args=args):
                    actual = await client.call_tool(name, args)
                    self.assertIn(expected, actual.content[0].text)
                    self.assertEqual(actual.isError, args.get("action") ==
                                     "build")
            denied = await client.call_tool("__enfusion_workbench", {})
            self.assertTrue(denied.isError)
            invalid = await client.call_tool("api_search", {"query": 123})
            self.assertTrue(invalid.isError)

            operation = {"action": "write", "path": "project-marker.txt",
                         "content": "테스트"}
            result = await client.call_tool("project", operation)
            self.assertFalse(result.isError, result.content)
            text = (project / operation["path"]).read_text(encoding="utf-8")
            self.assertEqual(text, operation["content"])
            response = await client.call_tool("project", {
                "action": "read", "path": operation["path"],
            })
            self.assertEqual(response.content[0].text, text)
            operation["path"] = "../outside.txt"
            traversal = await client.call_tool("project", operation)
            self.assertTrue(traversal.isError)

            create = {"action": "create", "name": "Sample",
                      "prefabType": "generic"}
            result = await client.call_tool("prefab", create)
            self.assertFalse(result.isError, result.content)
            path = next(project.rglob("Sample.et")).relative_to(project)
            inspect = {"action": "inspect", "path": path.as_posix()}
            inspected = await client.call_tool("prefab", inspect)
            self.assertFalse(inspected.isError, inspected.content)
            self.assertIn(
                "Prefab Inheritance Chain", inspected.content[0].text
            )
            repeated = await client.call_tool("prefab", create)
            self.assertIn("File already exists", repeated.content[0].text)
            scaffold = await client.call_tool("mod", {
                "action": "create", "name": "NewAddon",
            })
            self.assertFalse(scaffold.isError, scaffold.content)
            new_project = project / "NewAddon" / "NewAddon.gproj"
            self.assertTrue(new_project.is_file())

            prompt = await client.get_prompt("modify-mod", {
                "projectPath": str(project), "task": "Update HUD text",
            })
            self.assertIn("Update HUD text", prompt.messages[0].content.text)
            uri = AnyUrl("enfusion://class/IEntity")
            resource = await client.read_resource(uri)
            self.assertIn('"name": "IEntity"', resource.contents[0].text)

    async def test_workbench_tools_against_local_tcp_fixture(self):
        fake = FakeWorkbench()
        server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            with TemporaryDirectory() as folder:
                await self._check_workbench(folder, fake, port)

    async def _check_workbench(self, folder, fake, port):
        settings = {"ENFUSION_WORKBENCH_HOST": "127.0.0.1",
                    "ENFUSION_WORKBENCH_PORT": str(port),
                    "ENFUSION_PROJECT_PATH": folder}
        requests = [
            ("wb_launch", {}),
            ("wb_connect", {}),
            ("wb_state", {}),
            ("wb_play", {"debugMode": False}),
            ("wb_entity_delete", {"name": "Blocked"}),
            ("wb_stop", {}),
            ("wb_save", {"path": "Worlds/Stage.ent"}),
            ("wb_open_resource", {"path": "Stage.et"}),
            ("wb_reload", {}),
            ("wb_entity_create", {"prefab": "Stage.et"}),
            ("wb_entity_delete", {"name": "Missing"}),
            ("wb_entity_list", {}),
            ("wb_entity_inspect", {"index": 0}),
            ("wb_entity_modify", {"name": "Stage", "action": "move",
                                  "value": "1 2 3"}),
            ("wb_component", {"entityName": "Stage", "action": "list"}),
            ("wb_terrain", {"action": "getHeight", "x": 0, "z": 1}),
            ("wb_layers", {"action": "list"}),
            ("wb_resources", {"action": "register", "path": "Stage.et"}),
            ("wb_prefabs", {"action": "getGuid", "templatePath": "Stage.et"}),
            ("wb_validate", {"action": "texture", "path": "Stage.edds"}),
            ("wb_undo_redo", {"action": "undo"}),
            ("wb_entity_select", {"action": "getSelected"}),
            ("wb_cleanup", {}),
        ]
        checks = [
            "Already Running", "Workbench Connected", "Workbench State",
            "Play Mode Started", "while in play mode", "Edit Mode Restored",
            "Save Complete", "Resource Opened", "Reload Complete",
            "Entity Created", "Entity missing", "**Entities**",
            "Entity: Stage", "Moved to 1 2 3", "has no components",
            "Height (Y):** 0",
            "No layers found", "Registered resource", "Prefab GUID",
            "Texture Validation Passed", "Undo Complete",
            "No entities selected", "No handler scripts installed",
        ]
        async with python(folder, **settings) as (client, _):
            for (name, args), expected in zip(requests, checks, strict=True):
                with self.subTest(tool=name, args=args):
                    actual = await client.call_tool(name, args)
                    self.assertIn(expected, actual.content[0].text)
                    self.assertEqual(actual.isError, "missing" in expected)

            tools = await client.list_tools()
            self.assertIn("wb_vision", {tool.name for tool in tools.tools})
            area = await client.call_tool("wb_entities_in_bounds", {
                "min": [10, 20], "max": [20, 30],
            })
            self.assertFalse(area.isError, area.content)
            result = area.structuredContent
            self.assertEqual(result["count"], 2)
            self.assertEqual(result["unresolved"], 1)
            self.assertEqual(result["objects"][1]["index"], 4)
            self.assertEqual(result["objects"][1]["position"], [20, 8, 30])
            volume = await client.call_tool("wb_entities_in_bounds", {
                "min": [10, 0, 20], "max": [20, 4, 30],
            })
            self.assertEqual(volume.structuredContent["count"], 1)
            invalid = await client.call_tool("wb_entities_in_bounds", {
                "min": [10, 20], "max": [20, 4, 30],
            })
            self.assertTrue(invalid.isError)
            path = Path(folder) / "scratchpad" / "capture.npy"
            captured = await client.call_tool("wb_vision", {"path": str(path)})
            self.assertFalse(captured.isError, captured.content[0].text)
            self.assertIn(
                f"Screenshot saved: {path}", captured.content[0].text
            )
            handler, params = fake.calls[-1]
            self.assertEqual(handler, "EMCP_WB_Basic_ScreenShot")
            capture_path = Path(params["path"])
            self.assertFalse(capture_path.is_relative_to(path.parent))
            self.assertFalse(capture_path.with_suffix(".png").exists())
            bitmap_path = path.with_suffix(".bmp")
            self.assertIn(str(bitmap_path), captured.content[0].text)
            pixels = np.load(path, allow_pickle=False)
            self.assertEqual(pixels.shape, (1, 2, 3))
            self.assertEqual(pixels.dtype, np.uint8)
            self.assertEqual(pixels[0, 0].tolist(), [21, 34, 55])
            with Image.open(bitmap_path) as bitmap:
                self.assertEqual(bitmap.format, "BMP")
                np.testing.assert_array_equal(np.asarray(bitmap), pixels)

            raw_path = Path(folder) / "raw.npy"
            raw = await client.call_tool("wb_vision", {
                "path": str(raw_path), "raw": True,
            })
            self.assertFalse(raw.isError, raw.content[0].text)
            self.assertEqual(fake.calls[-1][0], "EMCP_WB_RAW_ScreenShot")
            np.testing.assert_array_equal(np.load(raw_path), pixels)

            fake.fail_capture = True
            failed_path = Path(folder) / "failed.npy"
            failed = await client.call_tool("wb_vision", {
                "path": str(failed_path),
            })
            self.assertTrue(failed.isError)
            self.assertIn("Capture failed", failed.content[0].text)
            self.assertFalse(failed_path.exists())
            self.assertFalse(failed_path.with_suffix(".bmp").exists())
            requests_before = len(fake.calls)
            invalid = await client.call_tool("wb_vision", {
                "path": "capture.png",
            })
            self.assertTrue(invalid.isError)
            self.assertEqual(len(fake.calls), requests_before)
        blocked_command = ("EMCP_WB_DeleteEntity", {"name": "Blocked"})
        self.assertNotIn(blocked_command, fake.calls)
        self.assertIn(("EMCP_WB_EditorControl", {
            "action": "play", "debugMode": False,
        }), fake.calls)
        self.assertIn(("EMCP_WB_Terrain", {
            "action": "getHeight", "x": "0", "z": "1",
        }), fake.calls)
