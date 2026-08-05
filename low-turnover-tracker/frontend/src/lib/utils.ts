export function formatCurrency(value: number | null | undefined): string {
	if (value == null) return '—';
	return new Intl.NumberFormat('en-US', {
		style: 'currency',
		currency: 'USD',
		minimumFractionDigits: 2,
		maximumFractionDigits: 2,
	}).format(value);
}

export function formatNumber(value: number | null | undefined): string {
	if (value == null) return '—';
	return new Intl.NumberFormat('en-US').format(value);
}

export function formatPct(value: number | null | undefined): string {
	if (value == null) return '—';
	return `${value >= 0 ? '+' : ''}${value.toFixed(1)}%`;
}
