/**
 * Off-main-thread hand-gesture worker replacing the standalone Python :4890 MediaPipe server.
 * Accepts normalized 21-point hand landmark frames from any client-side WASM/WebGPU detector
 * and emits compact GestureCommand messages for the Knowledge Graph & Spatial Arena viewport.
 */

export interface HandLandmark {
  x: number;
  y: number;
  z?: number;
}

export type GestureName = 'pinch' | 'open_palm' | 'fist' | 'point_left' | 'point_right' | 'idle';

export interface GestureCommand {
  gesture: GestureName;
  action: 'zoom' | 'orbit' | 'step_forward' | 'turn_left' | 'turn_right' | 'stop';
  confidence: number;
  ts: number;
}

function dist2d(a: HandLandmark, b: HandLandmark): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/** Deterministic landmark-to-gesture classifier (pure function, safe to unit test). */
export function classifyHandLandmarks(points: HandLandmark[]): GestureCommand {
  const ts = Date.now();
  if (!Array.isArray(points) || points.length < 21) {
    return { gesture: 'idle', action: 'stop', confidence: 0, ts };
  }

  const wrist = points[0];
  const thumbTip = points[4];
  const indexTip = points[8];
  const middleTip = points[12];
  const ringTip = points[16];
  const pinkyTip = points[20];
  const indexMcp = points[5];

  const pinchDist = dist2d(thumbTip, indexTip);
  const spread =
    (dist2d(indexTip, wrist) +
      dist2d(middleTip, wrist) +
      dist2d(ringTip, wrist) +
      dist2d(pinkyTip, wrist)) /
    4;

  if (pinchDist < 0.055) {
    return { gesture: 'pinch', action: 'zoom', confidence: 0.92, ts };
  }
  if (spread < 0.22) {
    return { gesture: 'fist', action: 'stop', confidence: 0.88, ts };
  }

  const indexDx = indexTip.x - indexMcp.x;
  if (Math.abs(indexDx) > 0.16 && dist2d(middleTip, wrist) < dist2d(indexTip, wrist) * 0.78) {
    return indexDx < 0
      ? { gesture: 'point_left', action: 'turn_left', confidence: 0.84, ts }
      : { gesture: 'point_right', action: 'turn_right', confidence: 0.84, ts };
  }

  return { gesture: 'open_palm', action: 'step_forward', confidence: 0.86, ts };
}

interface WorkerScopeLike {
  onmessage: ((ev: MessageEvent<{ type: string; points?: HandLandmark[] }>) => void) | null;
  postMessage: (msg: GestureCommand) => void;
}

const scope = globalThis as unknown as WorkerScopeLike;
if (typeof scope.postMessage === 'function' && typeof window === 'undefined') {
  scope.onmessage = (event) => {
    const data = event.data;
    if (data && data.type === 'landmarks' && Array.isArray(data.points)) {
      scope.postMessage(classifyHandLandmarks(data.points));
    }
  };
}
