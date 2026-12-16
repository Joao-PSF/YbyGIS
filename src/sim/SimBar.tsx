/** Always visible with a project open: system, scenario, interval, run and its state. */
import { ChartNoAxesCombined, ChevronDown, LoaderCircle, Play, Settings2, Square } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import ui from '../styles/ui.module.scss';
import s from './sim.module.scss';
import { useUI } from '../store';
import { useProject } from './project';
import { activeRun, cancelRun, execute, fmtAt, ms, openSimulation, useSim } from './store';

export const STATE = { queued: 'na fila', running: 'calculando', completed: 'concluída', cancelled: 'cancelada', failed: 'falhou' } as const;

export function SimBar() {
  const { project, starting, issues, saving } = useSim(useShallow((x) => ({ project: x.project, starting: x.starting, issues: x.issues, saving: x.saving })));
  const run = useSim(activeRun);
  const current = useProject((p) => p.current);
  const open = useUI((u) => u.panel === 'analise' && u.analysisTab === 'simulacao');
  const input = project?.input;
  const live = run?.state === 'queued' || run?.state === 'running';
  const done = run?.last_confirmed_at ? Math.round((100 * (ms(run.last_confirmed_at) - ms(run.start))) / (run.duration_s * 1000 || 1)) : 0;
  const end = input ? ms(input.start) + input.simulation.duration_s * 1000 : 0;
  return (
    <div className={s.bar} role="region" aria-label="Simulação">
      <button className={s.system} onClick={() => useProject.setState({ dialog: true })} title="Trocar de projeto" aria-haspopup="dialog">
        <span>Sistema</span><strong>{project?.name ?? current ?? 'Nenhum projeto'}</strong><ChevronDown size={15} />
      </button>
      {input && (
        <>
          <span className={s.cell}><span>Cenário</span><strong>{input.scenario_id}</strong></span>
          <span className={s.cell}><span>Intervalo</span><strong>{fmtAt(ms(input.start), input.start)} – {fmtAt(end, input.start)}</strong></span>
        </>
      )}
      {current && <button className={ui.btn} aria-pressed={open} onClick={() => (open ? useUI.setState({ panel: null }) : openSimulation())}>{input ? <Settings2 size={16} /> : <ChartNoAxesCombined size={16} />} {input ? 'Configurar' : 'Simulação'}</button>}
      {input && (live
        ? <button className={ui.btn} onClick={() => cancelRun(run.run_id)}><Square size={14} /> Cancelar</button>
        : <button className={`${ui.btn} ${ui.primary}`} onClick={() => execute()} disabled={starting || saving || issues.length > 0}>{starting ? <LoaderCircle size={16} className="spin" /> : <Play size={16} />} Executar</button>)}
      {run && (
        <span className={s.state} data-state={run.state} role="status">
          {live && <LoaderCircle size={14} className="spin" />}{STATE[run.state]}{run.state === 'running' ? ` ${done}%` : ''}
        </span>
      )}
    </div>
  );
}
