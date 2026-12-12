import { useEffect, useState } from 'react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { api } from '../lib/api';
import { Help } from '../components/Help';
import { Expansion } from './OpsPanel';
import { currentSystem } from './study';

interface Stat { available: boolean; months: number; note?: string; backtestMapePct?: number; method?: string }

/** Simulações › Projeções: statistical consumption forecast (only when the history allows it) and expansion by zone. */
export function Projections() {
  const [st, setSt] = useState<Stat | null>(null);
  useEffect(() => {
    api<Stat>(`/hydraulic/projection/statistical?system=${currentSystem()}`).then(setSt, () => setSt(null));
  }, []);
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Projeção estatística do consumo <Help title="Projeção estatística">Tendência linear + sazonalidade mensal ajustadas em séries de consumo das matrículas, testadas com os últimos 12 meses ocultados (erro percentual médio).</Help></h3>
        {st ? (st.available ? <div className={ui.notice}>{st.months} competências · erro fora da amostra {st.backtestMapePct}% · {st.method}</div>
          : <div className={`${ui.notice} ${ui.warn}`}>Dados insuficientes para prever com confiança: {st.note}</div>) : <span className={ui.faint}>Verificando o histórico…</span>}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Expansão por zona (cadastro e domicílios)</h3>
        <span className={ui.faint} style={{ fontSize: 12 }}>Estimativa de novas ligações e demanda numa zona desenhada a partir de edificações ou domicílios informados (sem simulação hidráulica).</span>
      </div>
      <Expansion />
    </>
  );
}
