/**
 * An immediate tooltip for the icon buttons, replacing the browser's slow
 * native `title` bubble. Uses event delegation so no button has to change:
 * the `title` of the hovered element becomes the tooltip text and is put back
 * when the pointer leaves.
 */
import { useEffect, useState } from 'react';

interface Tip {
	readonly text: string;
	readonly x: number;
	readonly y: number;
}

export function HoverTip() {
	const [tip, setTip] = useState<Tip | undefined>(undefined);

	useEffect(() => {
		let current: HTMLElement | undefined;
		let timer: number | undefined;

		const clear = () => {
			if (timer !== undefined) {
				window.clearTimeout(timer);
				timer = undefined;
			}
			if (current) {
				const saved = current.dataset.hoverTip;
				if (saved !== undefined) {
					current.title = saved;
					delete current.dataset.hoverTip;
				}
			}
			current = undefined;
			setTip(undefined);
		};

		const show = (event: MouseEvent) => {
			const target = event.target;
			if (!(target instanceof Element)) {
				return;
			}
			const element = target.closest<HTMLElement>('[title]');
			if (!element || element === current) {
				return;
			}
			clear();
			const text = element.title;
			if (!text) {
				return;
			}
			// Suspend the native bubble while ours is on screen.
			element.dataset.hoverTip = text;
			element.title = '';
			current = element;
			const rect = element.getBoundingClientRect();
			timer = window.setTimeout(() => {
				setTip({ text, x: rect.left + rect.width / 2, y: rect.bottom + 6 });
				timer = undefined;
			}, 120);
		};

		document.addEventListener('mouseover', show);
		document.addEventListener('mouseout', event => {
			if (current && !current.contains(event.relatedTarget as Node | null)) {
				clear();
			}
		});
		window.addEventListener('scroll', clear, true);
		return () => {
			document.removeEventListener('mouseover', show);
			clear();
		};
	}, []);

	if (!tip) {
		return null;
	}
	return <div className="hover-tip" style={{ left: tip.x, top: tip.y }}>{tip.text}</div>;
}
