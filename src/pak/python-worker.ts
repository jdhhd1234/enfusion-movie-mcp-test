import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Config } from "../config.js";
import { resolveGameDataPath } from "../utils/game-paths.js";
import { PakVirtualFS } from "./vfs.js";

/** Expose the existing PAK reader to the native Python game tools. */
export function registerPythonPakWorker(server: McpServer, config: Config): void {
  server.registerTool("__enfusion_pak", {
    inputSchema: {
      operation: z.enum(["roots", "list", "paths", "stat", "read"]),
      path: z.string().default(""),
    },
  }, async ({ operation, path }) => {
    const reply = (data: unknown) => ({
      content: [{ type: "text" as const, text: JSON.stringify(data) }],
    });
    if (operation === "roots") {
      return reply({ game: config.gamePath, data: resolveGameDataPath(config.gamePath) });
    }
    const pak = PakVirtualFS.get(config.gamePath);
    if (operation === "list") return reply(pak?.listDir(path) ?? []);
    if (operation === "paths") return reply(pak?.allFilePaths() ?? []);
    if (!pak?.exists(path)) return reply(null);
    const size = pak.fileSize(path);
    const readText = operation === "read" && size <= 512_000;
    return reply({ size, text: readText ? pak.readTextFile(path) : null });
  });
}
