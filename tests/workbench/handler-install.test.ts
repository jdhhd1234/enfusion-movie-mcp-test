import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { WorkbenchClient } from "../../src/workbench/client.js";

describe("handler installation", () => {
  let modDir: string;

  beforeEach(() => {
    modDir = mkdtempSync(join(tmpdir(), "emcp-install-"));
  });
  afterEach(() => rmSync(modDir, { recursive: true, force: true }));

  it("adds both screenshot handlers and drops the superseded file", () => {
    const handlers = join(modDir, "Scripts", "WorkbenchGame", "EnfusionMCP");
    mkdirSync(handlers, { recursive: true });
    writeFileSync(join(handlers, "EMCP_WB_Vision.c"), "class EMCP_WB_Basic_ScreenShot {}");
    writeFileSync(join(handlers, "Custom.c"), "// user file");

    const client = new WorkbenchClient("127.0.0.1", 1);
    (client as unknown as { installHandlerScripts(dir: string): void })
      .installHandlerScripts(modDir);

    expect(existsSync(join(handlers, "EMCP_WB_Vision.c"))).toBe(false);
    expect(existsSync(join(handlers, "EMCP_WB_Basic_ScreenShot.c"))).toBe(true);
    expect(existsSync(join(handlers, "EMCP_WB_RAW_ScreenShot.c"))).toBe(true);
    expect(existsSync(join(handlers, "Custom.c"))).toBe(true);
  });
});
