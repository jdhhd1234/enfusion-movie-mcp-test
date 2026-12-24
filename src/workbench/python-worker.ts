import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { basename, dirname, resolve } from "node:path";
import type { Config } from "../config.js";
import type { WorkbenchClient } from "./client.js";
import { requireEditMode, requirePlayMode } from "./status.js";

export const PYTHON_WORKBENCH_TOOL = "__enfusion_workbench";

/** Share one Workbench connection with native Python tool handlers. */
export function registerPythonWorkbenchWorker(
  server: McpServer,
  client: WorkbenchClient,
  config: Config
): void {
  server.registerTool(PYTHON_WORKBENCH_TOOL, {
    inputSchema: {
      operation: z.enum([
        "ping", "launch", "EMCP_WB_Ping", "EMCP_WB_GetState",
        "EMCP_WB_EditorControl", "EMCP_WB_Reload", "EMCP_WB_CreateEntity",
        "EMCP_WB_Basic_ScreenShot", "EMCP_WB_RAW_ScreenShot",
        "EMCP_WB_DeleteEntity", "EMCP_WB_ListEntities", "EMCP_WB_GetEntity",
        "EMCP_WB_ModifyEntity", "EMCP_WB_Components", "EMCP_WB_Terrain",
        "EMCP_WB_Layers", "EMCP_WB_Resources", "EMCP_WB_Prefabs",
        "GetResourceInfo", "GetPrefabGUID", "LocatePrefabsFromPath",
        "MaterialValidator", "TextureValidator",
      ]),
      params: z.record(z.unknown()).default({}),
      timeout: z.number().positive().optional(),
      mode: z.enum(["edit", "play"]).optional(),
      actionLabel: z.string().default("perform this action"),
    },
  }, async ({ operation, params, timeout, mode, actionLabel }) => {
    const reply = (body: Record<string, unknown>) => ({
      content: [{ type: "text" as const, text: JSON.stringify({ ...body, state: client.state }) }],
    });
    const blocked = mode === "edit" ? requireEditMode(client, actionLabel)
      : mode === "play" ? requirePlayMode(client, actionLabel) : null;
    if (blocked) return reply({ blocked });

    try {
      if (operation === "ping") return reply({ data: await client.ping() });
      if (operation === "launch") {
        const path = typeof params.gprojPath === "string" ? params.gprojPath : undefined;
        if (path) config.defaultMod = basename(dirname(resolve(path)));
        const alreadyRunning = await client.ping();
        if (!alreadyRunning) await client.ensureRunning(path);
        return reply({ data: { alreadyRunning } });
      }
      return reply({ data: await client.call(operation, params, { timeout }) });
    } catch (error) {
      return reply({ error: error instanceof Error ? error.message : String(error) });
    }
  });
}
