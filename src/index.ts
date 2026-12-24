#!/usr/bin/env node

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { registerTools } from "./server.js";
import { loadConfig } from "./config.js";
import { logger } from "./utils/logger.js";

const require = createRequire(import.meta.url);
const { version } = require("../package.json");

if (process.argv.includes("--python-worker")) {
  const server = new McpServer({ name: "enfusion-mcp", version });
  registerTools(server, loadConfig());
  await server.connect(new StdioServerTransport());
  logger.info("enfusion-mcp worker started");
} else {
  const root = fileURLToPath(new URL("..", import.meta.url));
  const windows = process.platform === "win32";
  const executable = windows ? ["Scripts", "python.exe"] : ["bin", "python"];
  const environments = [process.env.VIRTUAL_ENV, join(root, ".venv")];
  const python = environments.flatMap((env) => env ? [join(env, ...executable)] : [])
    .find((candidate) => existsSync(candidate)) ?? (windows ? "python" : "python3");
  const child = spawn(python, [join(root, "enfusion_mcp")], {
    stdio: "inherit",
    windowsHide: true,
  });
  const interrupt = () => child.kill("SIGINT");
  const terminate = () => child.kill("SIGTERM");
  process.on("SIGINT", interrupt);
  process.on("SIGTERM", terminate);
  child.once("error", (error) => {
    logger.error(`Could not start Python with ${python}: ${error.message}`);
  });
  child.once("close", (code) => {
    process.off("SIGINT", interrupt);
    process.off("SIGTERM", terminate);
    process.exitCode = code ?? 1;
  });
}
