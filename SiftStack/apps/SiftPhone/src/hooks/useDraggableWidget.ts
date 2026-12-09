import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from "react";

export type WidgetPos = { x: number; y: number };

const STORAGE_KEY = "softphone.widgetPos";

function loadPos(): WidgetPos | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as WidgetPos;
    if (
      typeof parsed?.x === "number" &&
      typeof parsed?.y === "number" &&
      Number.isFinite(parsed.x) &&
      Number.isFinite(parsed.y)
    ) {
      return parsed;
    }
  } catch {
    /* ignore */
  }
  return null;
}

function savePos(pos: WidgetPos) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(pos));
}

function clamp(pos: WidgetPos, el: HTMLElement | null): WidgetPos {
  const w = el?.offsetWidth ?? 160;
  const h = el?.offsetHeight ?? 44;
  const maxX = Math.max(8, window.innerWidth - w - 8);
  const maxY = Math.max(8, window.innerHeight - h - 8);
  return {
    x: Math.min(maxX, Math.max(8, pos.x)),
    y: Math.min(maxY, Math.max(8, pos.y)),
  };
}

/**
 * Floating SoftPhone widget position. Defaults to bottom-right CSS until the
 * user drags; then left/top + localStorage so it stays where they put it.
 */
export function useDraggableWidget() {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<WidgetPos | null>(() => loadPos());
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
    moved: boolean;
  } | null>(null);

  const applyClamp = useCallback(() => {
    setPos((prev) => {
      if (!prev) return prev;
      const next = clamp(prev, rootRef.current);
      if (next.x === prev.x && next.y === prev.y) return prev;
      savePos(next);
      return next;
    });
  }, []);

  useEffect(() => {
    applyClamp();
    window.addEventListener("resize", applyClamp);
    return () => window.removeEventListener("resize", applyClamp);
  }, [applyClamp]);

  const style: CSSProperties = pos
    ? {
        left: pos.x,
        top: pos.y,
        right: "auto",
        bottom: "auto",
      }
    : {};

  const onHandlePointerDown = useCallback(
    (e: ReactPointerEvent) => {
      if (e.button !== 0) return;
      const el = rootRef.current;
      if (!el) return;

      // First drag: seed from current on-screen box (CSS bottom-right default).
      const rect = el.getBoundingClientRect();
      const start: WidgetPos = pos ?? { x: rect.left, y: rect.top };
      if (!pos) {
        setPos(start);
      }

      dragRef.current = {
        pointerId: e.pointerId,
        startX: e.clientX,
        startY: e.clientY,
        origX: start.x,
        origY: start.y,
        moved: false,
      };
      setDragging(true);
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      e.preventDefault();
    },
    [pos],
  );

  const onHandlePointerMove = useCallback((e: ReactPointerEvent) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    if (!d.moved && dx * dx + dy * dy > 16) d.moved = true;
    if (!d.moved) return;
    const next = clamp(
      { x: d.origX + dx, y: d.origY + dy },
      rootRef.current,
    );
    setPos(next);
  }, []);

  const wasDrag = useRef(false);

  const endDrag = useCallback((e: ReactPointerEvent) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    wasDrag.current = d.moved;
    dragRef.current = null;
    setDragging(false);
    setPos((prev) => {
      if (!prev) return prev;
      const next = clamp(prev, rootRef.current);
      savePos(next);
      return next;
    });
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {
      /* already released */
    }
  }, []);

  /** True if last gesture on the handle was a drag — use to skip click actions. */
  const consumeWasDrag = useCallback(() => {
    const v = wasDrag.current;
    wasDrag.current = false;
    return v;
  }, []);

  return {
    rootRef,
    style,
    dragging,
    consumeWasDrag,
    handleProps: {
      onPointerDown: onHandlePointerDown,
      onPointerMove: onHandlePointerMove,
      onPointerUp: endDrag,
      onPointerCancel: endDrag,
    } as const,
  };
}
