import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { registerWikiSearch } from "./tools/typescript/wiki-search.js";
import { registerWikiRead } from "./tools/typescript/wiki-read.js";
import { registerProjectReadBrowse } from "./tools/typescript/project-read-browse.js";
import { registerScriptCreate } from "./tools/typescript/script-create.js";
import { registerModCreate } from "./tools/typescript/mod-create.js";
import { registerConfigCreate } from "./tools/typescript/config-create.js";
import { registerServerConfig } from "./tools/typescript/server-config.js";
import { registerLayoutCreate } from "./tools/typescript/layout-create.js";
import { registerLayoutRecipe } from "./tools/typescript/layout-recipe.js";
import { registerMenuCreate } from "./tools/typescript/menu-create.js";
import { registerGamemodeScaffold } from "./tools/typescript/gamemode-scaffold.js";
import { registerCreateModPrompt } from "./prompts/create-mod.js";
import { registerModifyModPrompt } from "./prompts/modify-mod.js";
import { registerClassResource } from "./resources/class-resource.js";
import { registerPatternResource } from "./resources/pattern-resource.js";
import { registerGroupResource } from "./resources/group-resource.js";
import { SearchEngine } from "./index/search-engine.js";
import { registerPythonSearchWorker } from "./index/python-worker.js";
import { PatternLibrary } from "./patterns/loader.js";
import { WorkbenchClient } from "./workbench/client.js";
import { registerPythonWorkbenchWorker } from "./workbench/python-worker.js";
import { registerPythonPakWorker } from "./pak/python-worker.js";
import { registerPythonPrefabWorker } from "./templates/python-worker.js";
import { registerWbCleanup } from "./tools/typescript/wb-cleanup.js";
import { registerWbDiagnose } from "./tools/typescript/wb-diagnose.js";
import { registerWbUndoRedo } from "./tools/typescript/wb-undo-redo.js";
import { registerWbExecuteAction } from "./tools/typescript/wb-execute-action.js";
import { registerWbEntitySelect } from "./tools/typescript/wb-entity-select.js";
import { registerWbReadProps } from "./tools/typescript/wb-read-props.js";
import { registerWbClipboard } from "./tools/typescript/wb-clipboard.js";
import { registerWbScriptEditor } from "./tools/typescript/wb-script-editor.js";
import { registerWbLocalization } from "./tools/typescript/wb-localization.js";
import { registerWbProjects } from "./tools/typescript/wb-projects.js";
import { registerGameDuplicate } from "./tools/typescript/game-duplicate.js";
import { registerWbEntityDuplicate } from "./tools/typescript/wb-entity-duplicate.js";
import { registerWorkshopInfo } from "./tools/typescript/workshop-info.js";
import { registerScenarioTools } from "./tools/typescript/wb-scenario.js";
import { registerScenarioCreate } from "./tools/typescript/scenario-create.js";
import { registerAnimationGraph } from "./tools/typescript/animation-graph.js";
import { registerBuildingSetup } from "./tools/typescript/building-setup.js";
import type { Config } from "./config.js";

export function registerTools(server: McpServer, config: Config): void {
  const searchEngine = new SearchEngine(config.dataDir);
  const patterns = new PatternLibrary(config.patternsDir);

  // Phase 0 tools
  registerWikiSearch(server, searchEngine);
  registerWikiRead(server, searchEngine);
  registerProjectReadBrowse(server, config);

  // Phase 1 tools
  registerModCreate(server, config, patterns);
  registerScriptCreate(server, config, searchEngine);

  // Phase 3 tools
  registerConfigCreate(server, config);
  registerServerConfig(server, config);
  registerLayoutCreate(server, config);
  registerLayoutRecipe(server, config);
  registerMenuCreate(server, config);
  registerGamemodeScaffold(server, config);

  // Workbench Live Control tools (Phase 4)
  const wbClient = new WorkbenchClient(
    config.workbenchHost,
    config.workbenchPort,
    config
  );
  if (process.argv.includes("--python-worker")) {
    registerPythonWorkbenchWorker(server, wbClient, config);
    registerPythonPakWorker(server, config);
    registerPythonSearchWorker(server, searchEngine);
    registerPythonPrefabWorker(server, config);
  }
  registerWbCleanup(server, wbClient);
  registerWbDiagnose(server, wbClient);
  registerWbUndoRedo(server, wbClient);
  registerWbExecuteAction(server, wbClient);
  registerWbEntitySelect(server, wbClient);
  registerWbReadProps(server, wbClient);
  registerWbClipboard(server, wbClient);
  registerWbScriptEditor(server, wbClient);
  registerWbLocalization(server, wbClient);
  registerWbProjects(server, wbClient);
  registerScenarioTools(server, wbClient);
  registerScenarioCreate(server, config);

  // Base game access tools
  registerGameDuplicate(server, config, wbClient);
  registerWbEntityDuplicate(server, config, wbClient);
  registerWorkshopInfo(server, config);
  registerAnimationGraph(server, config);
  registerBuildingSetup(server, config);

  // MCP Prompts
  registerCreateModPrompt(server, patterns);
  registerModifyModPrompt(server);

  // MCP Resources
  registerClassResource(server, searchEngine);
  registerPatternResource(server, patterns);
  registerGroupResource(server, searchEngine);
}
