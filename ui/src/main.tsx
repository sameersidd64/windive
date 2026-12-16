import { MotionConfig } from "motion/react";
import { createRoot } from "react-dom/client";
import { Island } from "./Island";
import { Overlay } from "./Overlay";
import { Panel } from "./Panel";
import "./index.css";

const view = new URLSearchParams(location.search).get("view");
createRoot(document.getElementById("root")!).render(
  <MotionConfig reducedMotion="user">
    {view === "overlay" ? <Overlay /> : view === "island" ? <Island /> : <Panel />}
  </MotionConfig>,
);
