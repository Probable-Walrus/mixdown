// Runs before the page is drawn, so the right colours show from the first frame.
const systemTheme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
document.documentElement.dataset.theme = localStorage.getItem('theme') || systemTheme;
