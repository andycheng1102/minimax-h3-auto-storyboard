export function closeOnOutsideClick(surface, close, isOutside = event => event.target === surface) {
  let pressedOutside = false;
  const onPointerDown = event => {
    pressedOutside = event.button === 0 && isOutside(event);
  };
  const onPointerUp = event => {
    pressedOutside = pressedOutside && event.button === 0 && isOutside(event);
  };
  const onClick = event => {
    const dismiss = pressedOutside && event.button === 0 && isOutside(event);
    pressedOutside = false;
    if (dismiss) close(event);
  };
  surface.addEventListener('pointerdown', onPointerDown, true);
  surface.addEventListener('pointerup', onPointerUp, true);
  surface.addEventListener('click', onClick, true);
  return () => {
    surface.removeEventListener('pointerdown', onPointerDown, true);
    surface.removeEventListener('pointerup', onPointerUp, true);
    surface.removeEventListener('click', onClick, true);
  };
}

// Checkbox and modifier clicks share the same range anchor.
export function bindListSelection(row, checkbox, id, visibleIds, selection, setSelected, refresh) {
  const toggle = event => {
    const checked = !selection.has(id);
    const ids = visibleIds();
    const start = ids.indexOf(selection.anchor);
    const end = ids.indexOf(id);
    if (event.shiftKey && start >= 0 && end >= 0) {
      for (const key of ids.slice(Math.min(start, end), Math.max(start, end) + 1)) setSelected(key, checked);
    } else {
      setSelected(id, checked);
      selection.anchor = id;
    }
    refresh();
  };
  checkbox.onclick = event => {
    event.stopPropagation();
    toggle(event);
  };
  row.addEventListener('click', event => {
    if (!(event.ctrlKey || event.shiftKey) || event.target.closest('button, input, a, summary')) return;
    event.preventDefault();
    toggle(event);
  });
}
