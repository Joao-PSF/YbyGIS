import { useEffect, useState } from 'react';
import { CircleAlert, LoaderCircle, Pencil } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { flyTo } from '../map/controller';
import { toast } from '../store';
import { Panel } from '../water/MoreDetail';
import { useWater } from '../water/store';
import { AssetHydElements } from './HydraulicView';
import { IntakeAvailability } from './HydroPanel';
import { ReservoirCard } from './ReservoirPanel';

interface Field { key: string; label: string; type: 'number' | 'int' | 'text' | 'select'; unit: string | null; tab: 'caracteristicas' | 'operacao'; options?: string[] }
interface Card {
  id: string; kind: string; name: string; attrs: Record<string, unknown>; synthetic: boolean; source: string | null; lon: number; lat: number;
  ageYears: number | null; fields: Field[]; links: { id: string; kind: string; capacity_ls: number | null; source_id: string; source_name: string; target_id: string; target_name: string }[];
  servedSectors: { id: string; name: string }[]; consumers: Record<string, { total: number; byCategory: Record<string, number>; synthetic: number }>;
  eventsNear: Record<string, number>; intakeId: string | null;
}
export const KIND_LABEL: Record<string, string> = { manancial: 'Manancial (açude)', captacao: 'Captação', poco: 'Poço tubular', eta: 'Estação de tratamento (ETA)', reservatorio: 'Reservatório',
  setor: 'Setor de abastecimento', rede: 'Rede de distribuição', adutora: 'Adutora', valvula: 'Válvula', hidrometro: 'Hidrômetro', outro: 'Ativo' };
const LINK_LABEL: Record<string, string> = { aducao_bruta: 'adução de água bruta', aducao_tratada: 'adução de água tratada', distribuicao: 'distribuição', transferencia: 'transferência' };
type Tab = 'identificacao' | 'caracteristicas' | 'operacao' | 'conexoes' | 'monitoramento';
const fmt = (v: unknown) => (v == null || v === '' ? '—' : typeof v === 'number' ? v.toLocaleString('pt-BR', { maximumFractionDigits: 2 }) : String(v));

/** Individual card of an operational asset: its own attributes, by kind, editable and saved in PostGIS. */
/** Attributes outside the standard fields of the kind (official codes, declared volumes, sources, alerts), shown as is. */
const HIDDEN = new Set(['system', 'aviso', 'study_version', 'intake_id', 'link_ids', 'planejado', 'situacao']);
const LABEL: Record<string, string> = { codigo_sinisa: 'Código SINISA', producao_2024_mil_m3: 'Produção 2024 (SINISA, mil m³)', fonte: 'Fonte', alerta_coordenadas: 'Alerta de coordenadas',
  fora_do_modelo: 'Fora do modelo hidráulico', capacidade_origem: 'Origem da capacidade', codigo_sar: 'Código ANA SAR', data_volume: 'Data da medição', origem: 'Origem' };
function extraAttrs(c: { attrs: Record<string, unknown>; fields: { key: string }[] }): [string, string][] {
  const std = new Set(c.fields.map((f) => f.key));
  return Object.entries(c.attrs).filter(([k, v]) => !std.has(k) && !HIDDEN.has(k) && v != null && v !== '' && typeof v !== 'object')
    .map(([k, v]) => [LABEL[k] ?? k.replace(/_/g, ' '), typeof v === 'number' ? v.toLocaleString('pt-BR') : String(v)]);
}

export function AssetCard({ id }: { id: string }) {
  const [c, setC] = useState<Card | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('identificacao');
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setC(null);
    setEdit(null);
    api<Card>(`/system/assets/${encodeURIComponent(id)}`).then(setC, (e) => setError((e as Error).message));
  }, [id]);
  if (error) return <Panel title="Ativo"><div className={s.section}><div className={`${ui.notice} ${ui.warn}`}>{error}</div></div></Panel>;
  if (!c) return <Panel title="Ativo"><div className={s.section}><LoaderCircle size={15} className="spin" /></div></Panel>;
  const fields = c.fields.filter((f) => f.tab === (tab === 'operacao' ? 'operacao' : 'caracteristicas'));
  async function save() {
    if (!edit || !c) return;
    setBusy(true);
    try {
      const { name, ...attrs } = edit;
      const next = await api<Card>(`/system/assets/${encodeURIComponent(c.id)}`, { method: 'PATCH', json: { name, attrs } });
      setC(next);
      setEdit(null);
      useWater.setState((x) => ({ opsRev: x.opsRev + 1 }));
      toast('Cadastro do ativo atualizado.');
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  const startEdit = () => setEdit({ name: c.name, ...Object.fromEntries(c.fields.map((f) => [f.key, c.attrs[f.key] == null ? '' : String(c.attrs[f.key])])) });
  const sectorConsumers = (sid: string) => c.consumers[sid]?.total ?? 0;
  const tabs: [Tab, string][] = [['identificacao', 'Identificação'], ['caracteristicas', 'Características'], ['operacao', 'Operação'], ['conexoes', 'Conexões'], ['monitoramento', 'Monitoramento']];
  return (
    <Panel title={c.name} subtitle={<>{KIND_LABEL[c.kind] ?? c.kind}{c.synthetic ? ' · DEMONSTRATIVO' : ''}</>}>
      {c.synthetic && <div className={s.section}><div className={`${ui.notice} ${ui.warn}`}><CircleAlert size={16} /> {String(c.attrs.aviso ?? 'Ativo demonstrativo: atributos simulados.')}</div></div>}
      <div style={{ padding: '8px 12px 0' }}>
        <div className={ui.segmented} role="tablist" style={{ width: '100%', flexWrap: 'wrap' }}>
          {tabs.map(([k, l]) => <button key={k} role="tab" aria-pressed={tab === k} onClick={() => setTab(k)} style={{ flex: '1 0 18%', justifyContent: 'center', padding: '0 4px', fontSize: 12 }}>{l}</button>)}
        </div>
      </div>
      <div className={s.section}>
        {tab === 'identificacao' && (
          <>
            {edit ? (
              <label className={ui.field}><span>Nome</span><input className={ui.input} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></label>
            ) : null}
            <Rows rows={[['ID', c.id], ['Tipo', KIND_LABEL[c.kind] ?? c.kind], ['Localização', `${c.lat.toFixed(5)}, ${c.lon.toFixed(5)}`], ['Situação operacional', fmt(c.attrs.situacao ?? 'não informada')],
              ['Sistema', fmt(c.attrs.system)], ['Origem do cadastro', fmt(c.source)]]} />
            {extraAttrs(c).length > 0 && (
              <>
                <strong style={{ fontSize: 13 }}>Dados de origem e alertas</strong>
                <Rows rows={extraAttrs(c)} />
              </>
            )}
            <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => flyTo([c.lon, c.lat], 15)}>Centralizar no mapa</button>
          </>
        )}
        {(tab === 'caracteristicas' || tab === 'operacao') && (
          <>
            {tab === 'caracteristicas' && c.ageYears != null && <Rows rows={[['Idade calculada', `${c.ageYears} anos (instalado em ${c.attrs.ano_instalacao})`]]} />}
            {!fields.length && <span className={ui.faint}>Sem atributos deste grupo para {KIND_LABEL[c.kind] ?? 'este tipo'}.</span>}
            {edit ? (
              <div className={w.form}>
                {fields.map((f) => (
                  <label key={f.key} className={`${ui.field} ${f.type === 'text' ? w.full : ''}`}>
                    <span>{f.label}{f.unit ? ` (${f.unit})` : ''}</span>
                    {f.type === 'select' ? (
                      <select className={ui.select} value={edit[f.key] ?? ''} onChange={(e) => setEdit({ ...edit, [f.key]: e.target.value })}>
                        <option value="">—</option>
                        {f.options!.map((o) => <option key={o} value={o}>{o}</option>)}
                      </select>
                    ) : (
                      <input className={ui.input} inputMode={f.type === 'text' ? undefined : 'decimal'} value={edit[f.key] ?? ''} onChange={(e) => setEdit({ ...edit, [f.key]: e.target.value })} />
                    )}
                  </label>
                ))}
              </div>
            ) : (
              <Rows rows={fields.map((f) => [f.label, c.attrs[f.key] == null || c.attrs[f.key] === '' ? '—' : `${f.key.startsWith('ano_') ? String(c.attrs[f.key]) : fmt(c.attrs[f.key])}${f.unit ? ` ${f.unit}` : ''}`])} />
            )}
            {tab === 'operacao' && <p className={w.small} style={{ margin: 0 }}>Valores do cadastro do ativo. Uma simulação usa estes valores como ponto de partida e nunca os altera.</p>}
          </>
        )}
        {tab === 'conexoes' && (
          <>
            {!c.links.length && <span className={ui.faint}>Sem conexões no grafo operacional.</span>}
            {c.links.filter((l) => l.target_id === c.id).map((l) => <div key={l.id} className={s.kv}><span>Recebe de</span><span>{l.source_name} · {LINK_LABEL[l.kind] ?? l.kind}{l.capacity_ls ? ` · até ${fmt(l.capacity_ls)} L/s` : ''}</span></div>)}
            {c.links.filter((l) => l.source_id === c.id).map((l) => <div key={l.id} className={s.kv}><span>Abastece</span><span>{l.target_name} · {LINK_LABEL[l.kind] ?? l.kind}{l.capacity_ls ? ` · até ${fmt(l.capacity_ls)} L/s` : ''}</span></div>)}
            {c.servedSectors.length > 0 && (
              <>
                <strong style={{ fontSize: 13 }}>Setores atendidos (seguindo o grafo)</strong>
                {c.servedSectors.map((x) => <div key={x.id} className={s.kv}><span>{x.name}</span><span>{sectorConsumers(x.id).toLocaleString('pt-BR')} matrículas</span></div>)}
              </>
            )}
            {c.kind === 'setor' && <div className={s.kv}><span>Matrículas no setor</span><span>{sectorConsumers(c.id).toLocaleString('pt-BR')}{c.consumers[c.id]?.synthetic ? ' (demonstrativas)' : ''}</span></div>}
            {c.links.some((l) => l.id.startsWith('ita-')) && <p className={w.small} style={{ margin: 0 }}>Conexões do estudo demonstrativo: não representam a configuração hidráulica real.</p>}
          </>
        )}
        {tab === 'monitoramento' && (
          <>
            <Rows rows={[['Ocorrências a até 300 m', Object.entries(c.eventsNear).map(([k, n]) => `${k} ${n}`).join(' · ') || 'nenhuma']]} />
            {c.intakeId && (
              <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => useWater.setState({ selection: { kind: 'intake', id: c.intakeId! } })}>
                Acompanhamento hídrico da captação (bacia, estações, seca, balanço ANA)
              </button>
            )}
            {c.kind === 'poco' && <p className={w.small} style={{ margin: 0 }}>Aquífero cadastrado: {fmt(c.attrs.aquifero)}. O domínio hidrogeológico oficial (SGB) aparece ao clicar no mapa com a camada Aquíferos ligada.</p>}
          </>
        )}
      </div>
      <AssetHydElements assetId={c.id} />
      {c.kind === 'captacao' && c.attrs.system !== 'quixada' && <IntakeAvailability assetId={c.id} />}
      {c.kind === 'manancial' && <ReservoirCard />}
      <div className={s.section} style={{ flexDirection: 'row', gap: 6 }}>
        {edit ? (
          <>
            <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy} onClick={save}>{busy ? <LoaderCircle size={15} className="spin" /> : null} Salvar no cadastro</button>
            <button className={`${ui.btn} ${ui.sm}`} onClick={() => setEdit(null)}>Cancelar</button>
          </>
        ) : (
          <button className={`${ui.btn} ${ui.sm}`} onClick={startEdit}><Pencil size={14} /> Editar atributos</button>
        )}
      </div>
    </Panel>
  );
}

function Rows({ rows }: { rows: [string, string][] }) {
  return <div>{rows.map(([k, v]) => <div key={k} className={s.kv}><span>{k}</span><span>{v}</span></div>)}</div>;
}
