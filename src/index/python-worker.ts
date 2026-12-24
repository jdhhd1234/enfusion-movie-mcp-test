import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { SearchEngine } from "./search-engine.js";
import { validateMod } from "../utils/mod-validation.js";

/** Use the existing search index to provide raw records to Python tools. */
export function registerPythonSearchWorker(server: McpServer, index: SearchEngine): void {
  server.registerTool("__enfusion_mod_checks", {
    inputSchema: {
      path: z.string(),
      checks: z.array(z.enum([
        "structure", "gproj", "scripts", "prefabs", "configs", "references", "naming",
      ])).optional(),
    },
  }, async ({ path, checks }) => ({
    content: [{ type: "text" as const, text: JSON.stringify(validateMod(path, index, checks)) }],
  }));

  server.registerTool("__enfusion_search", {
    inputSchema: {
      type: z.enum(["class", "method", "enum", "property", "any", "component"]),
      query: z.string().optional(),
      source: z.enum(["arma", "enfusion", "all"]).default("all"),
      limit: z.number().min(1).max(50),
      format: z.enum(["detailed", "tree"]).default("detailed"),
      category: z.enum([
        "character", "vehicle", "weapon", "damage", "inventory", "ai", "ui",
        "editor", "camera", "sound", "general", "any",
      ]).optional(),
      event: z.string().optional(),
    },
  }, async ({ type, query, source, limit, format, category, event }) => {
    const reply = (data: unknown) => ({
      content: [{ type: "text" as const, text: JSON.stringify(data) }],
    });
    if (type === "component") {
      return reply({ results: index.searchComponents({ query, category, event, source, limit }) });
    }
    const q = query ?? "";
    if (type === "enum") return reply({ results: index.searchEnums(q, source, limit) });
    if (type === "method") return reply({ results: index.searchMethods(q, source, limit) });
    if (type === "property") return reply({ results: index.searchProperties(q, source, limit) });
    const results = type === "class"
      ? index.searchClasses(q, source, limit).map((classInfo) => ({ type: "class", classInfo }))
      : index.searchAny(q, source, limit);
    const cls = results[0]?.classInfo;
    if (!cls || (format !== "tree" && results.length !== 1)) return reply({ results });
    const chain = index.getInheritanceChain(cls.name);
    if (format === "tree") {
      const nodes = [...chain, ...cls.children.slice(0, 20)].map((name) => [name, index.getClass(name)]);
      return reply({ results, chain, nodes: Object.fromEntries(nodes) });
    }
    const inherited = cls.parents.length ? index.getInheritedMembersLimited(cls.name, 3) : null;
    const siblings = cls.group ? index.getGroup(cls.group)?.classes.filter((name) => name !== cls.name) : [];
    return reply({ results, inherited, siblings, ancestorCount: chain.length - 1 });
  });
}
