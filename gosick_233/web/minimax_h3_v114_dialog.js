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
