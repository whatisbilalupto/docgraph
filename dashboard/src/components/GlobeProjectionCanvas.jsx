import React, { useEffect, useMemo, useRef, useState } from "react";

const HEALTH_COLOR = {
  healthy: "#22C55E",
  warning: "#F59E0B",
  critical: "#EF4444",
  orphan: "#A855F7",
  archived: "#64748B",
};

const GUIDE_CENTERS = {
  "install-guide": { lat: 0.45, lon: -0.7 },
  "admin-guide": { lat: 0.35, lon: 0.65 },
  "command-reference": { lat: -0.3, lon: -0.9 },
  "configuration-guide": { lat: -0.35, lon: 0.8 },
  "troubleshooting-guide": { lat: 0.05, lon: 2.3 },
};

function hashUnit(seedStr, offset = 0) {
  let h = 2166136261 + offset;
  for (let i = 0; i < seedStr.length; i += 1) {
    h ^= seedStr.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return ((h >>> 0) % 1000) / 1000;
}

export default function GlobeProjectionCanvas({
  nodes = [],
  edges = [],
  selectedNodeKey = "",
  onSelectNode,
}) {
  const canvasRef = useRef(null);
  const [rotY, setRotY] = useState(0.35);
  const [rotX, setRotX] = useState(0.22);
  const [zoom, setZoom] = useState(1);
  const dragRef = useRef(null);
  const projectedRef = useRef([]);

  const spherePoints = useMemo(() => {
    return nodes.map((n) => {
      const center = GUIDE_CENTERS[n.guide] || { lat: 0, lon: 0 };
      const u = (hashUnit(n.node_key || n.id, 1) - 0.5) * 0.72;
      const v = (hashUnit(n.node_key || n.id, 2) - 0.5) * 0.78;
      const lat = Math.max(-1.35, Math.min(1.35, center.lat + u));
      const lon = center.lon + v;
      const x = Math.cos(lat) * Math.sin(lon);
      const y = Math.sin(lat);
      const z = Math.cos(lat) * Math.cos(lon);
      return { node: n, x, y, z };
    });
  }, [nodes]);

  const pointMap = useMemo(() => {
    const m = new Map();
    for (const p of spherePoints) m.set(p.node.node_key, p);
    return m;
  }, [spherePoints]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    const cx = w / 2;
    const cy = h / 2;
    const radius = Math.min(w, h) * 0.36 * zoom;

    ctx.clearRect(0, 0, w, h);

    const project = (x, y, z) => {
      const x1 = x * Math.cos(rotY) - z * Math.sin(rotY);
      const z1 = x * Math.sin(rotY) + z * Math.cos(rotY);
      const y2 = y * Math.cos(rotX) - z1 * Math.sin(rotX);
      const z2 = y * Math.sin(rotX) + z1 * Math.cos(rotX);
      return { sx: cx + x1 * radius, sy: cy - y2 * radius, z: z2 };
    };

    // Sphere wireframe graticules
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.stroke();

    for (let latDeg = -60; latDeg <= 60; latDeg += 30) {
      const lat = (latDeg * Math.PI) / 180;
      ctx.beginPath();
      for (let lonDeg = 0; lonDeg <= 360; lonDeg += 10) {
        const lon = (lonDeg * Math.PI) / 180;
        const p = project(
          Math.cos(lat) * Math.sin(lon),
          Math.sin(lat),
          Math.cos(lat) * Math.cos(lon)
        );
        if (lonDeg === 0) ctx.moveTo(p.sx, p.sy);
        else ctx.lineTo(p.sx, p.sy);
      }
      ctx.stroke();
    }

    // Great-circle arcs (bounded to first 140 edges for crisp frame rate)
    for (const e of edges.slice(0, 140)) {
      const a = pointMap.get(e.source);
      const b = pointMap.get(e.target);
      if (!a || !b) continue;
      const pa = project(a.x, a.y, a.z);
      const pb = project(b.x, b.y, b.z);
      if (pa.z < -0.2 && pb.z < -0.2) continue;
      const mx = (a.x + b.x) * 0.65;
      const my = (a.y + b.y) * 0.65;
      const mz = (a.z + b.z) * 0.65;
      const pm = project(mx, my, mz);

      ctx.save();
      if (e.edge_type === "CONREFS") {
        ctx.strokeStyle = "rgba(245, 158, 11, 0.72)";
        ctx.setLineDash([4, 4]);
      } else {
        ctx.strokeStyle = "rgba(100, 116, 139, 0.25)";
      }
      ctx.lineWidth = e.edge_type === "CONREFS" ? 1.4 : 0.8;
      ctx.beginPath();
      ctx.moveTo(pa.sx, pa.sy);
      ctx.quadraticCurveTo(pm.sx, pm.sy, pb.sx, pb.sy);
      ctx.stroke();
      ctx.restore();
    }

    const drawn = spherePoints
      .map((pt) => ({ node: pt.node, ...project(pt.x, pt.y, pt.z) }))
      .sort((a, b) => a.z - b.z);

    projectedRef.current = drawn;
    for (const item of drawn) {
      const isSel = item.node.node_key === selectedNodeKey;
      const color = HEALTH_COLOR[item.node.health] || "#22C55E";
      const alpha = item.z < 0 ? 0.25 : 0.95;
      const r = isSel ? 6 : item.z > 0 ? 3.2 : 2.2;

      ctx.save();
      ctx.globalAlpha = alpha;
      if (isSel) {
        ctx.beginPath();
        ctx.arc(item.sx, item.sy, 11, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(59, 130, 246, 0.35)";
        ctx.fill();
      }
      ctx.beginPath();
      ctx.arc(item.sx, item.sy, r, 0, Math.PI * 2);
      ctx.fillStyle = isSel ? "#3B82F6" : color;
      ctx.fill();
      ctx.restore();
    }
  }, [spherePoints, edges, pointMap, rotX, rotY, zoom, selectedNodeKey]);

  const handleMouseDown = (e) => {
    dragRef.current = { x: e.clientX, y: e.clientY, moved: false };
  };

  const handleMouseMove = (e) => {
    if (!dragRef.current) return;
    const dx = e.clientX - dragRef.current.x;
    const dy = e.clientY - dragRef.current.y;
    if (Math.abs(dx) > 2 || Math.abs(dy) > 2) dragRef.current.moved = true;
    setRotY((r) => r + dx * 0.006);
    setRotX((r) => Math.max(-1.1, Math.min(1.1, r + dy * 0.006)));
    dragRef.current.x = e.clientX;
    dragRef.current.y = e.clientY;
  };

  const handleMouseUp = (e) => {
    const wasMoved = dragRef.current?.moved;
    dragRef.current = null;
    if (wasMoved || !canvasRef.current || !onSelectNode) return;
    const rect = canvasRef.current.getBoundingClientRect();
    const mx = ((e.clientX - rect.left) / rect.width) * canvasRef.current.width;
    const my = ((e.clientY - rect.top) / rect.height) * canvasRef.current.height;
    let best = null;
    let bestDist = 16;
    for (const item of projectedRef.current) {
      if (item.z < -0.1) continue;
      const d = Math.hypot(item.sx - mx, item.sy - my);
      if (d < bestDist) {
        bestDist = d;
        best = item.node;
      }
    }
    if (best) onSelectNode(best);
  };

  return (
    <div className="relative w-full h-full flex items-center justify-center overflow-hidden">
      <canvas
        ref={canvasRef}
        width={900}
        height={560}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        data-testid="globe-canvas"
        className="w-full h-full max-w-[900px] max-h-[560px] cursor-grab active:cursor-grabbing"
      />
      <div className="absolute bottom-3 right-3 flex items-center gap-1.5 bg-surface/90 border border-outline rounded px-2 py-1">
        <button type="button" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(1.8, z + 0.15))} className="dg-btn px-2 py-0.5 text-[11px]">
          +
        </button>
        <button type="button" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.6, z - 0.15))} className="dg-btn px-2 py-0.5 text-[11px]">
          -
        </button>
        <button
          type="button"
          aria-label="Fit globe"
          onClick={() => {
            setRotX(0.22);
            setRotY(0.35);
            setZoom(1);
          }}
          className="dg-btn px-2 py-0.5 text-[11px]"
        >
          Fit Globe
        </button>
      </div>
    </div>
  );
}
