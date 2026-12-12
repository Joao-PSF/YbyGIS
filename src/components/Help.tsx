import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { CircleHelp, FlaskConical } from 'lucide-react';
import s from '../App.module.scss';

/** [?] next to a title: technical explanations (sources, methods, limits) in a popover instead of long panel text.
 * Opens on mouse hover (closes on leave) and on click/tap (stays until a click outside or Esc), so it works on touch.
 * Fixed position, clamped to the viewport: never cut off by a scrolling panel.
 * Essential warnings (DEMONSTRATIVO, DADOS DEFASADOS, MODELO NÃO VALIDADO, DADOS INSUFICIENTES) never go only here. */
/** `kind="sim"`: note about the basis of the simulation (data sources, hypotheses), drawn in a different color. */
export function Help({ title, children, label = 'Ajuda', kind }: { title?: string; children: React.ReactNode; label?: string; kind?: 'sim' }) {
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number; maxHeight: number } | null>(null);
  const ref = useRef<HTMLSpanElement>(null);
  const pop = useRef<HTMLSpanElement>(null);
  const timer = useRef<number>(0);
  const later = () => (clearTimeout(timer.current), (timer.current = window.setTimeout(() => !pinnedRef.current && hide(), 160)));
  const pinnedRef = useRef(false);
  pinnedRef.current = pinned;
  const place = () => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const w = Math.min(320, window.innerWidth - 16);
    const below = window.innerHeight - r.bottom > 220 || r.top < 240;
    setPos({ left: Math.max(8, Math.min(r.right - w + 8, window.innerWidth - w - 8)), top: below ? r.bottom + 6 : Math.max(8, r.top - 6 - 260), maxHeight: below ? window.innerHeight - r.bottom - 16 : 260 });
  };
  const show = (pin: boolean) => (place(), setOpen(true), setPinned(pin));
  const hide = () => (setOpen(false), setPinned(false));
  useEffect(() => {
    if (!open) return;
    const close = (e: PointerEvent) => !ref.current?.contains(e.target as Node) && !pop.current?.contains(e.target as Node) && hide();
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && hide();
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', esc);
    const onScroll = (e: Event) => !pop.current?.contains(e.target as Node) && hide();
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('pointerdown', close);
      document.removeEventListener('keydown', esc);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open]);
  return (
    <span ref={ref} className={s.help} onPointerEnter={(e) => e.pointerType === 'mouse' && (clearTimeout(timer.current), !open && show(false))} onPointerLeave={(e) => e.pointerType === 'mouse' && later()}>
      <button type="button" className={s.helpBtn} data-kind={kind} aria-label={title ? `${label}: ${title}` : label} aria-expanded={open}
        onClick={(e) => (e.stopPropagation(), pinned ? hide() : show(true))}>
        {kind === 'sim' ? <FlaskConical size={14} /> : <CircleHelp size={14} />}
      </button>
      {open && pos && createPortal(
        <span ref={pop} onPointerEnter={() => clearTimeout(timer.current)} onPointerLeave={(e) => e.pointerType === 'mouse' && later()} onPointerDown={(e) => e.stopPropagation()} className={s.helpPop} role="dialog" aria-label={title ?? label} style={{ position: 'fixed', left: pos.left, top: pos.top, right: 'auto', maxHeight: Math.max(pos.maxHeight, 120), overflow: 'auto' }}>
          {title && <strong>{title}</strong>}
          {children}
        </span>, document.body,
      )}
    </span>
  );
}
