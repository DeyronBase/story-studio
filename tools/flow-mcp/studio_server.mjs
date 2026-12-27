// Story Studio: свой экземпляр flow-mcp — JSON API на 127.0.0.1 без панели Studio.
// Порт, домашняя папка (профиль Chrome, токен) и папка картинок задаёт программа:
// FLOW_MCP_PORT, FLOW_MCP_HOME, FLOW_MCP_OUTPUT, FLOW_MCP_CDP_PORT (см. backend/src/storystudio/flow.py).
import { LocalCore } from "./dist/core.js";
import { PORT, startServer } from "./dist/server.js";

const role = await startServer(new LocalCore());
if (role !== "owner") {
  console.error(`Port ${PORT} is busy (${role}).`);
  process.exit(1);
}
console.log(`flow-mcp for Story Studio on http://127.0.0.1:${PORT}`);
