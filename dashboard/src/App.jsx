import React from "react";
import { ReactFlow, Background, Controls } from "@xyflow/react";

const initialNodes = [
  {
    id: "docgraph-root",
    position: { x: 120, y: 100 },
    data: { label: "DocGraph Knowledge Graph" },
  },
];

const initialEdges = [];

export default function App() {
  return (
    <div style={{ width: "100vw", height: "100vh", fontFamily: "system-ui, sans-serif" }}>
      <header
        style={{
          padding: "12px 20px",
          borderBottom: "1px solid #e2e8f0",
          background: "#0f172a",
          color: "#f8fafc",
        }}
      >
        <strong>DocGraph Dashboard</strong> — DITA Knowledge Graph &amp; Impact Analyzer
      </header>
      <div style={{ width: "100%", height: "calc(100vh - 49px)" }}>
        <ReactFlow nodes={initialNodes} edges={initialEdges} fitView>
          <Background />
          <Controls />
        </ReactFlow>
      </div>
    </div>
  );
}
