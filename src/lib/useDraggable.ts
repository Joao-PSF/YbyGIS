import { useEffect, useRef, useState, useSyncExternalStore } from 'react';

/** Last position of each kind of window during the session, so a card reopens where the user left it. */
const positions = new Map<string, { x: number; y: number }>();
/** The window in front: z-index stays under the side menu (7) and above the other map overlays (3). */
let focused = '';
const listeners = new Set<() => void>();
const focus = (key: string) => {
  focused = key;
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => (listeners.add(l), () => listeners.delete(l));

/**
 * Contextual windows over the map that move by their header (pointer events, no library). Buttons and fields in the
 * header keep working; the window always stays inside the map area; pointer down brings it to the front. The map
 * underneath never receives the drag, because the events start on the window, not on the canvas.
 */
export function useDraggable<T extends HTMLElement>(key: string) {
  const ref = useRef<T>(null);
  const [pos, setPos] = useState(() => positions.get(key) ?? { x: 0, y: 0 });
  const cur = useRef(pos);
  const isFront = useSyncExternalStore(subscribe, () => focused === key);

  /** Translation clamped so the window stays inside its container (the map area), header always reachable. */
  function clamp(p: { x: number; y: number }) {
    const el = ref.current;
    const box = (el?.offsetParent as HTMLElement | null)?.getBoundingClientRect();
    if (!el || !box) return p;
    const r = el.getBoundingClientRect();
    const left = r.left - cur.current.x; // untranslated position
    const topY = r.top - cur.current.y;
    const m = 8;
    // never under the fixed side menu
    const minLeft = Math.max(box.left, document.querySelector('nav[aria-label="Navegação principal"]')?.getBoundingClientRect().right ?? box.left) + m;
    return {
      x: Math.min(Math.max(p.x, minLeft - left), box.right - m - r.width - left),
      y: Math.min(Math.max(p.y, box.top + m - topY), box.bottom - 56 - topY),
    };
  }
  function apply(p: { x: number; y: number }) {
    cur.current = p;
    positions.set(key, p);
    setPos(p);
  }

  useEffect(() => {
    // a remembered position may fall outside a smaller window: pull it back in, now and on resize
    apply(clamp(cur.current));
    const onResize = () => apply(clamp(cur.current));
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const onPointerDown = (e: React.PointerEvent<HTMLElement>) => {
    focus(key);
    if (e.button !== 0 || (e.target as HTMLElement).closest('button, input, select, textarea, a, [role=tab]')) return;
    e.preventDefault();
    const header = window;
    const sx = e.clientX;
    const sy = e.clientY;
    const from = cur.current;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* synthetic or already released pointer: the window listeners still follow it */
    }
    const move = (ev: PointerEvent) => apply(clamp({ x: from.x + ev.clientX - sx, y: from.y + ev.clientY - sy }));
    const up = () => {
      header.removeEventListener('pointermove', move);
      header.removeEventListener('pointerup', up);
      header.removeEventListener('pointercancel', up);
    };
    header.addEventListener('pointermove', move);
    header.addEventListener('pointerup', up);
    header.addEventListener('pointercancel', up);
  };

  return {
    ref,
    style: { transform: `translate(${pos.x}px, ${pos.y}px)`, zIndex: isFront ? 6 : 5 } as React.CSSProperties,
    handle: { onPointerDown, style: { cursor: 'move', touchAction: 'none', userSelect: 'none' } as React.CSSProperties },
    front: () => focus(key),
  };
}
