import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { GestureCommand } from '../workers/gesture.worker';

export interface SpatialObstacle {
  x: number;
  y: number;
  z: number;
  radius: number;
}

export interface SpatialSnapshot {
  tick: number;
  backend: string;
  pose: { x: number; y: number; z: number; yaw_rad: number };
  rays: number[];
  obstacles: SpatialObstacle[];
  metadata?: { arena_radius?: number; ray_count?: number };
}

export interface SpatialArenaViewportProps {
  wsUrl?: string;
  width?: number;
  height?: number;
  fpsCap?: number;
  className?: string;
}

function defaultKernelWsUrl(): string {
  if (typeof window === 'undefined') return 'ws://127.0.0.1:8000/ws/kernel';
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/kernel`;
}

/**
 * Lightweight Canvas2D spatial arena viewport subscribed to `/ws/kernel` (`spatial` topic).
 * Caps frame cadence and pauses rendering when the browser tab is hidden to spare VRAM.
 */
export const SpatialArenaViewport: React.FC<SpatialArenaViewportProps> = ({
  wsUrl,
  width = 440,
  height = 300,
  fpsCap = 30,
  className,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const workerRef = useRef<Worker | null>(null);
  const latestRef = useRef<SpatialSnapshot | null>(null);
  const rpcIdRef = useRef(1);

  const [connected, setConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<SpatialSnapshot | null>(null);
  const [gestureEnabled, setGestureEnabled] = useState(false);
  const [lastGesture, setLastGesture] = useState<string>('off');

  const sendStep = useCallback((linearVel: number, angularVel: number) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== 1) return;
    const id = rpcIdRef.current++;
    ws.send(
      JSON.stringify({
        type: 'rpc',
        id,
        method: 'spatial.step',
        params: { linear_vel: linearVel, angular_vel: angularVel, dt_s: 0.2 },
      }),
    );
  }, []);

  const dispatchGesture = useCallback(
    (cmd: GestureCommand) => {
      setLastGesture(cmd.gesture);
      if (cmd.action === 'step_forward') sendStep(0.8, 0);
      else if (cmd.action === 'turn_left') sendStep(0.2, 0.8);
      else if (cmd.action === 'turn_right') sendStep(0.2, -0.8);
      else if (cmd.action === 'stop') sendStep(0, 0);
    },
    [sendStep],
  );

  useEffect(() => {
    if (!gestureEnabled) {
      setLastGesture('off');
      if (workerRef.current) {
        workerRef.current.terminate();
        workerRef.current = null;
      }
      return undefined;
    }
    if (typeof Worker === 'undefined') {
      setLastGesture('unsupported');
      return undefined;
    }
    try {
      const worker = new Worker(new URL('../workers/gesture.worker.ts', import.meta.url), {
        type: 'module',
      });
      workerRef.current = worker;
      setLastGesture('ready');
      worker.onmessage = (event: MessageEvent<GestureCommand>) => {
        if (event.data && typeof event.data.action === 'string') {
          dispatchGesture(event.data);
        }
      };
      return () => {
        worker.terminate();
        if (workerRef.current === worker) workerRef.current = null;
      };
    } catch {
      setLastGesture('unavailable');
      return undefined;
    }
  }, [gestureEnabled, dispatchGesture]);

  useEffect(() => {
    if (typeof WebSocket === 'undefined') return undefined;
    const url = wsUrl ?? defaultKernelWsUrl();
    let closed = false;
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      if (closed) return;
      setConnected(true);
      ws.send(JSON.stringify({ type: 'subscribe', id: rpcIdRef.current++, topic: 'spatial' }));
    };
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as Record<string, unknown>;
        const frame =
          msg.type === 'event' && msg.topic === 'spatial'
            ? (msg.payload as SpatialSnapshot)
            : msg.type === 'rpc_result' &&
                msg.result &&
                typeof msg.result === 'object' &&
                'snapshot' in (msg.result as Record<string, unknown>)
              ? ((msg.result as Record<string, unknown>).snapshot as SpatialSnapshot)
              : null;
        if (frame && frame.pose && Array.isArray(frame.rays)) {
          latestRef.current = frame;
          setSnapshot(frame);
        }
      } catch {
        /* ignore malformed socket frames */
      }
    };
    ws.onclose = () => {
      if (!closed) setConnected(false);
    };
    ws.onerror = () => {
      if (!closed) setConnected(false);
    };

    return () => {
      closed = true;
      wsRef.current = null;
      ws.close();
    };
  }, [wsUrl]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext('2d');
    if (!ctx) return undefined;

    const minIntervalMs = Math.max(16, Math.round(1000 / Math.max(1, fpsCap)));
    let rafId = 0;
    let lastDraw = 0;

    const draw = (ts: number) => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        rafId = window.requestAnimationFrame(draw);
        return;
      }
      if (ts - lastDraw >= minIntervalMs) {
        lastDraw = ts;
        const snap = latestRef.current;
        const cx = width / 2;
        const cy = height / 2;
        const radiusM = snap?.metadata?.arena_radius ?? 10;
        const scale = Math.min(width, height) / (radiusM * 2.3);

        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = '#070b14';
        ctx.fillRect(0, 0, width, height);

        // Arena boundary
        ctx.strokeStyle = 'rgba(96, 165, 250, 0.35)';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(cx, cy, radiusM * scale, 0, Math.PI * 2);
        ctx.stroke();

        // Crosshair axes
        ctx.strokeStyle = 'rgba(148, 163, 184, 0.14)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(cx - radiusM * scale, cy);
        ctx.lineTo(cx + radiusM * scale, cy);
        ctx.moveTo(cx, cy - radiusM * scale);
        ctx.lineTo(cx, cy + radiusM * scale);
        ctx.stroke();

        if (snap) {
          // Obstacles
          for (const obs of snap.obstacles) {
            ctx.fillStyle = 'rgba(244, 63, 94, 0.28)';
            ctx.strokeStyle = '#fb7185';
            ctx.beginPath();
            ctx.arc(cx + obs.x * scale, cy - obs.y * scale, Math.max(2, obs.radius * scale), 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
          }

          const ax = cx + snap.pose.x * scale;
          const ay = cy - snap.pose.y * scale;

          // Raycast LIDAR beams
          ctx.strokeStyle = 'rgba(45, 212, 191, 0.45)';
          ctx.lineWidth = 1;
          const rayCount = Math.max(1, snap.rays.length);
          snap.rays.forEach((dist, idx) => {
            const ang = snap.pose.yaw_rad + (2 * Math.PI * idx) / rayCount;
            const hx = cx + (snap.pose.x + Math.cos(ang) * dist) * scale;
            const hy = cy - (snap.pose.y + Math.sin(ang) * dist) * scale;
            ctx.beginPath();
            ctx.moveTo(ax, ay);
            ctx.lineTo(hx, hy);
            ctx.stroke();
          });

          // Agent marker + heading vector
          ctx.fillStyle = '#38bdf8';
          ctx.beginPath();
          ctx.arc(ax, ay, 5, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = '#e0f2fe';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(ax, ay);
          ctx.lineTo(ax + Math.cos(snap.pose.yaw_rad) * 14, ay - Math.sin(snap.pose.yaw_rad) * 14);
          ctx.stroke();
        }
      }
      rafId = window.requestAnimationFrame(draw);
    };

    rafId = window.requestAnimationFrame(draw);
    return () => window.cancelAnimationFrame(rafId);
  }, [width, height, fpsCap]);

  return (
    <section className={className} aria-label="Spatial arena viewport">
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 8,
          fontSize: 12,
          marginBottom: 6,
          flexWrap: 'wrap',
        }}
      >
        <strong>Spatial Arena ({snapshot?.backend ?? 'awaiting /ws/kernel'})</strong>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button
            type="button"
            aria-pressed={gestureEnabled}
            onClick={() => setGestureEnabled((prev) => !prev)}
            style={{ fontSize: 11, padding: '2px 8px', borderRadius: 6 }}
          >
            {gestureEnabled ? `Gestures: ${lastGesture}` : 'Enable gestures'}
          </button>
          <span>{connected ? `live · tick ${snapshot?.tick ?? 0}` : 'offline'}</span>
        </div>
      </div>
      <canvas
        ref={canvasRef}
        width={width}
        height={height}
        style={{ display: 'block', borderRadius: 10, border: '1px solid rgba(148,163,184,0.2)' }}
      />
      <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
        <button type="button" onClick={() => sendStep(0.8, 0)}>
          Forward
        </button>
        <button type="button" onClick={() => sendStep(0.2, 0.8)}>
          Turn Left
        </button>
        <button type="button" onClick={() => sendStep(0.2, -0.8)}>
          Turn Right
        </button>
        <button type="button" onClick={() => sendStep(0, 0)}>
          Stop
        </button>
      </div>
    </section>
  );
};

export default SpatialArenaViewport;
