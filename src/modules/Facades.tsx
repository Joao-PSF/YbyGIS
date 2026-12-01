import { useEffect, useRef, useState } from 'react';
import { Camera } from 'lucide-react';
import ui from '../styles/ui.module.scss';
import { api, API_URL } from '../lib/api';
import { toast, useUI } from '../store';

const CLASSES = ['residencial', 'comercial', 'misto', 'industrial', 'público', 'imóvel vazio', 'em obra', 'nova edificação', 'terreno'];
interface Facade { id: string; classification: string | null; method: string; url: string; created_at: string }

/** Photos shrunk in the browser (max 1024 px, JPEG ~0.7) so each stays under the 300 KB server limit. */
async function shrink(f: File): Promise<Blob> {
  const img = await createImageBitmap(f);
  const k = Math.min(1, 1024 / Math.max(img.width, img.height));
  const c = document.createElement('canvas');
  c.width = Math.round(img.width * k);
  c.height = Math.round(img.height * k);
  c.getContext('2d')!.drawImage(img, 0, 0, c.width, c.height);
  return new Promise((res) => c.toBlob((b) => res(b!), 'image/jpeg', 0.7));
}

/** Facade images linked to a property, with a classification entered by a person (no automatic model). */
export function FacadeSection({ datasetId, matricula }: { datasetId: string; matricula: string }) {
  const [list, setList] = useState<Facade[]>([]);
  const ref = useRef<HTMLInputElement>(null);
  const server = useUI((u) => u.server);
  const load = () => api<Facade[]>(`/ops/facades?dataset_id=${encodeURIComponent(datasetId)}&matricula=${encodeURIComponent(matricula)}`).then(setList, () => setList([]));
  useEffect(() => {
    if (server === 'online') load();
  }, [datasetId, matricula, server]); // eslint-disable-line react-hooks/exhaustive-deps
  if (server !== 'online') return null;
  async function upload(f: File) {
    try {
      const fd = new FormData();
      fd.append('dataset_id', datasetId);
      fd.append('matricula', matricula);
      fd.append('image', await shrink(f), 'fachada.jpg');
      await api('/ops/facades', { method: 'POST', body: fd });
      load();
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  async function classify(id: string, classification: string) {
    await api(`/ops/facades/${id}`, { method: 'PATCH', json: { classification: classification || null } });
    load();
  }
  return (
    <div style={{ padding: '8px 16px', display: 'flex', flexDirection: 'column', gap: 8 }}>
      <strong style={{ fontSize: 13 }}>Fachada <span className={ui.faint}>classificação manual</span></strong>
      {list.map((f) => (
        <div key={f.id} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <img src={`${API_URL}${f.url.replace(/^\/api/, '')}`} alt="Fachada do imóvel" style={{ width: 72, height: 54, objectFit: 'cover', borderRadius: 6 }} />
          <select className={ui.select} value={f.classification ?? ''} onChange={(e) => classify(f.id, e.target.value)} aria-label="Classificação da fachada">
            <option value="">Não classificada</option>
            {CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
      ))}
      <input ref={ref} type="file" accept="image/*" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
      <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => ref.current?.click()}><Camera size={15} /> Vincular foto</button>
      <span className={ui.faint} style={{ fontSize: 12 }}>Sem modelo de visão computacional nesta etapa: a classificação é feita por uma pessoa e registrada como manual.</span>
    </div>
  );
}
