// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { SpatialArenaViewport } from '../components/SpatialArenaViewport';
import { classifyHandLandmarks, type HandLandmark } from '../workers/gesture.worker';

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  readyState = 1;
  sent: Array<Record<string, unknown>> = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }

  send(raw: string): void {
    this.sent.push(JSON.parse(raw) as Record<string, unknown>);
  }

  close(): void {
    this.readyState = 3;
    this.onclose?.();
  }
}

describe('SpatialArenaViewport & gesture worker', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
    FakeWebSocket.instances = [];
    vi.stubGlobal('WebSocket', FakeWebSocket);
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
    vi.unstubAllGlobals();
  });

  it('subscribes to /ws/kernel spatial topic, renders live backend tick, and sends spatial.step RPC', async () => {
    await act(async () => {
      root.render(<SpatialArenaViewport wsUrl="ws://localhost:8000/ws/kernel" />);
    });

    const ws = FakeWebSocket.instances[0];
    expect(ws).toBeTruthy();

    await act(async () => {
      ws.onopen?.();
      ws.onmessage?.({
        data: JSON.stringify({
          type: 'event',
          topic: 'spatial',
          payload: {
            tick: 7,
            backend: 'native_c99_1.0.0-c99',
            pose: { x: 1.2, y: -0.4, z: 0, yaw_rad: 0.3 },
            rays: [2.0, 3.1, 4.2, 5.0, 6.1, 4.4, 3.0, 2.5],
            obstacles: [{ x: 4, y: 0, z: 0, radius: 0.8 }],
            metadata: { arena_radius: 10, ray_count: 8 },
          },
        }),
      });
    });

    expect(ws.sent[0]).toMatchObject({ type: 'subscribe', topic: 'spatial' });
    expect(container.textContent).toContain('native_c99_1.0.0-c99');
    expect(container.textContent).toContain('tick 7');

    const forwardBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('Forward'),
    );
    expect(forwardBtn).toBeTruthy();
    await act(async () => {
      forwardBtn?.click();
    });
    expect(ws.sent[1]).toMatchObject({
      type: 'rpc',
      method: 'spatial.step',
      params: { linear_vel: 0.8, angular_vel: 0, dt_s: 0.2 },
    });

    const gestureBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('Enable gestures'),
    );
    expect(gestureBtn).toBeTruthy();
    await act(async () => {
      gestureBtn?.click();
    });
    expect(gestureBtn?.getAttribute('aria-pressed')).toBe('true');
  });

  it('classifies pinch and fist hand landmarks deterministically', () => {
    const base: HandLandmark[] = Array.from({ length: 21 }, () => ({ x: 0.5, y: 0.5 }));
    base[0] = { x: 0.5, y: 0.8 };
    base[4] = { x: 0.5, y: 0.4 };
    base[8] = { x: 0.51, y: 0.41 };
    expect(classifyHandLandmarks(base).gesture).toBe('pinch');

    const fist: HandLandmark[] = Array.from({ length: 21 }, () => ({ x: 0.5, y: 0.5 }));
    fist[0] = { x: 0.5, y: 0.55 };
    fist[4] = { x: 0.2, y: 0.2 };
    expect(classifyHandLandmarks(fist).gesture).toBe('fist');
  });
});
