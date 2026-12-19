import React, { useEffect, useRef } from 'react';

interface NexusAuroraBackgroundProps {
  /** Slightly increases motion/brightness while NEXUS is thinking or streaming. */
  active?: boolean;
  className?: string;
}

interface AuroraNode {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  hue: number;
}

/**
 * A quiet "living" background for the hybrid chat surface:
 * warm Claude-like paper, Gemini-like aurora colour, and a faint NEXUS
 * constellation. It is decorative only and respects reduced-motion settings.
 * Optimized for 60fps with automatic pause when tab is hidden.
 */
export const NexusAuroraBackground: React.FC<NexusAuroraBackgroundProps> = ({
  active = false,
  className = '',
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const activeRef = useRef(active);
  const lastFrameTimeRef = useRef(0);

  useEffect(() => {
    activeRef.current = active;
  }, [active]);

  useEffect(() => {
    const rawCanvas = canvasRef.current;
    if (!rawCanvas) return undefined;
    const canvas: HTMLCanvasElement = rawCanvas;
    const rawContext = canvas.getContext('2d', { alpha: true, desynchronized: true });
    if (!rawContext) return undefined;
    const context: CanvasRenderingContext2D = rawContext;

    const rawParent = canvas.parentElement;
    if (!rawParent) return undefined;
    const parent: HTMLElement = rawParent;

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let width = 0;
    let height = 0;
    let nodes: AuroraNode[] = [];
    let animationFrame = 0;
    let pointerX = -10_000;
    let pointerY = -10_000;

    // Reduced node count for better performance
    const palette = [18, 262, 168, 210, 36];

    const seedNodes = () => {
      // Fewer nodes for better performance, especially on mobile
      const count = Math.max(16, Math.min(48, Math.round((width * height) / 32_000)));
      nodes = Array.from({ length: count }, (_, index) => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.12,
        vy: (Math.random() - 0.5) * 0.12,
        radius: 0.6 + Math.random() * 1.4,
        hue: palette[index % palette.length],
      }));
    };

    // NOTE: plain function declarations, not useCallback — hooks cannot be called
    // from inside a useEffect body (that is not a component).
    function resize() {
      const rect = parent.getBoundingClientRect();
      width = Math.max(1, Math.floor(rect.width));
      height = Math.max(1, Math.floor(rect.height));
      // Cap device pixel ratio at 1.5 for performance
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.floor(width * ratio);
      canvas.height = Math.floor(height * ratio);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      seedNodes();
      if (reducedMotion.matches) drawFrame(0, true);
    }

    function drawFrame(time: number, staticFrame = false) {
      context.clearRect(0, 0, width, height);
      const isActive = activeRef.current;
      const speed = isActive ? 1.2 : 0.6; // Reduced speed for performance
      const linkDistance = Math.min(140, Math.max(80, width / 10));

      // Drift the nodes (skipped for static/reduced-motion frames)
      if (!staticFrame) {
        nodes.forEach((node) => {
          node.x += node.vx * speed;
          node.y += node.vy * speed;
          if (node.x < -12) node.x = width + 12;
          if (node.x > width + 12) node.x = -12;
          if (node.y < -12) node.y = height + 12;
          if (node.y > height + 12) node.y = -12;
        });
      }

      // Faint constellation links. Previously nested inside `if (!isActive)`, so
      // the whole constellation vanished while NEXUS was thinking.
      for (let i = 0; i < nodes.length; i += 1) {
        for (let j = i + 1; j < nodes.length; j += 1) {
          const a = nodes[i];
          const b = nodes[j];
          const distance = Math.hypot(a.x - b.x, a.y - b.y);
          if (distance > linkDistance) continue;
          const alpha = (1 - distance / linkDistance) * 0.1;
          context.beginPath();
          context.moveTo(a.x, a.y);
          context.lineTo(b.x, b.y);
          context.strokeStyle = `hsla(${(a.hue + b.hue) / 2}, 55%, 48%, ${alpha})`;
          context.lineWidth = 0.8;
          context.stroke();
        }
      }

      // Draw nodes with simpler rendering
      nodes.forEach((node, index) => {
        const pulse = staticFrame ? 0 : Math.sin(time / 1200 + index) * 0.25;
        context.beginPath();
        context.arc(node.x, node.y, Math.max(0.5, node.radius + pulse * 0.2), 0, Math.PI * 2);
        context.fillStyle = `hsla(${node.hue}, 70%, 50%, ${isActive ? 0.28 : 0.18})`;
        context.fill();
      });

      // Pointer interaction only when active
      if (isActive && pointerX >= 0) {
        nodes.forEach((node) => {
          const pointerDistance = Math.hypot(node.x - pointerX, node.y - pointerY);
          if (pointerDistance < 140) {
            const strength = (140 - pointerDistance) / 140;
            context.beginPath();
            context.moveTo(node.x, node.y);
            context.lineTo(pointerX, pointerY);
            context.strokeStyle = `hsla(${node.hue}, 70%, 50%, ${0.04 + strength * 0.08})`;
            context.lineWidth = 0.8;
            context.stroke();
          }
        });
      }
    }

    function tick(time: number) {
      // Skip frames when tab is hidden or document is not visible
      if (!document.hidden) {
        const now = performance.now();

        // Throttle to ~60fps (16.67ms per frame)
        if (now - lastFrameTimeRef.current < 16) {
          animationFrame = requestAnimationFrame(tick);
          return;
        }
        lastFrameTimeRef.current = now;

        drawFrame(time);
      }
      animationFrame = requestAnimationFrame(tick);
    }

    function handlePointerMove(event: PointerEvent) {
      if (!activeRef.current) return;
      const rect = canvas.getBoundingClientRect();
      pointerX = event.clientX - rect.left;
      pointerY = event.clientY - rect.top;
      if (reducedMotion.matches) drawFrame(0, true);
    }

    function handlePointerLeave() {
      pointerX = -10_000;
      pointerY = -10_000;
    }

    function handleMotionChange() {
      cancelAnimationFrame(animationFrame);
      if (reducedMotion.matches) drawFrame(0, true);
      else animationFrame = requestAnimationFrame(tick);
    }

    resize();
    const resizeObserver = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(resize) : null;
    resizeObserver?.observe(parent);
    window.addEventListener('resize', resize, { passive: true });
    window.addEventListener('pointermove', handlePointerMove, { passive: true });
    window.addEventListener('pointerleave', handlePointerLeave);
    reducedMotion.addEventListener?.('change', handleMotionChange);

    // Pause animation when tab is hidden
    const handleVisibilityChange = () => {
      if (document.hidden) {
        cancelAnimationFrame(animationFrame);
      } else if (!reducedMotion.matches) {
        animationFrame = requestAnimationFrame(tick);
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    if (!reducedMotion.matches) animationFrame = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(animationFrame);
      resizeObserver?.disconnect();
      window.removeEventListener('resize', resize);
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerleave', handlePointerLeave);
      reducedMotion.removeEventListener?.('change', handleMotionChange);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, []);

  return (
    <div aria-hidden="true" className={`nexus-aurora ${active ? 'nexus-aurora-active' : ''} ${className}`}>
      <div className="nexus-aurora-blob nexus-aurora-blob-warm" />
      <div className="nexus-aurora-blob nexus-aurora-blob-violet" />
      <div className="nexus-aurora-blob nexus-aurora-blob-teal" />
      <div className="nexus-aurora-grid" />
      <canvas ref={canvasRef} className="nexus-aurora-canvas" />
      <div className="nexus-aurora-vignette" />
    </div>
  );
};
