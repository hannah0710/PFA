// The page language: Chinese (the default) or English, chosen from the top
// navigation and remembered per browser.
//
// Text is written in place as a pair, t('补货建议', 'Restock'), so each
// string's two versions sit together where they're used. Words that come
// from the API (labels, notes, warnings) are worded by the backend in the
// language sent with every request (see api/http.ts); switching re-asks.

export type Lang = 'zh' | 'en';

const KEY = 'pfa.lang';

function saved(): Lang {
	try {
		return localStorage.getItem(KEY) === 'en' ? 'en' : 'zh';
	} catch {
		return 'zh';
	}
}

export const i18n = $state({ lang: saved() });

/** The text in the page's language. */
export function t(zh: string, en: string): string {
	return i18n.lang === 'en' ? en : zh;
}

/** 'en-US' / 'zh-CN', for toLocaleString and the <html lang>. */
export function locale(): string {
	return i18n.lang === 'en' ? 'en-US' : 'zh-CN';
}

const reloaders = new Set<() => unknown>();

/** Run `fn` when the language changes (to re-fetch what the API worded);
 * returns the unsubscribe. */
export function onLang(fn: () => unknown): () => void {
	reloaders.add(fn);
	return () => reloaders.delete(fn);
}

export function setLang(lang: Lang): void {
	if (lang === i18n.lang) return;
	i18n.lang = lang;
	try {
		localStorage.setItem(KEY, lang);
	} catch {
		// private window etc. — the choice just isn't remembered
	}
	document.documentElement.lang = locale();
	for (const fn of reloaders) fn();
}
