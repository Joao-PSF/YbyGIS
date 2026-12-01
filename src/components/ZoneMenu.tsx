import { useEffect, useRef, useState } from 'react';
import { Copy, Eye, EyeOff, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { selectZone, useUI, useWorkspace } from '../store';
import { ZONE_PALETTE } from '../lib/categories';
import { fitGeometry, setTool } from '../map/controller';
import { deleteZone, duplicateZone } from './zoneActions';

/** Zones listed inside the side menu (accordion under "Zonas"); details still open in the zone card over the map. */
export function ZoneMenu() {
  const zones = useWorkspace((w) => w.zones);
  const updateZone = useWorkspace((w) => w.updateZone);
  const selected = useUI((u) => u.selectedZoneIds);
  const [menu, setMenu] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const ref = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => !(e.target as HTMLElement).closest(`[data-zone-menu="${menu}"]`) && setMenu(null);
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [menu]);
  return (
    <ul className={s.zoneMenu} ref={ref} aria-label="Zonas">
      {zones.map((z) => (
        <li key={z.id} data-selected={selected.includes(z.id)} data-hidden={!z.visible} data-zone-menu={z.id}>
          <span className={ui.swatch} style={{ background: z.color }} />
          {renaming === z.id ? (
            <input
              className={ui.input}
              autoFocus
              defaultValue={z.name}
              aria-label="Nome da zona"
              onBlur={(e) => {
                const name = e.target.value.trim();
                if (name && name !== z.name) updateZone(z.id, { name });
                setRenaming(null);
              }}
              onKeyDown={(e) => (e.key === 'Enter' ? (e.target as HTMLInputElement).blur() : e.key === 'Escape' && setRenaming(null))}
            />
          ) : (
            <button
              className={s.zoneName}
              title={`${z.name} — clique para selecionar e centralizar (Shift + clique soma à seleção)`}
              onClick={(e) => {
                selectZone(z.id, e.shiftKey);
                if (z.visible) fitGeometry(z.geometry);
              }}
            >
              {z.name}
            </button>
          )}
          <button className={ui.iconBtn} onClick={() => updateZone(z.id, { visible: !z.visible })} aria-label={z.visible ? 'Ocultar zona' : 'Mostrar zona'} title={z.visible ? 'Ocultar' : 'Mostrar'}>
            {z.visible ? <Eye size={15} /> : <EyeOff size={15} />}
          </button>
          <button className={ui.iconBtn} onClick={() => setMenu(menu === z.id ? null : z.id)} aria-label="Mais ações" aria-haspopup="menu" aria-expanded={menu === z.id}>
            <MoreHorizontal size={15} />
          </button>
          {menu === z.id && (
            <div className={s.menu} role="menu" style={{ position: 'absolute', right: 0, top: '100%', zIndex: 8 }}>
              <button role="menuitem" onClick={() => (setRenaming(z.id), setMenu(null))}><Pencil size={15} /> Renomear</button>
              <div className={s.palette} role="group" aria-label="Cor da zona" style={{ padding: '6px 10px' }}>
                {ZONE_PALETTE.map((c) => (
                  <button key={c} aria-label={`Cor ${c}`} aria-pressed={z.color === c} style={{ background: c }} onClick={() => updateZone(z.id, { color: c })} />
                ))}
              </div>
              <button role="menuitem" onClick={() => (duplicateZone(z.id), setMenu(null))}><Copy size={15} /> Duplicar</button>
              <button role="menuitem" onClick={() => (deleteZone(z.id), setMenu(null))}><Trash2 size={15} /> Excluir…</button>
            </div>
          )}
        </li>
      ))}
      <li>
        <button className={s.zoneNew} onClick={() => setTool('poligono')}><Plus size={15} /> Nova zona</button>
        {selected.length > 0 && (
          <button className={s.zoneNew} style={{ marginLeft: 'auto' }} onClick={() => useUI.setState({ selectedZoneIds: [] })}>
            Limpar ({selected.length})
          </button>
        )}
      </li>
    </ul>
  );
}
