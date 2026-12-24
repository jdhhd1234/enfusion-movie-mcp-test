import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Config } from "../config.js";
import { checkComponentDependencies } from "../utils/component-dependencies.js";
import {
  mergeAncestryComponents, parseTopLevelComponents, walkChain,
} from "../utils/prefab-ancestry.js";
import {
  generatePrefab, getPrefabFilename, getPrefabSubdirectory, type PrefabType,
} from "./prefab.js";
import { recipeLoader } from "./recipe-loader.js";

export function registerPythonPrefabWorker(server: McpServer, config: Config): void {
  server.registerTool("__enfusion_prefab", {
    inputSchema: {
      operation: z.enum(["ancestry", "generate"]),
      path: z.string().optional(),
      projectPath: z.string().optional(),
      name: z.string().optional(),
      prefabType: z.string().optional(),
      variant: z.string().optional(),
      parentPrefab: z.string().optional(),
      description: z.string().optional(),
      components: z.array(z.object({
        type: z.string(), properties: z.record(z.string()).optional(),
      })).optional(),
      ancestorComponents: z.array(z.object({
        type: z.string(), guid: z.string(), properties: z.record(z.string()),
      })).optional(),
    },
  }, async ({ operation, path, projectPath, name, prefabType, ...options }) => {
    const reply = (data: unknown) => ({
      content: [{ type: "text" as const, text: JSON.stringify(data) }],
    });
    if (operation === "ancestry" && path) {
      const { levels, warnings } = walkChain(path, config, projectPath);
      const merged = Array.from(mergeAncestryComponents(levels).values()).map(({ comp, source }) => ({
        comp, source: { depth: source.depth, path: source.path },
      }));
      const dependencies = checkComponentDependencies(merged.map(({ comp }) => comp));
      return reply({ levels: levels.map(({ depth, path, entityClass, rawContent }) => ({
        depth, path, entityClass, rawContent,
      })), warnings, merged, dependencies });
    }
    if (!name || !prefabType) throw new Error("A prefab name and type are required.");
    const type = prefabType as PrefabType;
    let recipe;
    try {
      recipe = recipeLoader.getRecipe(type, options.variant);
    } catch (error) {
      return reply({ recipeError: error instanceof Error ? error.message : String(error) });
    }
    const content = generatePrefab({ ...options, name, prefabType: type });
    const dependencies = checkComponentDependencies(
      Array.from(parseTopLevelComponents(content).values())
    );
    return reply({ content, dependencies, notes: recipe.postCreateNotes,
      directory: getPrefabSubdirectory(type, options.variant), file: getPrefabFilename(name),
    });
  });
}
