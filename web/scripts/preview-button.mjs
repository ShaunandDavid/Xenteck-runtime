// Explicit single-control activation for trusted, disposable preview pages only.
import { setTimeout as delay } from 'node:timers/promises';

export class PreviewButtonError extends Error {}

function exactLabel(value) {
  return typeof value === 'string' && value.length <= 120 && value.trim() === value &&
    value.length > 0 && !/[\u0000-\u001f\u007f-\u009f]/u.test(value);
}

export function selectButton(button, cue) {
  if (button === undefined && cue === undefined) return null;
  if (!exactLabel(button) || !exactLabel(cue) || button === cue) {
    throw new PreviewButtonError('Provide distinct exact button and success texts (1–120 printable characters each).');
  }
  return {button, cue};
}

export function interactionFence() {
  let active = false;
  let blocked = false;
  return {
    begin() { active = true; },
    refuse() {
      if (active) blocked = true;
      return active;
    },
    check() {
      if (blocked) throw new PreviewButtonError('Preview interaction attempted prohibited browser activity.');
    },
  };
}

export async function activateButton(page, selection, fence, remaining) {
  // Fence from the baseline check onwards; deny even an anonymous same-origin GET.
  fence.begin();
  const matches = page.getByRole('button', {name: selection.button, exact: true}).filter({visible: true});
  const success = page.getByText(selection.cue, {exact: true}).filter({visible: true});
  if (await success.count()) {
    throw new PreviewButtonError('The exact success text is already visible; no button was activated.');
  }
  if (await matches.count() !== 1) {
    throw new PreviewButtonError('Expected exactly one visible button with that accessible name.');
  }
  const chosen = await matches.elementHandle({timeout: remaining()});
  try {
    fence.check();
    // Pin the selected element. The fixed check and DOM activation run in the same turn;
    // no caller selectors or code, re-targeting, pointer simulation or implicit submit.
    const activated = await chosen.evaluate(node => {
      if (node.tagName !== 'BUTTON' || node.getAttribute('type')?.toLowerCase() !== 'button'
          || !node.isConnected || node.form || node.closest('form, [inert]')
          || node.matches(':disabled, [aria-disabled="true"]') || !node.getClientRects().length
          || getComputedStyle(node).visibility !== 'visible') return false;
      HTMLElement.prototype.click.call(node);
      return true;
    });
    if (!activated) throw new PreviewButtonError('Only enabled native type=button controls outside forms are supported.');
  } finally {
    await chosen.dispose().catch(() => {});
  }
  await success.first().waitFor({state: 'visible', timeout: remaining()});
  // Observe action reactions before producing a receipt. The fence stays active
  // through screenshot, if requested, and browser shutdown; it never reopens.
  await delay(Math.min(150, remaining()));
  fence.check();
  if (await success.count() !== 1) {
    throw new PreviewButtonError('Expected one visible exact success text after activation.');
  }
  return {action: 'dom_button_activation', cue_observed: true};
}
