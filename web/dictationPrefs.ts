/**
 * Dictation preferences stored in this browser.
 *
 * A click-to-start mic should stop itself: on desktop nobody wants to keep a
 * key held or remember to click again. The limit is configurable so long
 * dictation is still possible.
 */

export const DICTATION_LIMITS = [15, 30, 60, 120] as const;
export type DictationLimit = typeof DICTATION_LIMITS[number];

const KEY = 'agentui.dictationLimit';
const DEFAULT: DictationLimit = 30;

export function readDictationLimit(): DictationLimit {
	try {
		const value = Number(localStorage.getItem(KEY));
		return DICTATION_LIMITS.includes(value as DictationLimit) ? value as DictationLimit : DEFAULT;
	} catch {
		return DEFAULT;
	}
}

export function writeDictationLimit(value: DictationLimit): void {
	try {
		localStorage.setItem(KEY, String(value));
	} catch {
		// Private mode: the choice lasts for this page only.
	}
}
