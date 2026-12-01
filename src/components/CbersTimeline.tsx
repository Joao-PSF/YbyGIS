import { ChevronLeft, ChevronRight, LoaderCircle, Satellite } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { useUI, useWorkspace } from '../store';
import { selectDate, selectLatest, stepDate } from '../map/cbers';
import { fmtDay } from '../map/cbersSelect';

const pct = (v: number) => `${Math.round(v * 100)}%`;
const time = (d: string) => Date.parse(`${d}T00:00:00Z`);

/**
 * Imagery history of the area on screen, in the spirit of Google Earth's historical imagery: one marker per
 * acquisition date that really has a CBERS-4A scene over the view, positioned in time. The default is the most
 * recent; older dates are the user's choice and stay chosen while the map moves.
 */
export function CbersTimeline() {
  const basemap = useWorkspace((w) => w.basemap);
  const c = useUI(useShallow((u) => ({ ...u.cbers })));
  const server = useUI((u) => u.server);
  // stay clear of the side panels: the space left between them (and the map controls) holds the timeline
  const left = useUI((u) => u.panel !== null);
  const right = useUI((u) => u.selectedZoneIds.length > 0 || !!u.selectedProperty);
  if (basemap !== 'satelite' || server !== 'online' || ['inativo', 'aproxime', 'erro'].includes(c.status)) return null;

  const dates = c.timeline.filter((d) => d.date !== 'sem-data');
  const chosen = c.selection.mode === 'data' ? c.selection.date : null;
  const current = chosen ?? c.dates[0];
  const i = dates.findIndex((d) => d.date === current);
  const [t0, t1] = dates.length ? [time(dates[dates.length - 1].date), time(dates[0].date)] : [0, 0];
  const at = (d: string) => (t1 > t0 ? ((time(d) - t0) / (t1 - t0)) * 100 : 50);
  const loading = c.progress && c.progress.done < c.progress.requested;

  let title: React.ReactNode;
  if (c.status === 'consultando') title = 'Consultando as datas disponíveis no INPE…';
  else if (c.status === 'sem-cobertura') title = 'Nenhuma cena CBERS-4A cobre esta área';
  else if (c.status === 'fora-da-data' && chosen) title = `A imagem de ${fmtDay(chosen)} não cobre esta área`;
  else if (c.dates.length > 1) title = <span title={c.dates.map(fmtDay).join(', ')}>{c.dates.length} datas nesta vista</span>;
  else if (current) title = fmtDay(current);

  return (
    <div className={s.timeline} data-left={left} data-right={right} role="group" aria-label="Histórico de imagens CBERS-4A">
      <div className={s.timelineHead}>
        <Satellite size={16} aria-hidden />
        <strong className={s.timelineDate} aria-live="polite" title={typeof title === 'string' ? title : undefined}>
          {title}
        </strong>
        {c.status === 'pronto' && (
          <span className={ui.faint}>
            {chosen ? 'escolhida' : 'mais recente'}
            {c.coverage < 0.99 ? ` · cobre ${pct(c.coverage)} da vista` : ''}
          </span>
        )}
        <span style={{ flex: 1 }} />
        {loading && (
          <span className={ui.faint} title="Blocos da imagem lidos no servidor do INPE">
            <LoaderCircle size={13} className="spin" style={{ verticalAlign: -2 }} /> {c.progress!.done}/{c.progress!.requested}
          </span>
        )}
        <button className={ui.iconBtn} onClick={() => stepDate(1)} disabled={i < 0 || i >= dates.length - 1} aria-label="Data anterior" title="Data anterior">
          <ChevronLeft size={16} />
        </button>
        <button className={ui.iconBtn} onClick={() => stepDate(-1)} disabled={i <= 0} aria-label="Data seguinte" title="Data seguinte">
          <ChevronRight size={16} />
        </button>
        <button className={`${ui.btn} ${ui.sm}`} onClick={selectLatest} aria-pressed={!chosen} disabled={!chosen}>
          Mais recente
        </button>
        <select
          className={`${ui.select} ${s.timelineSelect}`}
          aria-label="Escolher a data da imagem"
          value={chosen ?? ''}
          onChange={(e) => (e.target.value ? selectDate(e.target.value) : selectLatest())}
        >
          <option value="">Mais recente</option>
          {dates.map((d) => (
            <option key={d.date} value={d.date}>
              {fmtDay(d.date)} · {d.scenes.length > 1 ? `${d.scenes.length} cenas` : '1 cena'}
              {d.coverage < 0.99 ? ` · cobre ${pct(d.coverage)}` : ''}
            </option>
          ))}
          {chosen && !dates.some((d) => d.date === chosen) && <option value={chosen}>{fmtDay(chosen)} · fora desta área</option>}
        </select>
      </div>
      {dates.length > 0 && (
        <div className={s.track}>
          <div className={s.trackLine} />
          {dates.map((d) => (
            <button
              key={d.date}
              className={s.trackMark}
              style={{ left: `${at(d.date)}%` }}
              data-partial={d.coverage < 0.99}
              data-current={d.date === current}
              aria-pressed={d.date === current}
              aria-label={`${fmtDay(d.date)}, cobre ${pct(d.coverage)} da vista`}
              title={`${fmtDay(d.date)} · ${d.scenes.length > 1 ? `${d.scenes.length} cenas` : '1 cena'} · cobre ${pct(d.coverage)} da vista`}
              onClick={() => selectDate(d.date)}
            />
          ))}
          <span className={s.trackYear} style={{ left: 0 }}>
            {dates[dates.length - 1].date.slice(0, 4)}
          </span>
          {dates.length > 1 && (
            <span className={s.trackYear} style={{ right: 0 }}>
              {dates[0].date.slice(0, 4)}
            </span>
          )}
        </div>
      )}
      {c.status === 'fora-da-data' && (
        <div className={ui.notice}>
          Nenhuma outra data é mostrada no lugar. Volte à área da imagem ou escolha{' '}
          <button className={`${ui.btn} ${ui.sm}`} onClick={selectLatest}>
            a mais recente
          </button>
        </div>
      )}
    </div>
  );
}
