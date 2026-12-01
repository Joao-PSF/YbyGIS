import { confirmAction, toast, useUI, useWorkspace } from '../store';

export function deleteZone(id: string) {
  const zone = useWorkspace.getState().zones.find((z) => z.id === id);
  if (!zone) return;
  confirmAction('Excluir zona', `“${zone.name}” será removida permanentemente deste projeto.`, 'Excluir', () => {
    useWorkspace.getState().removeZone(id);
    useUI.setState((u) => ({ selectedZoneIds: u.selectedZoneIds.filter((z) => z !== id) }));
    toast(`${zone.name} excluída.`);
  });
}

export function duplicateZone(id: string) {
  const copy = useWorkspace.getState().duplicateZone(id);
  if (copy) useUI.setState({ selectedZoneIds: [copy] });
}
