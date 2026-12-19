import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const styles = readFileSync(new URL('../styles.css', import.meta.url), 'utf8');
const componentPaths = [
  './shared/ui/aba-card.component.ts',
  './shared/ui/aba-metric-card.component.ts',
  './shared/ui/aba-quick-access-card.component.ts',
  './shared/ui/aba-section-header.component.ts',
  './shared/ui/aba-state-message.component.ts',
];
const componentSources = componentPaths.map(path =>
  readFileSync(new URL(path, import.meta.url), 'utf8'),
);
const appSource = readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8')
  + '\n'
  + readFileSync(new URL('./app.component.css', import.meta.url), 'utf8');
// 3A-351: the receivables-ageing h3 section header moved with the reports
// workspace, so the h3 count spans both homes.
const reportsWorkspaceSource = readFileSync(new URL('./reports-workspace.component.ts', import.meta.url), 'utf8');
const integrityWorkspaceSource = readFileSync(new URL('./integrity-workspace.component.ts', import.meta.url), 'utf8');
const platformAdminSource = readFileSync(new URL('./platform-admin.component.ts', import.meta.url), 'utf8');
const mobileHeaderSource = readFileSync(new URL('./shared/ui/aba-mobile-app-header.component.css', import.meta.url), 'utf8');
const designSystemStyles = readFileSync(new URL('../design-system.css', import.meta.url), 'utf8');
const appStyles = readFileSync(new URL('./app.component.css', import.meta.url), 'utf8');

test('semantic design tokens are defined once and cover the shared UI foundation', () => {
  const tenantThemeStart = styles.indexOf('/* Tenant identity presets:');
  const baseTokenStyles = tenantThemeStart < 0 ? styles : styles.slice(0, tenantThemeStart);
  const definitions = [...baseTokenStyles.matchAll(/^\s*(--aba-[\w-]+)\s*:/gm)].map(match => match[1]);
  assert.equal(new Set(definitions).size, definitions.length, 'base design token names must be defined once');

  // Tenant themes are an explicit, server-allowlisted override layer. Keep the
  // base token contract unique while permitting only the four primary palette
  // tokens to be overridden by the three reviewed presets.
  const tenantThemeStyles = tenantThemeStart < 0 ? '' : styles.slice(tenantThemeStart);
  const themeBlocks = [...tenantThemeStyles.matchAll(/\.shell\[data-tenant-theme="(ocean|forest|warm)"\]\s*\{([^}]*)\}/g)];
  assert.deepEqual(themeBlocks.map(match => match[1]).sort(), ['forest', 'ocean', 'warm']);
  const allowedThemeTokens = new Set([
    '--aba-color-primary', '--aba-color-primary-strong',
    '--aba-color-primary-soft', '--aba-color-primary-border',
    '--aiba-brand', '--aiba-brand-strong', '--aiba-brand-bright',
    '--aiba-brand-soft', '--aiba-brand-line', '--aiba-brand-teal',
    '--aiba-brand-teal-deep', '--aiba-brand-teal-light', '--aiba-nav-accent',
  ]);
  for (const block of themeBlocks) {
    const names = [...block[2].matchAll(/(--[\w-]+)\s*:/g)].map(match => match[1]);
    assert.ok(names.length > 0, 'each tenant theme must override a reviewed palette');
    for (const name of names) assert.ok(allowedThemeTokens.has(name), `unexpected tenant theme token: ${name}`);
  }

  const required = [
    '--aba-color-primary',
    '--aba-color-primary-strong',
    '--aba-color-primary-soft',
    '--aba-color-primary-border',
    '--aba-color-on-primary',
    '--aba-color-text-primary',
    '--aba-color-text-muted',
    '--aba-color-text-secondary',
    '--aba-color-text-tertiary',
    '--aba-color-text-inverse',
    '--aba-color-page',
    '--aba-color-surface',
    '--aba-color-surface-subtle',
    '--aba-color-surface-hover',
    '--aba-color-border',
    '--aba-color-border-subtle',
    '--aba-color-border-strong',
    '--aba-color-focus',
    '--aba-color-focus-ring',
    '--aba-color-danger-soft',
    '--aba-color-danger-border',
    '--aba-color-danger-text',
    '--aba-color-success-soft',
    '--aba-color-success-border',
    '--aba-color-success-text',
    '--aba-color-info',
    '--aba-color-info-soft',
    '--aba-color-info-border',
    '--aba-color-info-text',
    '--aba-color-warning-soft',
    '--aba-color-warning-border',
    '--aba-color-warning-text',
    '--aba-color-nav-surface',
    '--aba-color-nav-surface-deep',
    '--aba-color-nav-surface-raised',
    '--aba-color-nav-surface-glass',
    '--aba-color-nav-border',
    '--aba-color-nav-text',
    '--aba-color-nav-muted',
    '--aba-color-nav-accent',
    '--aba-color-nav-active-start',
    '--aba-color-nav-active-end',
    '--aba-shadow-nav-menu',
    '--aba-shadow-nav-dock',
    '--aba-color-hero-start',
    '--aba-color-hero-mid',
    '--aba-color-hero-end',
    '--aba-color-hero-text',
    '--aba-color-hero-muted',
    '--aba-font-family',
    '--aba-font-size-xs',
    '--aba-font-size-sm',
    '--aba-font-size-base',
    '--aba-font-size-lg',
    '--aba-font-size-xl',
    '--aba-line-height-normal',
    '--aba-line-height-relaxed',
    '--aba-font-weight-medium',
    '--aba-font-weight-semibold',
    '--aba-font-weight-bold',
    '--aba-space-1',
    '--aba-space-2',
    '--aba-space-3',
    '--aba-space-4',
    '--aba-space-5',
    '--aba-space-6',
    '--aba-space-8',
    '--aba-space-10',
    '--aba-radius-control',
    '--aba-radius-card',
    '--aba-radius-panel',
    '--aba-radius-pill',
    '--aba-shadow-card',
    '--aba-shadow-card-hover',
    '--aba-shadow-popover',
    '--aba-motion-fast',
    '--aba-motion-normal',
    '--aba-easing-standard',
    '--aba-focus-ring-width',
    '--aba-focus-ring-offset',
    '--aba-control-height',
    '--aba-control-radius',
    '--aba-control-padding-inline',
    '--aba-layout-sidebar',
    '--aba-layout-content-max',
    '--aba-layout-mobile-nav',
    '--aba-z-index-sticky',
    '--aba-z-index-dropdown',
    '--aba-z-index-toast',
    '--aba-z-index-dialog',
  ];

  for (const token of required) {
    assert.equal(definitions.filter(name => name === token).length, 1, `${token} must be defined exactly once`);
  }
  // Owner restore 2026-11-27 (3A-919): the dock tab token is 61px again —
  // the 2026-11-25 repair slimmed it to 52px and the owner ordered the
  // week-ago geometry back.
  assert.ok(styles.includes('--aba-layout-mobile-nav: 61px'), 'dock tab token must be 61px after the owner restore');
});

test('shared UI primitives consume the semantic token layer instead of owning a parallel palette', () => {
  for (const [index, source] of componentSources.entries()) {
    assert.match(source, /var\(--aba-[\w-]+/,
      `${componentPaths[index]} must consume shared design tokens`);
  }
});

test('global foundation preserves focus visibility, reduced motion, and local Arabic font fallback', () => {
  assert.match(styles, /:focus-visible/);
  assert.match(styles, /prefers-reduced-motion:\s*reduce/);
  assert.match(styles, /Noto Sans Arabic/);
  assert.match(styles, /system-ui/);
  assert.match(styles, /color-scheme:\s*light/);
});


test('the workspace shell consumes semantic navigation and layout tokens', () => {
  const requiredShellTokens = [
    '--aba-color-nav-surface',
    '--aba-color-nav-text',
    '--aba-color-nav-surface-raised',
    '--aba-color-nav-active-start',
    '--aba-color-nav-active-end',
    '--aba-color-nav-accent',
    '--aba-layout-sidebar',
    '--aba-layout-content-max',
    '--aba-layout-mobile-nav',
  ];
  for (const token of requiredShellTokens) {
    assert.ok(appSource.includes(`var(${token}`), `app shell must consume ${token}`);
  }
});


test('app-wide focus indicators use the same visible focus tokens as shared controls', () => {
  assert.match(appSource, /button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,a:focus-visible,summary:focus-visible\{outline:var\(--aba-focus-ring-width,3px\) solid var\(--aba-color-focus-ring,#2563eb\);outline-offset:var\(--aba-focus-ring-offset,2px\)\}/);
});


test('shared section headers preserve h2/h3 hierarchy for nested workspace sections', () => {
  const sectionHeaderSource = componentSources[3];
  assert.match(sectionHeaderSource, /readonly level = input<2 \| 3>\(2\)/);
  assert.match(sectionHeaderSource, /@if \(level\(\) === 3\)/);
  assert.match(sectionHeaderSource, /<h3 \[id\]="titleId\(\) \|\| null">/);
  // T18 Slice H: four more nested sections joined the level-3 set (the two
  // CSV import panels and the two data-integrity subsections), so the count
  // is 6: receivables ageing, customer statement, CSV imports ×2, integrity ×2.
  // 3A-351: the ageing one lives in the deferred reports workspace now.
  // 3A-376: the two integrity subsections live in the integrity workspace now.
  assert.equal(
    [...appSource.matchAll(/<aba-section-header \[level\]="3"/g)].length
    + [...reportsWorkspaceSource.matchAll(/<aba-section-header \[level\]="3"/g)].length
    + [...integrityWorkspaceSource.matchAll(/<aba-section-header \[level\]="3"/g)].length, 6,
    'nested sections must use h3: receivables ageing, customer statement, CSV imports, integrity subsections');
});

test('shared section headers stack heading copy and actions on narrow screens without clipping long localized titles', () => {
  const sectionHeaderSource = componentSources[3];
  assert.match(sectionHeaderSource, /\.aba-section-header h2,\.aba-section-header h3\{overflow-wrap:anywhere\}/);
  assert.match(sectionHeaderSource, /@media\(max-width:600px\)\{[\s\S]*\.aba-section-header\{display:grid;grid-template-columns:minmax\(0,1fr\)/);
  assert.match(sectionHeaderSource, /\.aba-section-header__actions\{width:100%;min-width:0;justify-content:flex-start\}/);
});


test('native Angular validation styles touched and submitted invalid controls without styling untouched fields', () => {
  assert.match(styles, /\.shell input\.ng-invalid\.ng-touched/);
  assert.match(styles, /\.shell select\.ng-invalid\.ng-touched/);
  assert.match(styles, /\.shell textarea\.ng-invalid\.ng-touched/);
  assert.match(styles, /\.shell form\.ng-submitted input\.ng-invalid/);
  assert.match(styles, /border-color: var\(--aba-color-danger-border\)/);
  assert.match(styles, /background-color: var\(--aba-color-danger-soft\)/);
  assert.match(styles, /:not\(\[type="checkbox"\]\):not\(\[type="radio"\]\):not\(\[type="file"\]\)/);
});


test('inline field errors use shared semantic danger and typography tokens', () => {
  assert.match(styles, /\.field-error\s*\{[^}]*color:\s*var\(--aba-color-danger-text\)/);
  assert.match(styles, /\.field-error\s*\{[^}]*font-size:\s*var\(--aba-font-size-xs\)/);
  assert.match(styles, /\.field-error\s*\{[^}]*overflow-wrap:\s*anywhere/);
});


test('sign-in form receives the same touched and submitted invalid-control treatment as workspace forms', () => {
  assert.match(styles, /\.auth-card input\.ng-invalid\.ng-touched/);
  assert.match(styles, /\.auth-card form\.ng-submitted input\.ng-invalid/);
  assert.match(styles, /\.auth-card input\.ng-invalid\.ng-touched:focus-visible/);
  assert.match(styles, /\.field-error\s*\{[^}]*color:\s*var\(--aba-color-danger-text\)/);
});


const colorToken = (name: string): string => {
  const line = styles.split(/\r?\n/).find(value => value.trimStart().startsWith(name + ':'));
  const match = line?.match(/^\s*--aba-[\w-]+:\s*(#[0-9a-fA-F]{6})\s*;?\s*$/);
  assert.ok(match, `missing six-digit color token: ${name}`);
  return match[1];
};

const relativeLuminance = (hex: string): number => {
  const channels = hex.slice(1).match(/.{2}/g)!.map(value => parseInt(value, 16) / 255);
  const linear = channels.map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
};

const contrastRatio = (foreground: string, background: string): number => {
  const values = [relativeLuminance(foreground), relativeLuminance(background)].sort((a, b) => b - a);
  return (values[0] + 0.05) / (values[1] + 0.05);
};

test('semantic text colors meet WCAG AA and the focus indicator meets 3:1 non-text contrast', () => {
  const textPairs = [
    ['--aba-color-text-primary', '--aba-color-surface'],
    ['--aba-color-text-primary', '--aba-color-page'],
    ['--aba-color-text-muted', '--aba-color-surface'],
    ['--aba-color-text-secondary', '--aba-color-surface'],
    ['--aba-color-text-secondary', '--aba-color-page'],
    ['--aba-color-text-secondary', '--aba-color-info-soft'],
    ['--aba-color-text-tertiary', '--aba-color-surface'],
    ['--aba-color-nav-text', '--aba-color-nav-surface'],
    ['--aba-color-nav-muted', '--aba-color-nav-surface'],
    ['--aba-color-hero-muted', '--aba-color-hero-mid'],
    ['--aba-color-danger-text', '--aba-color-danger-soft'],
    ['--aba-color-success-text', '--aba-color-success-soft'],
    ['--aba-color-info-text', '--aba-color-info-soft'],
    ['--aba-color-warning-text', '--aba-color-warning-soft'],
    ['--aba-color-on-primary', '--aba-color-primary'],
  ];
  for (const [foreground, background] of textPairs) {
    const ratio = contrastRatio(colorToken(foreground), colorToken(background));
    assert.ok(ratio >= 4.5, `${foreground} on ${background} must be >= 4.5:1 (got ${ratio.toFixed(2)}:1)`);
  }

  const focus = colorToken('--aba-color-focus-ring');
  for (const surface of ['--aba-color-surface', '--aba-color-page']) {
    const ratio = contrastRatio(focus, colorToken(surface));
    assert.ok(ratio >= 3, `focus indicator on ${surface} must be >= 3:1 (got ${ratio.toFixed(2)}:1)`);
  }
});


test('small labels on page, info and Platform Admin surfaces use WCAG AA secondary text', () => {
  const adminRules = [
    /\.admin-shell\{[^}]*--muted:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.metric-card small\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.amount span\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.empty-state\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.business-link small\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.muted-role\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.loading-block\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.admin-footer\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
    /\.filters input::placeholder,\.status-form textarea::placeholder\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\);opacity:1/,
    /\.data-note small\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/,
  ];
  for (const rule of adminRules) assert.match(platformAdminSource, rule);
  assert.match(mobileHeaderSource, /\.context-label\s*\{[^}]*color:\s*var\(--aba-color-text-secondary,\s*#5d6878\)/);
  assert.match(appSource, /\.mobile-page-heading \.eyebrow\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/);
  assert.match(appSource, /mobile-deploy-time\{[^}]*color:var\(--aba-color-text-secondary,#5d6878\)/);
});

test('Phase 2 interaction foundation centralizes touch targets, form controls, and shared surfaces', () => {
  for (const token of ['--aba-control-height', '--aba-control-radius', '--aba-control-padding-inline']) {
    assert.equal(styles.split('\n').filter(line => line.trimStart().startsWith(token + ':')).length, 1,
      `${token} must be defined exactly once`);
  }

  assert.ok(styles.includes(':root body .shell button:not(.nav-item):not(.mobile-more):not(.aba-quick-access)'));
  assert.match(componentSources[2], /min-height:104px/);
  assert.ok(componentSources[2].includes('border-radius:var(--aba-radius-card'));
  assert.ok(styles.includes('min-height: var(--aba-control-height)'));
  assert.ok(styles.includes(':root body .shell input:not([type="checkbox"])'));
  assert.ok(styles.includes(':root body .shell select'));
  assert.ok(styles.includes('border-radius: var(--aba-control-radius)'));
  assert.ok(styles.includes(':root body .shell .primary:hover:not(:disabled)'));
  assert.ok(styles.includes(':root body .shell .secondary:hover:not(:disabled)'));
  assert.ok(styles.includes(':root body .shell .table-wrap tbody tr:hover'));
  assert.ok(styles.includes('@media (forced-colors: active)'));
  assert.ok(appSource.includes('input,select,textarea{font-size:16px!important;min-height:44px}'));
});


test('destructive secondary actions retain semantic danger styling', () => {
  assert.ok(styles.includes(':root body .shell .secondary.danger'));
  assert.ok(styles.includes(':root body .shell .secondary.danger:hover:not(:disabled)'));
  assert.ok(styles.includes('color: var(--aba-color-danger-text)'));
  assert.ok(styles.includes('background: var(--aba-color-danger-soft)'));
});


test('route-level headings, filters, notices, and assistant messages share semantic surfaces', () => {
  for (const selector of [
    ':root body .shell .topbar h1',
    ':root body .shell .section-head h2',
    ':root body .shell .count',
    ':root body .shell .inline-form',
    ':root body .shell .notice',
    ':root body .shell .chat-message.user-message',
    ':root body .shell .suggestion-card:hover',
  ]) assert.ok(styles.includes(selector), `missing shared UX selector: ${selector}`);

  assert.ok(styles.includes('font-size: clamp(var(--aba-font-size-2xl)'));
  assert.ok(styles.includes('background: var(--aba-color-success-soft)'));
  assert.ok(styles.includes('background: var(--aba-color-primary-soft)'));
});


test('authentication and nested form surfaces use semantic tokens', () => {
  for (const selector of [
    ':root body .shell .auth-card',
    ':root body .shell .setup-card',
    ':root body .shell .invoice-create-panel',
    ':root body .shell .invoice-create-button',
    ':root body .shell .invoice-line-row',
    ':root body .shell .aging-buckets > div',
    ':root body .shell .version-pill',
  ]) assert.ok(styles.includes(selector), `missing semantic surface selector: ${selector}`);

  assert.ok(styles.includes('box-shadow: var(--aba-shadow-popover)'));
  assert.ok(styles.includes('background: var(--aba-color-surface-subtle)'));
  assert.ok(styles.includes('color: var(--aba-color-primary-strong)'));
  assert.ok(styles.includes(':root body .shell .auth-card > p:not(.eyebrow)'));
  assert.ok(styles.includes(':root body .shell .setup-card > p:not(.eyebrow)'));
});


test('helper, warning, import and install surfaces use semantic contrast tokens', () => {
  for (const selector of [
    ':root body .shell .csv-import-panel',
    ':root body .shell .csv-import-errors',
    ':root body .shell .warning-notice',
    ':root body .shell .divider',
    ':root body .shell .footnote',
    ':root body .shell .metric small',
    ':root body .shell footer span',
    ':root body .shell .install-button',
  ]) assert.ok(styles.includes(selector), `missing semantic helper selector: ${selector}`);

  assert.ok(styles.includes('color: var(--aba-color-danger-text)'));
  assert.ok(styles.includes('color: var(--aba-color-warning-text)'));
  assert.ok(styles.includes('color: var(--aba-color-text-tertiary)'));
  assert.ok(styles.includes('background: var(--aba-color-success-soft)'));
});


test('reduced-motion preference disables nonessential interaction motion', () => {
  assert.ok(styles.includes('/* Shared interactive controls honor reduced-motion preferences. */'));
  assert.ok(styles.includes(':root body .shell button'));
  assert.ok(styles.includes(':root body .shell .suggestion-card'));
  assert.ok(styles.includes('transition: none !important'));
  assert.ok(styles.includes('animation: none !important'));
  assert.ok(styles.includes(':root body .shell .global-loading'));
});


test('generic notices use neutral informational semantics while warnings stay distinct', () => {
  assert.ok(styles.includes(':root body .shell .notice {'));
  assert.ok(styles.includes('border-color: var(--aba-color-info-border)'));
  assert.ok(styles.includes('background: var(--aba-color-info-soft)'));
  assert.ok(styles.includes('color: var(--aba-color-info-text)'));
  assert.ok(styles.includes(':root body .shell .warning-notice'));
  assert.ok(styles.includes('background: var(--aba-color-warning-soft)'));
  assert.ok(styles.includes('color: var(--aba-color-warning-text)'));
  assert.ok(styles.includes(':root body .shell .install-help'));
  assert.ok(styles.includes('background: var(--aba-color-info-soft)'));
  assert.ok(styles.includes(':root body .shell .notice.success'));
  assert.ok(styles.includes('background: var(--aba-color-success-soft)'));
  assert.ok(styles.includes(':root body .shell .notice.error'));
  assert.ok(styles.includes('background: var(--aba-color-danger-soft)'));
  assert.ok(styles.includes(':root body .shell .notice.warn'));
  assert.ok(styles.includes('background: var(--aba-color-warning-soft)'));
});


test('forced-colors focus fallback includes the native disclosure control', () => {
  const forcedColors = styles.slice(styles.indexOf('@media (forced-colors: active)'));
  assert.ok(forcedColors.includes(':root body .shell summary:focus-visible'));
  assert.ok(forcedColors.includes('outline: 2px solid Highlight'));
  assert.ok(forcedColors.includes('box-shadow: none'));
});


test('shared quick-access cards keep their card-specific dimensions', () => {
  assert.ok(styles.includes('button:not(.nav-item):not(.mobile-more):not(.aba-quick-access)'));
  assert.match(componentSources[2], /min-height:104px/);
  assert.match(componentSources[2], /border-radius:var\(--aba-radius-card/);
});


test('keyboard-scrollable table regions receive the shared visible focus treatment', () => {
  assert.match(styles, /:root body \.shell \.table-wrap:focus-visible,\s*:root body \.shell \.chat-log:focus-visible\s*\{[^}]*outline:/);
  const forcedColors = styles.slice(styles.indexOf('@media (forced-colors: active)'));
  assert.ok(forcedColors.includes(':root body .shell .table-wrap:focus-visible'));
  assert.ok(forcedColors.includes(':root body .shell .chat-log:focus-visible'));
  assert.ok(forcedColors.includes('outline: 2px solid Highlight'));
});


test('shared shell surfaces reuse semantic color tokens', () => {
  for (const declaration of [
    'color:var(--aba-color-text-inverse,#fff)',
    'color:var(--aba-color-text-tertiary,#6b7280)',
    'color:var(--aba-color-text-muted,#334155)',
    'color:var(--aba-color-text-secondary,#64748b)',
    'color:var(--aba-color-nav-muted,#9ca3af)',
    'background:var(--aba-color-surface-subtle,#f8fafc)',
    'background:var(--aba-color-surface,#fff)',
    'background:var(--aba-color-primary,#0f766e)',
    'background:var(--aba-color-nav-surface-raised,#1e293b)',
    'border:1px solid var(--aba-color-border-subtle,#e2e8f0)',
  ]) assert.ok(appStyles.includes(declaration), `missing semantic shell declaration: ${declaration}`);
  for (const raw of ['color:#6b7280', 'color:#334155', 'color:#64748b', 'color:#4b5563', 'color:#9ca3af', 'background:#f8fafc', 'background:#0f766e', 'background:#1e293b']) {
    assert.equal(appStyles.includes(raw), false, `raw shell color should use a semantic token: ${raw}`);
  }
});


test('mobile navigation dock reuses the shared navigation palette', () => {
  for (const declaration of [
    'border:1px solid var(--aba-color-nav-border,#334155)',
    'background:var(--aba-color-nav-surface-glass,rgb(15 23 42 / 96%))',
    'color:var(--aba-color-nav-text,#cbd5e1)',
    'color:var(--aba-color-primary-border,#99f6e4)',
  ]) assert.ok(appStyles.includes(declaration));
});


test('Arabic RTL heading levels use natural connected-script letter spacing', () => {
  assert.match(designSystemStyles, /:root body \.shell\[dir="rtl"\] :is\(h1, h2, h3\) \{\s*letter-spacing: normal;/);
});

test('Arabic RTL navigation and eyebrow labels use natural tracking', () => {
  assert.match(designSystemStyles, /:root body \.shell\[dir="rtl"\] :is\(\.eyebrow, \.nav-label, \.mobile-more-group h3\) \{\s*letter-spacing: normal;/);
});


test('Arabic typography overrides stay RTL-scoped and preserve English heading tracking', () => {
  assert.match(designSystemStyles, /:root body \.shell\[dir="rtl"\] :is\(h1, h2, h3\) \{\s*letter-spacing: normal;/);
  assert.match(designSystemStyles, /:root body \.shell \.topbar h1,[\s\S]*?letter-spacing: -\.035em;/);
  assert.match(designSystemStyles, /:root body \.shell\[dir="rtl"\] :is\(\.eyebrow, \.nav-label, \.mobile-more-group h3\) \{\s*letter-spacing: normal;/);
  assert.doesNotMatch(designSystemStyles, /:root body \.shell\s+:is\(h1, h2, h3\) \{\s*letter-spacing: normal;/);
});;


test('shared cards follow the approved hybrid visual direction with balanced mobile density', () => {
  const cardSource = componentSources[0];
  const metricSource = componentSources[1];
  const quickAccessSource = componentSources[2];

  assert.match(styles, /--aba-radius-card:\s*16px/);
  assert.match(cardSource, /border-radius:var\(--aba-radius-card, 16px\)/);
  assert.match(cardSource, /overflow-wrap:anywhere/);
  assert.match(metricSource, /\.aba-metric-card::before/);
  assert.match(metricSource, /@media\(max-width:760px\)/);
  assert.match(metricSource, /min-height:112px/);
  assert.match(quickAccessSource, /grid-template-columns:32px minmax\(0,1fr\)/);
  assert.match(quickAccessSource, /min-height:96px/);
  assert.match(quickAccessSource, /prefers-reduced-motion:reduce/);
});


test('mobile forms and record cards use readable phone-sized controls without dropping data fields', () => {
  assert.match(designSystemStyles, /@media \(max-width: 760px\)[\s\S]*?min-height: 48px;[\s\S]*?font-size: 16px;/);
  assert.match(designSystemStyles, /aba-record-table tbody tr \{[\s\S]*?border-radius: 16px;/);
  assert.match(designSystemStyles, /aba-record-table tbody :is\(td, th\) \{[\s\S]*?padding: 12px 13px;/);
  assert.match(designSystemStyles, /aba-record-table__sort-button \{[\s\S]*?min-height: 44px;/);
});


test('tenant identity is applied through localized labels and fixed theme tokens only', () => {
  assert.match(appSource, /get tenantDisplayName\(\): string/);
  assert.match(appSource, /this\.language === 'ar'[\s\S]*?profile\?\.display_name_ar/);
  assert.match(appSource, /profile && !profile\.show_platform_name[\s\S]*?this\.business\?\.name/);
  assert.match(appSource, /get showPlatformNameTag\(\): boolean/);
  assert.match(appSource, /\[attr\.data-tenant-theme\]="tenantTheme"/);
  assert.match(appSource, /\[attr\.data-tenant-mark\]="tenantIdentity\?\.brand_mark/);
  assert.match(styles, /\.shell\[data-tenant-theme="ocean"\][\s\S]*?--aba-color-primary:/);
  assert.match(styles, /\.shell\[data-tenant-theme="forest"\][\s\S]*?--aba-color-primary:/);
  assert.match(styles, /\.shell\[data-tenant-theme="warm"\][\s\S]*?--aba-color-primary:/);
  assert.doesNotMatch(appSource, /innerHTML\s*=|style\.setProperty\(/);
  assert.match(platformAdminSource, /platform-tenant-identity-admin/);
});
