import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ConfigProvider } from "./contexts/ConfigContext";
import { getPortBridge, PortApp } from "./ports/PortApp";
import { attachCatalogBridge } from "./ports/catalogBridge";


document.addEventListener('contextmenu', event => event.preventDefault());

const portBridge = getPortBridge();
if (portBridge) attachCatalogBridge(portBridge);
createRoot(document.getElementById("root") as HTMLElement).render(
  <StrictMode>
    {portBridge ? <PortApp call={portBridge} /> : <ConfigProvider><App /></ConfigProvider>}
  </StrictMode>,
);
