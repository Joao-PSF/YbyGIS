/** The active project of the app: its model and runs in the engine and, with the same id, the assets of the register (PostGIS). */
import { create } from 'zustand';
import { toast } from '../store';
import { useWater } from '../water/store';
import { closeProject, lastProject, openProject, rememberProject, useSim } from './store';

interface ProjectState { current: string | null; dialog: boolean; loading: boolean }
export const useProject = create<ProjectState>()(() => ({ current: null, dialog: false, loading: false }));

export async function openProjectEverywhere(id: string): Promise<boolean> {
  useProject.setState({ loading: true });
  try {
    const [engine, study] = await Promise.all([openProject(id), import('../modules/study').then((m) => m.openStudy(id))]);
    if (!engine && !study) {
      closeProject();
      if (lastProject() === id) rememberProject(null);
      useProject.setState({ current: null });
      toast('Projeto não encontrado neste servidor.', 'erro');
      return false;
    }
    rememberProject(id);
    useProject.setState({ current: id });
    const sim = !!useSim.getState().elements?.crs;
    if (sim) useWater.getState().toggle('hydnet', false); // the simulated network takes its place
    const { useStudy, fitStudy } = await import('../modules/study');
    const box = useStudy.getState().data?.bbox;
    if (!sim && box) fitStudy(box);
    return true;
  } catch (e) {
    toast(`Não foi possível abrir o projeto: ${(e as Error).message}`, 'erro');
    return false;
  } finally {
    useProject.setState({ loading: false });
  }
}

// Browsers of earlier versions remembered a demonstration the app opened by itself: that memory, and the view it framed, lead to
// the selector. At load, before the map reads its view.
if (localStorage.getItem('ybygis-study') !== null) {
  localStorage.removeItem('ybygis-study');
  localStorage.removeItem('ybygis:view');
}

/** On start: the last project when it still exists, otherwise the selector. */
export async function startProject() {
  if (useProject.getState().loading) return; // StrictMode runs effects twice
  const id = lastProject();
  if (!id || !(await openProjectEverywhere(id))) useProject.setState({ dialog: true });
}
