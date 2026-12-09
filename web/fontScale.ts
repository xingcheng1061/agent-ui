/**
 * Global font scale. CSS reads `--font-scale` from the root element; Monaco and
 * xterm keep their own font sizes in JS and subscribe here to stay in sync.
 */
const STORAGE_KEY = 'agentui.fontScale';

/** Discrete steps keep fixed-height UI (rows, tabs, buttons) from breaking. */
export const FONT_SCALES = [0.85, 1, 1.15, 1.3] as const;
export type FontScale = typeof FONT_SCALES[number];

const listeners = new Set<(scale: FontScale) => void>();

function initial(): FontScale {
	try {
		const stored = Number(localStorage.getItem(STORAGE_KEY));
		if (FONT_SCALES.some(step => step === stored)) {
			return stored as FontScale;
		}
	} catch {
		// Storage blocked: use the default.
	}
	return 1;
}

let scale: FontScale = initial();

/** Applied immediately so the first paint already uses the saved scale. */
function apply(next: FontScale): void {
	document.documentElement.style.setProperty('--font-scale', String(next));
}

apply(scale);

export function getFontScale(): FontScale {
	return scale;
}

export function setFontScale(next: FontScale): void {
	if (!FONT_SCALES.some(step => step === next) || next === scale) {
		return;
	}
	scale = next;
	apply(next);
	try {
		localStorage.setItem(STORAGE_KEY, String(next));
	} catch {
		// A rejected write only means the choice is not remembered.
	}
	for (const listener of listeners) {
		listener(next);
	}
}

/** Steps through the scale; `direction` is +1 (larger) or -1 (smaller). */
export function stepFontScale(direction: number): FontScale {
	const index = FONT_SCALES.indexOf(scale);
	const next = FONT_SCALES[Math.max(0, Math.min(FONT_SCALES.length - 1, index + direction))]!;
	setFontScale(next);
	return next;
}

/** Subscribe to scale changes; returns an unsubscribe function. */
export function onFontScaleChange(listener: (scale: FontScale) => void): () => void {
	listeners.add(listener);
	return () => {
		listeners.delete(listener);
	};
}
