import { useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { api } from '../lib/api';
import { toast, useUI } from '../store';
import { Help } from '../components/Help';
import { createScenario, useScenarios } from './scenarios';
import { Expansion } from './OpsPanel';
import { currentSystem } from './study';

interface Stat { available: boolean; months: number; note?: string; backtestMapePct?: number; method?: string }

/** Simulações › Projeções: future demand. Statistical forecast only when the consumption history allows it; otherwise
 * conditional growth scenarios (default 2% a.a., editable) that feed the EPANET model as saved scenarios (one layer each). */
export function Projections() {
  const [st, setSt] = useState<Stat | null>(null);
  const list = useScenarios((x) => x.list.filter((y) => y.event === 'projecao'));
  useEffect(() => {
    api<Stat>(`/hydraulic/projection/statistical?system=${currentSystem()}`).then(setSt, () => setSt(null));
  }, []);
  async function create(months: number, label: string) {
    try {
      const sc = await createScenario(label, 'projecao', null, 'hidraulica');
      if (months !== 60) await (await import('./scenarios')).saveParams(sc.id, { ...sc.params, projection: { ...sc.params.projection!, horizon_months: months } });
      useUI.setState({ analysisTab: 'simulacao' });
      toast('Projeção criada: ajuste a origem do crescimento e as taxas na seção “3. Demanda” e execute.');
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Projeção estatística do consumo <Help title="Projeção estatística">Tendência linear + sazonalidade mensal ajustadas em séries de consumo das matrículas, testadas com os últimos 12 meses ocultados (erro percentual médio). Vazões do Rio Itapecuru nunca são usadas como série de consumo.</Help></h3>
        {st ? (st.available ? <div className={ui.notice}>{st.months} competências · erro fora da amostra {st.backtestMapePct}% · {st.method}</div>
          : <div className={`${ui.notice} ${ui.warn}`}>Dados insuficientes para prever com confiança: {st.note}</div>) : <span className={ui.faint}>Verificando o histórico…</span>}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Cenários de crescimento da demanda <Help title="Cenário condicional">Demanda futura = demanda inicial × (1 + taxa anual)^anos. 2% a.a. é demonstrativo e editável — não é a taxa real de São Luís. O horizonte gera a condição futura de demanda; o EPANET avalia um dia típico, um dia de demanda elevada ou um período de 72 h a 30 dias sob essa demanda, com a rede atual (sem obras) ou com reforços que você acrescentar.</Help></h3>
        <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
          {[[12, 'Demanda futura — 1 ano (2% a.a.)'], [36, 'Demanda futura — 3 anos (2% a.a.)'], [60, 'Expansão de 2% ao ano — 5 anos']].map(([m, l]) => (
            <button key={m} className={`${ui.btn} ${ui.sm}`} onClick={() => create(m as number, l as string)}><Plus size={14} /> {l}</button>
          ))}
        </div>
        <span className={ui.faint} style={{ fontSize: 12 }}>Horizontes de 1 mês, 6 meses e 1 a 5 anos, origem (consumo, novas matrículas, desmembramento, combinado), taxas por setor e área da expansão ficam na seção “3. Demanda” do cenário. {list.length} projeção(ões) salva(s), cada uma com sua camada em Camadas › Cenários de Simulação.</span>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Expansão por zona (cadastro e domicílios)</h3>
        <span className={ui.faint} style={{ fontSize: 12 }}>Estimativa de novas ligações e demanda numa zona desenhada a partir de edificações ou domicílios informados (sem simulação hidráulica).</span>
      </div>
      <Expansion />
    </>
  );
}
